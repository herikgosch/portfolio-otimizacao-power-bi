"""Remove somente as 12 medidas autorizadas e resíduos auxiliares da fase 2.

Prepara em memória por padrão. --apply cria backup e aplica somente cinco
arquivos permitidos. As 342 medidas históricas restantes não são modificadas.
"""
import argparse
from collections import Counter
import datetime
import json
import re
import sys
import zipfile

import migrar_limpeza_final_pcp as m
import aplicar_migracao_final_pcp as a

NAMES = {
    'FATDEV', 'FRETE', 'Nr. Cidades Atendidas', 'M3', 'FATBRUTO',
    'Nr. Cidades Não Atendidas', 'Nr. Cidades Novas', 'Nr. Cidades Perdidas',
    'Qtd Prioridade Gerencial', 'Critério Prioridade Gerencial',
    'Ação Prioridade Gerencial', 'Mostrar Prod_Fam por Foco',
}


def references(dax):
    """Referências a medidas; não confunde colunas qualificadas homônimas."""
    code = a.executable(dax)
    qualified = list(a.QUALIFIED.finditer(code))
    found = set()
    for match in re.finditer(r'\[([^\]]+)\]', code):
        qualifier = next((q for q in qualified if q.start() <= match.start() < q.end()), None)
        if qualifier and m.clean(qualifier[1]).casefold() != 'medidas':
            continue
        found.add(match[1])
    return found


def payload(original, text):
    # Preserva BOM e tipo de quebra de linha do arquivo editado.
    bom = b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b''
    if b'\r\n' in original:
        text = text.replace('\r\n', '\n').replace('\n', '\r\n')
    return bom + text.encode('utf-8')


def validate(inv, changes):
    result = a.structural_validation(inv, changes, set())
    errors = list(result['referencias_estruturais_invalidas'])
    tables = {t.casefold(): t for t in inv['tables']}
    columns = {t: {c.casefold() for c in cs} for t, cs in inv['columns'].items()}
    measures = {n.casefold() for _, n in inv['measures']}
    all_columns = set().union(*columns.values())
    units = []
    for t, entry in inv['tables'].items():
        for kind in ('measure', 'column'):
            for n, obj in m.objects(entry['text'], kind).items():
                if obj['dax']:
                    units.append((t, n, kind, obj['dax'], obj, entry['path']))
        for n, obj in m.objects(entry['text'], 'partition').items():
            assert re.search(r'^\t\tsource\s*=', obj['block'], re.M), 'Partition sem source: '+t
            if '= calculated' in obj['block'].splitlines()[0]:
                source = re.search(r'^\t\tsource\s*=\s*', obj['block'], re.M)
                units.append((t, n, 'calculated table', obj['block'][source.end():], obj, entry['path']))
    for t, n, kind, dax, obj, path in units:
        code = a.executable(dax)
        extensions = {x.replace('""', '"').casefold() for x in re.findall(r'"((?:""|[^"])*)"', dax)}
        for ref in references(dax):
            if ref.casefold() in measures | all_columns | extensions | {'date', 'key'} or ref.startswith('@'):
                continue
            line = inv['tables'][t]['text'][:obj['start']].count('\n')+1
            errors.append({'objeto': f'{t}[{n}]', 'tipo': kind,
                           'arquivo': str(path.relative_to(m.DST)), 'linha_definicao': line,
                           'expressao': dax, 'referencia': '['+ref+']', 'erro': 'Medida/coluna não resolvida'})
        if kind == 'calculated table':
            for match in a.QUALIFIED.finditer(code):
                ta, c = m.clean(match[1]), match[2]
                ta = tables.get(ta.casefold(), ta)
                if ta not in columns or c.casefold() not in columns[ta]:
                    errors.append({'objeto': t, 'tipo': kind, 'referencia': match[0], 'erro': 'Referência calculada ausente'})
    counts = Counter(kind for _, _, kind, _, _, _ in units)
    hierarchy_names = {t: set(m.objects(e['text'], 'hierarchy')) for t, e in inv['tables'].items()}
    rel_ids = {x['relationship'] for x in result['relacionamentos']}
    property_counts = Counter()
    for t, entry in inv['tables'].items():
        property_counts['hierarchies'] += len(hierarchy_names[t])
        property_counts['partitions'] += len(m.objects(entry['text'], 'partition'))
        for line, text in enumerate(entry['text'].splitlines(), 1):
            match = re.match(r'\s*(sortByColumn|column|relationship|defaultHierarchy|formatStringExpression|detailRowsExpression):\s*(.*)$', text)
            if not match:
                continue
            prop, value = match.groups()
            property_counts[prop] += 1
            bad = prop in {'sortByColumn', 'column'} and m.clean(value).casefold() not in columns[t]
            bad |= prop == 'relationship' and value not in rel_ids
            if prop == 'defaultHierarchy':
                ta, hn = value.split('.', 1)
                bad |= m.clean(hn) not in hierarchy_names.get(m.clean(ta), set())
            if bad:
                errors.append({'objeto': t, 'arquivo': str(entry['path'].relative_to(m.DST)),
                               'linha': line, 'expressao': text, 'erro': 'Propriedade estrutural inválida'})
    result['referencias_estruturais_invalidas'] = errors
    result['expressoes_verificadas'] = dict(counts)
    result['propriedades_verificadas'] = dict(property_counts)
    result['metodo'] = 'Validação estática; não executa compilação DAX/TMDL nem refresh das fontes externas.'
    return result


def prepare(d, r, historical):
    selected = {('Medidas', n) for n in NAMES}
    assert selected <= set(d['measures']), 'Alguma das 12 medidas está ausente'
    assert selected <= historical and len(historical) == 354
    preserved = set(r['measures']) | {('Medidas', 'Catalogo 26 Exibicao')}
    assert len(preserved) == 39 and set(d['measures']) == preserved | historical
    graph = {k: {('Medidas', n) for n in references(o['dax']) if ('Medidas', n) in d['measures']}
             for k, o in d['measures'].items()}
    protected_conflicts = []
    for root in preserved:
        seen, todo = set(), [root]
        while todo:
            node = todo.pop()
            if node in seen:
                continue
            seen.add(node)
            todo.extend(graph[node]-seen)
        if seen & selected:
            protected_conflicts.append({'medida_preservada': root, 'dependencias': sorted(seen & selected)})
    assert not protected_conflicts, str(protected_conflicts)
    # Inspeciona todos os visuais, incluindo os novos, e todos os JSONs do Report.
    report_consumers = []
    for path in d['report'].rglob('*.json'):
        obj = json.loads(m.read(path))
        for typ, table, name, loc in m.refs(obj):
            if typ == 'Measure' and (table, name) in selected:
                report_consumers.append({'arquivo': str(path.relative_to(m.DST)), 'referencia': [table, name], 'caminho': loc})
    assert not report_consumers, 'Referências Report inesperadas: '+str(report_consumers)
    changes, actions = {}, []
    def change(path, text):
        content = payload(path.read_bytes(), text)
        if content != path.read_bytes():
            changes[path] = content
    path = d['tables']['Medidas']['path']
    text = d['tables']['Medidas']['text']
    change(path, m.remove_spans(text, [(d['measures'][k]['start'], d['measures'][k]['end']) for k in selected]))
    actions += [{'acao': 'REMOVER_MEDIDA_ATIVA', 'objeto': n} for n in sorted(NAMES)]
    dead_ci = {(t.casefold(), n.casefold()) for t, n in selected}
    for path in (d['model']/'definition/cultures').glob('*.tmdl'):
        text, removed = m.prune_linguistic(m.read(path), dead_ci)
        if removed:
            change(path, text)
            actions.append({'acao': 'LIMPAR_CULTURE', 'arquivo': str(path.relative_to(m.DST)), 'entradas_removidas': removed})
    for path in (d['model']/'TMDLScripts').glob('*.tmdl'):
        original = m.read(path)
        objs = m.objects(original)
        removed = set(objs) & NAMES
        if path.name == 'Script 1.tmdl':
            obj = objs.get('Primeira Data NF')
            assert obj and 'f_Vendas[DATEMI2]' in obj['dax']
            removed.add('Primeira Data NF')
        if path.name == 'Script 6.tmdl':
            obsolete = {n for n, o in objs.items() if 'd_Produtos[Produto_Familia]' in a.executable(o['dax'])}
            assert len(obsolete) == 9
            removed.update(obsolete)
        # Remove consumidores do snapshot inteiro somente quando a referência
        # de fato deixa de existir também no modelo ativo após esta etapa.
        # Script 6 é ref-table: suas outras medidas podem consumir definições
        # ainda ativas entre as 342, portanto não se amplia a exclusão nesse caso.
        if path.name == 'Script 1.tmdl':
            while True:
                more = {n for n, o in objs.items() if n not in removed and references(o['dax']) & removed}
                if not more:
                    break
                assert not (more & {n for t, n in preserved}), 'Snapshot preservado depende de exclusão: '+str(more)
                removed.update(more)
        spans = [(objs[n]['start'], objs[n]['end']) for n in removed]
        text = m.remove_spans(original, spans)
        # Metadata linguística embutida segue as exclusões desse snapshot.
        text, aliases = m.prune_linguistic(text, dead_ci | {('medidas', n.casefold()) for n in removed})
        if text != original:
            change(path, text)
            actions.append({'acao': 'LIMPAR_TMDLSCRIPT', 'arquivo': str(path.relative_to(m.DST)),
                            'definicoes_snapshot_removidas': sorted(removed), 'culture_snapshot_removida': aliases})
    path = d['model']/'DAXQueries/Consulta 2.dax'
    original = m.read(path)
    missing_column = "'d_Produtos'[Cat_Produto__FAM_CODPROD]"
    missing_measure = "'Medidas'[Classificação Insight Ícone Cat_Prod_Cod_Cor]"
    assert original.count(missing_column) == 4 and original.count(missing_measure) == 2
    lines = []
    removed_lines = []
    for i, line in enumerate(original.splitlines(keepends=True), 1):
        if missing_measure in line or line.strip() == missing_column+',':
            removed_lines.append({'linha_original': i, 'conteudo': line.strip()})
            continue
        if missing_column in line:
            if 'TOPN(' in line:
                new = line.replace(', '+missing_column+', 1', '')
            else:
                assert 'DESC, '+missing_column in line
                new = line.replace(', '+missing_column, '')
            assert new != line
            removed_lines.append({'linha_original': i, 'conteudo': line.strip(), 'depois': new.strip()})
            line = new
        lines.append(line)
    text = ''.join(lines)
    assert missing_column not in text and missing_measure not in text
    change(path, text)
    actions.append({'acao': 'LIMPAR_DAXQUERY', 'arquivo': str(path.relative_to(m.DST)), 'referencias_removidas': removed_lines})
    expected = {d['tables']['Medidas']['path'], d['model']/'definition/cultures/pt-BR.tmdl',
                d['model']/'TMDLScripts/Script 1.tmdl', d['model']/'TMDLScripts/Script 6.tmdl', path}
    assert set(changes) == expected, 'Escopo inesperado de arquivos'
    pending_dependents = [{'objeto': f'{t}[{n}]', 'referencias': sorted(references(o['dax']) & NAMES)}
                          for (t, n), o in d['measures'].items() if (t, n) not in selected and references(o['dax']) & NAMES]
    return changes, actions, preserved, selected, pending_dependents


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()
    d, r = m.inventory(m.DST), m.inventory(m.REF)
    before, ref_before = m.snapshot(m.DST), m.snapshot(m.REF)
    plan = json.loads(m.read(m.OUT/'diagnostico_pre_alteracao.json'))
    historical = {tuple(k) for k in plan['remover_medidas']}
    assert len(d['measures']) == 393
    changes, actions, preserved, selected, pending_dependents = prepare(d, r, historical)
    staged = a.view(d, changes)
    validation = validate(staged, changes)
    pending = historical-selected
    assert len(staged['measures']) == 381 and len(pending) == 342
    assert pending <= set(staged['measures'])
    assert not validation['relacionamentos_invalidos']
    assert len(validation['referencias_estruturais_invalidas']) == 1
    assert validation['referencias_estruturais_invalidas'][0]['objeto'] == 'Medidas[%FATDEV]'
    assert validation['referencias_estruturais_invalidas'][0]['referencia'] == '[FATDEV]'
    for k in set(staged['measures']):
        assert staged['measures'][k]['block'] == d['measures'][k]['block'], 'Medida sobrevivente modificada: '+str(k)
    for k, o in r['measures'].items():
        assert m.norm(staged['measures'][k]['dax']) == m.norm(o['dax'])
    assert staged['columns']['f_OP_Componentes']['descricao_comp']['dax'] == 'RELATED(f_ficha_tecnica[DESC_COMPONENTE])'
    assert not a.structural_validation(staged, changes, pending)['referencias_estruturais_invalidas']
    summary = {'status': '12_REMOVIDAS_FASE_2_COM_PENDENCIA_HISTORICA' if args.apply else 'PREPARADO_SEM_APLICAR',
               'fase2_aprovada_modelo_ativo_completo': False,
               'antes': {'medidas': len(d['measures']), 'historicas_pendentes': len(historical)},
               'depois': {'medidas': len(staged['measures']), 'historicas_pendentes': len(pending),
                          'tabelas': len(staged['tables']), 'visuais': len(d['visuals']),
                          'relacionamentos': len(validation['relacionamentos']), 'relacionamentos_invalidos': 0,
                          'medidas_com_referencia_invalida': 1, 'calculated_columns_invalidas': 0,
                          'calculated_tables_invalidas': 0, 'referencias_tabelas_inexistentes': 0,
                          'referencias_colunas_inexistentes': 0},
               'preservado': {'nucleo_38_dax_identico': True, 'Catalogo_26_Exibicao_inalterada': True,
                             'demais_342_medidas_inalteradas': True, 'descricao_comp_valida': True,
                             'Report_inalterado': True, 'relacionamentos_inalterados': True,
                             'tabelas_protegidas_inalteradas': True, 'referencia_inalterada': True},
               'pendencia': pending_dependents, 'arquivos_editados': [str(p.relative_to(m.DST)) for p in changes],
               'validacao_estatica': validation['metodo']}
    backup = None
    if args.apply:
        stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
        backup = m.ROOT/'backups/bi_pcp'/('fase2_'+stamp)
        backup.mkdir(parents=True, exist_ok=False)
        originals = {p: p.read_bytes() for p in changes}
        with zipfile.ZipFile(backup/'arquivos_afetados_antes.zip', 'w', zipfile.ZIP_DEFLATED) as z:
            for p, b in originals.items():
                rel = p.relative_to(m.DST).as_posix()
                z.writestr('ajustar/'+rel, b)
                target = backup/'arquivos_antes'/rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b)
        with zipfile.ZipFile(backup/'arquivos_afetados_antes.zip') as z:
            assert z.testzip() is None
            assert all(z.read('ajustar/'+p.relative_to(m.DST).as_posix()) == b for p, b in originals.items())
        m.dump(backup/'plano_antes_edicao.json', {'destino': str(m.DST), 'acoes': actions,
                'hashes_destino_antes': before, 'hashes_referencia_antes': ref_before,
                'medidas_remover': sorted(NAMES), 'pendencia_prevista': pending_dependents})
        try:
            assert m.snapshot(m.DST) == before, 'Destino mudou durante a preparação'
            a.write_changes(changes)
            actual = m.inventory(m.DST)
            actual_validation = validate(actual, {})
            assert actual_validation == validation
            assert len(actual['measures']) == 381
            assert len(actual['tables']) == 42 and len(actual['visuals']) == 57
            for k in actual['measures']:
                assert actual['measures'][k]['block'] == d['measures'][k]['block']
            expected_hashes = {**before, **{p.relative_to(m.DST).as_posix(): m.digest(b) for p, b in changes.items()}}
            assert m.snapshot(m.DST) == expected_hashes, 'Arquivo fora do escopo foi modificado'
            assert m.snapshot(m.REF) == ref_before, 'Referência mudou'
        except BaseException:
            a.write_changes(originals)
            m.dump(backup/'status_falha.json', {'status': 'EDICAO_REVERTIDA'})
            raise
        summary['backup'] = str(backup)
        summary['manifesto'] = str(backup/'manifesto_fase2_pcp.json')
        m.dump(backup/'manifesto_fase2_pcp.json', {'resumo': summary, 'acoes': actions,
               'diagnostico_origem': str(m.OUT/'diagnostico_pre_alteracao.json'),
               'medidas_historicas_removidas': sorted(selected), 'medidas_historicas_pendentes': sorted(pending),
               'medidas_preservadas': sorted(preserved), 'validacao_estrutural': actual_validation,
               'hashes_destino_antes': before, 'hashes_destino_depois': m.snapshot(m.DST),
               'hashes_referencia_antes': ref_before, 'hashes_referencia_depois': m.snapshot(m.REF)})
        m.dump(backup/'validacao_estrutural_depois.json', actual_validation)
        m.dump(backup/'resultado_terminal.json', summary)
    else:
        assert m.snapshot(m.DST) == before and m.snapshot(m.REF) == ref_before
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print('ACOES_AUXILIARES', json.dumps([x for x in actions if x['acao'] != 'REMOVER_MEDIDA_ATIVA'], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
