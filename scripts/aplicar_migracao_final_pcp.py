"""Aplica o diagnóstico PCP, com reparo estrutural e barreiras antes da limpeza.

Sem --apply, prepara e valida em memória; não escreve no projeto de destino.
As validações são estáticas: não executam refresh nem compilação pelo Power BI.
"""
from pathlib import Path
from collections import Counter, defaultdict, deque
import argparse
import csv
import datetime
import json
import re
import sys
import zipfile

import migrar_limpeza_final_pcp as m

QUALIFIED = re.compile(r"('(?:''|[^'])*'|[\wÀ-ÿ]+)[ \t]*\[([^\]]+)\]")


def executable(s):
    return re.sub(r'"(?:""|[^"])*"|\x27(?:\x27\x27|[^\x27])*\x27|/\*.*?\*/|//[^\n]*|--[^\n]*',
                  lambda x: '' if x[0].startswith(('"', '/*', '//', '--')) else x[0], s, flags=re.S)


def view(inv, changes):
    tables = {}
    paths = {e['path'] for e in inv['tables'].values()} | {
        p for p in changes if p.parent == inv['model']/'definition/tables'}
    for p in paths:
        payload = changes.get(p, p.read_bytes() if p.exists() else None)
        if payload is None:
            continue
        s = payload.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
        t = m.clean(re.search(r'^table (.+)$', s, re.M)[1])
        tables[t] = {'text': s, 'path': p}
    return {**inv, 'tables': tables,
            'columns': {t: m.objects(e['text'], 'column') for t, e in tables.items()},
            'measures': {(t, n): o for t, e in tables.items() for n, o in m.objects(e['text']).items()}}


def text_at(p, changes):
    payload = changes.get(p, p.read_bytes() if p.exists() else None)
    return payload.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n') if payload is not None else ''


def relationships(inv, changes):
    s = text_at(inv['model']/'definition/relationships.tmdl', changes)
    rows = []
    for match in re.finditer(r'^relationship ([^\n]+).*?(?=^relationship |\Z)', s, re.M|re.S):
        row = {'relationship': match[1].strip(), 'erros': []}
        for side in ('from', 'to'):
            endpoint = re.search(r'^\t'+side+r'Column: (.+)$', match[0], re.M)
            if not endpoint:
                row['erros'].append(side+'Column ausente')
                continue
            t, c = endpoint[1].strip().rsplit('.', 1)
            t, c = m.clean(t), m.clean(c)
            row[side+'Table'], row[side+'Column'] = t, c
            if t not in inv['tables']:
                row['erros'].append('Tabela ausente: '+t)
            elif c not in inv['columns'][t]:
                row['erros'].append(f'Coluna ausente: {t}[{c}]')
        rows.append(row)
    return rows


def structural_validation(inv, changes, doomed):
    invalid = []
    rels = relationships(inv, changes)
    tables_ci = {t.casefold(): t for t in inv['tables']}
    columns_ci = {t: {c.casefold() for c in cs} for t, cs in inv['columns'].items()}
    measures_ci = {(t.casefold(), n.casefold()) for t, n in inv['measures']}
    invalid.extend(x for x in rels if x['erros'])
    # Colunas calculadas e medidas sobreviventes, excluindo somente as 354
    # definições que pertencem ao plano aprovado de exclusão.
    expressions = [(f'{t}[{c}]', o['dax']) for t, cs in inv['columns'].items() for c, o in cs.items() if o['dax']]
    expressions += [(f'{t}[{n}]', o['dax']) for (t, n), o in inv['measures'].items() if (t, n) not in doomed]
    for owner, dax in expressions:
        code = executable(dax)
        variables = {x.casefold() for x in re.findall(r'\bVAR\s+(\w+)', code, re.I)}
        for rawt, c in QUALIFIED.findall(code):
            t = m.clean(rawt)
            t = tables_ci.get(t.casefold(), t)
            if t.casefold() in variables:
                continue
            if t not in inv['tables']:
                invalid.append({'objeto': owner, 'referencia': f'{t}[{c}]', 'erro': 'Tabela ausente'})
            elif c.casefold() not in columns_ci[t] and (t.casefold(), c.casefold()) not in measures_ci:
                invalid.append({'objeto': owner, 'referencia': f'{t}[{c}]', 'erro': 'Coluna/medida ausente'})
        for _, n in doomed:
            if re.search(r'\['+re.escape(n)+r'\]', code, re.I):
                # Se for coluna homônima qualificada e existente, não é medida.
                qualified_columns = {c for t, c in QUALIFIED.findall(code) if c in inv['columns'].get(m.clean(t), {})}
                if n not in qualified_columns:
                    invalid.append({'objeto': owner, 'erro': 'Consome medida removida: '+n})
    modeltext = text_at(inv['model']/'definition/model.tmdl', changes)
    registered = {m.clean(x) for x in re.findall(r'^ref table (.+)$', modeltext, re.M)}
    if registered != set(inv['tables']):
        invalid.append({'erro': 'Registro de tabelas divergente', 'ausentes': sorted(set(inv['tables'])-registered),
                        'sem_arquivo': sorted(registered-set(inv['tables']))})
    # Resolve referências entre consultas M no escopo global e local.
    exprtext = text_at(inv['model']/'definition/expressions.tmdl', changes)
    global_names = set(inv['tables']) | set(re.findall(r'^expression (.*?) =', exprtext, re.M))
    sources = [(t, x[0]) for t, e in inv['tables'].items()
               for x in re.finditer(r'^\tpartition .+ = m\n.*?(?=^\t\S|\Z)', e['text'], re.M|re.S)]
    sources += [(x[1], x[0]) for x in re.finditer(r'^expression (.*?) =.*?(?=^expression |\Z)', exprtext, re.M|re.S)]
    m_edges = []
    for owner, code in sources:
        code = re.sub(r'//[^\n]*|/\*.*?\*/|#"(?:""|[^"])*"|"(?:""|[^"])*"', '', code, flags=re.S)
        locals_ = set(re.findall(r'\b(\w+)\s*=', code))
        tokens = set(re.findall(r'\b(?:tmp_|TMP_|d_|f_)[\wÀ-ÿ]*', code))
        for token in sorted(tokens-locals_):
            if token in global_names:
                if token != owner:
                    m_edges.append([owner, token])
            else:
                invalid.append({'objeto': owner, 'erro': 'Consulta M ausente: '+token})
    return {'relacionamentos': rels, 'relacionamentos_invalidos': [x for x in rels if x['erros']],
            'referencias_estruturais_invalidas': sorted(invalid, key=lambda x: json.dumps(x, sort_keys=True)),
            'dependencias_m': sorted(m_edges)}


def repair(r, d, plan):
    changes, restored, mapping = {}, {}, {}
    dead = {tuple(k) for k in plan['remover_medidas']}
    needed = {'d_Clientes': {'CODCLI', 'CODRAI'}, 'd_Cidades': {'CODRAI', 'CODREP'}}
    for t in needed:
        mapping[t] = []
        for ot, e in d['tables'].items():
            for kind in ('column', 'measure'):
                for n, o in m.objects(e['text'], kind).items():
                    uses = [c for ta, c in QUALIFIED.findall(executable(o['dax'])) if m.clean(ta) == t]
                    if uses:
                        functional = kind == 'column' or (ot, n) not in dead
                        mapping[t].append({'consumidor': f'{ot}[{n}]', 'tipo': kind,
                                           'funcional_apos_limpeza': functional, 'colunas': sorted(set(uses))})
                        if functional:
                            needed[t].update(uses)
        # Inclui selectors/metadata, além dos objetos Column/Measure do PBIR.
        for p in d['report'].rglob('*.json'):
            obj = json.loads(m.read(p))
            for typ, ta, n, loc in m.refs(obj):
                if ta == t:
                    needed[t].add(n)
                    mapping[t].append({'arquivo': str(p.relative_to(m.DST)), 'tipo': typ, 'coluna': n, 'caminho': loc})
            for c in r['columns'][t]:
                if json.dumps(t+'.'+c, ensure_ascii=False) in m.read(p):
                    needed[t].add(c)
                    mapping[t].append({'arquivo': str(p.relative_to(m.DST)), 'tipo': 'metadata', 'coluna': c})
    # O source M de clientes usa três colunas da consulta de cidades.
    needed['d_Cidades'].update({'NOMCID', 'SIGUFS', 'CODRAI'})
    assert 'FATURAMENTO' not in needed['d_Cidades'], 'CONFLITO: FATURAMENTO possui consumidor funcional'
    # Fecha dependências de calculated columns que forem necessárias.
    while True:
        previous = {t: set(cs) for t, cs in needed.items()}
        for t, cs in previous.items():
            for c in cs:
                assert c in r['columns'][t], f'Objeto necessário ausente na referência: {t}[{c}]'
                for ta, col in QUALIFIED.findall(executable(r['columns'][t][c]['dax'])):
                    ta = m.clean(ta)
                    if ta in needed:
                        needed[ta].add(col)
        if previous == needed:
            break
    for t, cs in needed.items():
        assert t not in d['tables'], 'Reparo já aplicado; use o manifesto existente: '+t
        s = r['tables'][t]['text']
        exclude = list(m.objects(s).values()) + [o for c, o in r['columns'][t].items() if c not in cs]
        s = m.remove_spans(s, [(o['start'], o['end']) for o in exclude])
        changes[d['model']/'definition/tables'/f'{t}.tmdl'] = s.encode('utf-8')
        restored[t] = {'colunas_fisicas': sorted(c for c in cs if not r['columns'][t][c]['dax']),
                       'calculated_columns': sorted(c for c in cs if r['columns'][t][c]['dax']),
                       'partition_source': list(m.objects(s, 'partition')), 'annotations_propriedades': 'Preservadas da referência',
                       'nao_restaurado': sorted(set(r['columns'][t])-cs), 'relacionamentos': []}
    expressions_path = d['model']/'definition/expressions.tmdl'
    expressions = m.read(expressions_path)
    ref_expr = m.read(r['model']/'definition/expressions.tmdl')
    auxiliaries = ['tmp_Estados', 'tmp_Cidades', 'tmp_Cidade_Representante']
    for n in auxiliaries:
        assert not re.search(r'^expression '+re.escape(n)+r' =', expressions, re.M)
        match = re.search(r'^expression '+re.escape(n)+r' =.*?(?=^expression |\Z)', ref_expr, re.M|re.S)
        assert match
        expressions += '\n'+match[0]
    changes[expressions_path] = expressions.encode('utf-8')
    rp = d['model']/'definition/relationships.tmdl'
    rs = m.read(rp)
    for match in re.finditer(r'^relationship ([^\n]+).*?(?=^relationship |\Z)', m.read(r['model']/'definition/relationships.tmdl'), re.M|re.S):
        if match[1].strip() in plan['relacionamentos']['so_referencia']:
            tables = [t for t in needed if re.search(r'Column: '+t+r'\.', match[0])]
            assert len(tables) == 1, 'Relação fora do escopo do reparo'
            rs += '\n'+match[0]
            restored[tables[0]]['relacionamentos'].append(match[1].strip())
    changes[rp] = rs.encode('utf-8')
    mp = d['model']/'definition/model.tmdl'
    ms = m.read(mp).replace('ref cultureInfo pt-BR', 'ref table d_Clientes\nref table d_Cidades\n\nref cultureInfo pt-BR')
    # Registra consultas restauradas na ordem existente sem substituir a lista.
    match = re.search(r'annotation PBI_QueryOrder = (\[[^\n]*\])', ms)
    order = json.loads(match[1])
    ms = ms[:match.start(1)]+json.dumps(order+auxiliaries+list(needed), ensure_ascii=False, separators=(',', ':'))+ms[match.end(1):]
    changes[mp] = ms.encode('utf-8')
    return changes, restored, mapping, auxiliaries


def audit_final(inv, changes, dead):
    orphans, stale, direct = [], [], defaultdict(set)
    alive = set(inv['measures'])
    for p in inv['report'].rglob('*.json'):
        s = text_at(p, changes)
        if not s:
            continue
        for typ, t, n, loc in m.refs(json.loads(s)):
            valid = (t, n) in alive if typ == 'Measure' else n in inv['columns'].get(t, {})
            row = {'arquivo': str(p.relative_to(m.DST)), 'tipo': typ, 'tabela': t, 'objeto': n, 'caminho': loc}
            if not valid:
                orphans.append(row)
            elif typ == 'Measure':
                direct[(t, n)].add(row['arquivo'])
    # Procura referências delimitadas; nomes textuais de captions não são DAX.
    deadnames = {n for _, n in dead}
    for p in m.DST.rglob('*'):
        if not p.is_file() or p.suffix.lower() not in {'.json', '.pbir', '.tmdl', '.dax', '.pbism'}:
            continue
        s = text_at(p, changes)
        if not s:
            continue
        if p.suffix.lower() in {'.tmdl', '.dax'}:
            for n in set(re.findall(r'\[([^\]]+)\]', executable(s))) & deadnames:
                stale.append({'arquivo': str(p.relative_to(m.DST)), 'medida': n})
        else:
            for typ, t, n, loc in m.refs(json.loads(s)):
                if (t, n) in dead:
                    stale.append({'arquivo': str(p.relative_to(m.DST)), 'medida': n, 'caminho': loc})
    names = {n: (t, n) for t, n in alive}
    deps = {k: {names[n] for n in re.findall(r'\[([^\]]+)\]', executable(o['dax'])) if n in names}
            for k, o in inv['measures'].items()}
    roots = set(direct)
    for cs in inv['columns'].values():
        for o in cs.values():
            roots.update(names[n] for n in re.findall(r'\[([^\]]+)\]', executable(o['dax'])) if n in names)
    reachable, queue = set(roots), deque(roots)
    while queue:
        for dep in deps[queue.popleft()]-reachable:
            reachable.add(dep)
            queue.append(dep)
    graph = [{'tabela': t, 'medida': n, 'classificacao': 'RAIZ_FUNCIONAL' if (t,n) in roots else
              'DEPENDENCIA_FUNCIONAL' if (t,n) in reachable else 'NOVA_LEGITIMA' if n == 'Catalogo 26 Exibicao' else 'CONFLITO_SEM_USO',
              'dependencias': [f'{ta}[{na}]' for ta, na in sorted(deps[(t,n)])], 'uso_report': sorted(direct[(t,n)])}
             for t, n in sorted(alive)]
    return {'destino_auditado': str(m.DST), 'referencias_report_orfas': orphans,
            'referencias_354_removidas': stale, 'grafo': graph}


def write_changes(changes):
    for p, payload in changes.items():
        assert p.is_relative_to(m.DST) and not p.is_relative_to(m.REF)
        if payload is None:
            if p.exists():
                p.unlink()
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            if not p.exists() or p.read_bytes() != payload:
                p.write_bytes(payload)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()
    diagnostic_out = m.OUT
    plan = json.loads(m.read(diagnostic_out/'diagnostico_pre_alteracao.json'))
    r, d = m.inventory(m.REF), m.inventory(m.DST)
    ref_before, dst_before = m.snapshot(m.REF), m.snapshot(m.DST)
    with (diagnostic_out/'comparacao_integral_arquivos.csv').open(encoding='utf-8-sig', newline='') as f:
        old_hashes = list(csv.DictReader(f, delimiter=';'))
    assert dst_before == {x['arquivo']: x['sha_destino'] for x in old_hashes if x['sha_destino']}, 'Destino mudou desde o diagnóstico'
    assert ref_before == {x['arquivo']: x['sha_referencia'] for x in old_hashes if x['sha_referencia']}, 'Referência mudou desde o diagnóstico'
    dead = {tuple(k) for k in plan['remover_medidas']}
    assert len(dead) == 354 and len(d['measures']) == 393
    assert len(r['measures']) == 38 and not plan['grupos']['DIFERENTES_REFERENCIA']
    preserved = set(d['measures'])-dead
    assert preserved == set(r['measures']) | {('Medidas', 'Catalogo 26 Exibicao')}
    stamp = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    out = diagnostic_out/('aplicacao_'+stamp if args.apply else 'preparacao_final')
    out.mkdir(parents=True, exist_ok=True)
    m.OUT = out
    repairs, restored, mapping, auxiliaries = repair(r, d, plan)
    repaired = view(d, repairs)
    pre = structural_validation(repaired, repairs, dead)
    m.dump(out/'reparo_estrutural.json', {'restaurado': restored, 'consultas_m': auxiliaries, 'consumidores': mapping, 'validacao': pre})
    if pre['referencias_estruturais_invalidas']:
        # A regra explícita da fase 2 impede a limpeza, mas não impede concluir
        # o reparo independente das dimensões. Não cria backup "final" inválido.
        restored_names = set(restored)
        external_errors = [x for x in pre['referencias_estruturais_invalidas']
                           if not any(x.get('objeto', '').startswith(t+'[') for t in restored_names)]
        assert len(external_errors) == len(pre['referencias_estruturais_invalidas']), 'O próprio reparo está inválido'
        assert not pre['relacionamentos_invalidos'], 'Relacionamentos inválidos: reparo não será aplicado'
        blocked = {'status': 'BLOQUEADO_FASE_2_LIMPEZA_NAO_EXECUTADA',
                   'modo': 'APLICADO_SOMENTE_REPARO' if args.apply else 'PREPARADO_SEM_ALTERAR_DESTINO',
                   'reparo_previo': restored, 'consultas_m_restauradas': auxiliaries,
                   'FATURAMENTO': 'NÃO RESTAURADA: sem consumidor funcional',
                   'antes_reparo': {'medidas': len(d['measures']), 'tabelas': len(d['tables']), 'visuais': len(d['visuals'])},
                   'antes_da_limpeza': {'medidas': len(repaired['measures']), 'tabelas': len(repaired['tables']),
                                       'visuais': len(d['visuals']), 'relacionamentos_invalidos': 0},
                   'aplicado_limpeza': {'medidas_removidas': 0, 'tabelas_removidas': 0, 'visuais_removidos': 0, 'referencias_removidas': 0},
                   'preservado': ['393 medidas originais, incluindo Catalogo 26 Exibicao', 'f_ficha_tecnica_flow', 'f_ficha_tecnica_ok'],
                   'depois': {'medidas': len(repaired['measures']), 'tabelas': len(repaired['tables']), 'visuais': len(d['visuals']),
                              'relacionamentos': len(pre['relacionamentos']), 'relacionamentos_invalidos': 0,
                              'referencias_estruturais_quebradas': len(external_errors), 'objetos_em_conflito_estrutural': len(external_errors)},
                   'conflitos_estruturais': external_errors,
                   'residuos_report_query_preexistentes': json.loads(m.read(diagnostic_out/'validacao_previa_sem_alterar.json'))['previa']['referencias_report_orfas_preexistentes'],
                   'consulta_dax_conflito_preexistente': 'Consulta 2.dax: [Classificação Insight Ícone Cat_Prod_Cod_Cor] ausente, sem evidência histórica',
                   'backup_final': 'NÃO CRIADO: fase 2 bloqueada; fase 3 exige estrutura válida',
                   'manifesto_final': 'NÃO CRIADO: migração final não aplicada',
                   'referencia_intacta': True, 'catalogo_dax_original_preservado': True,
                   'escopo_validacao': 'Colunas calculadas e medidas funcionais finais; as 354 definições aprovadas para exclusão não exigem restauração de suas dependências históricas.',
                   'limpeza_pendente': {'medidas': len(dead), 'tabelas': plan['remover_tabelas'], 'visuais': plan['remover_visuais']}}
        if args.apply:
            backup = m.ROOT/'backups/bi_pcp'/('reparo_previo_'+stamp)
            backup.mkdir(parents=True, exist_ok=False)
            originals = {p: p.read_bytes() if p.exists() else None for p in repairs}
            with zipfile.ZipFile(backup/'destino_integral_antes_reparo.zip', 'w', zipfile.ZIP_DEFLATED) as z:
                for p in sorted(m.DST.rglob('*')):
                    if p.is_file():
                        z.write(p, 'ajustar/'+p.relative_to(m.DST).as_posix())
            with zipfile.ZipFile(backup/'destino_integral_antes_reparo.zip') as z:
                assert z.testzip() is None
                assert {n.removeprefix('ajustar/'): m.digest(z.read(n)) for n in z.namelist()} == dst_before
            for p, payload in originals.items():
                if payload is not None:
                    dest = backup/'arquivos_antes_reparo'/p.relative_to(m.DST)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(payload)
            try:
                write_changes(repairs)
                actual = m.inventory(m.DST)
                actual_validation = structural_validation(actual, {}, dead)
                assert actual_validation == pre
                assert m.snapshot(m.REF) == ref_before
                assert len(actual['measures']) == 393 and len(actual['tables']) == 42 and len(actual['visuals']) == 57
                for k in d['measures']:
                    assert actual['measures'][k]['block'] == d['measures'][k]['block']
                for t in ('f_ficha_tecnica', 'f_ficha_tecnica_ok', 'f_ficha_tecnica_flow'):
                    assert m.digest(d['tables'][t]['path'].read_bytes()) == dst_before[d['tables'][t]['path'].relative_to(m.DST).as_posix()]
            except BaseException:
                write_changes(originals)
                raise
            blocked['backup_reparo'] = str(backup)
            blocked['manifesto_reparo'] = str(backup/'manifesto_reparo_previo_pcp.json')
            m.dump(backup/'manifesto_reparo_previo_pcp.json', {**blocked,
                   'RESTAURADO_ESTRUTURALMENTE': restored, 'NAO_RESTAURADO': ['Última Compra', 'd_Cidades[FATURAMENTO]'],
                   'PRESERVADO_NOVO': ['Catalogo 26 Exibicao', 'f_ficha_tecnica_flow', 'f_ficha_tecnica_ok'],
                   'REMOVIDO': [], 'CONFLITOS': external_errors,
                   'destino': str(m.DST), 'referencia': str(m.REF), 'diagnostico_original': str(diagnostic_out),
                   'arquivos_criados': [str(p.relative_to(m.DST)) for p, b in originals.items() if b is None],
                   'hashes_destino_antes': dst_before, 'hashes_destino_apos_reparo': m.snapshot(m.DST),
                   'hashes_referencia_antes': ref_before, 'hashes_referencia_depois': m.snapshot(m.REF),
                   'validacao_pre_limpeza': pre, 'consumidores_dimensoes': mapping})
        else:
            assert m.snapshot(m.DST) == dst_before and m.snapshot(m.REF) == ref_before
        m.dump(out/'resultado_terminal.json', blocked)
        print(json.dumps({k: v for k, v in blocked.items() if k not in {'residuos_report_query_preexistentes', 'limpeza_pendente'}}, ensure_ascii=False, indent=2))
        return
    # Stage legado usa evidências adicionais de objetos já ausentes. Limita-o
    # rigorosamente ao conjunto de 354 solicitado nesta execução.
    original_history = m.history
    evidence, versions, removed_tables, visual_ids, manifest_refs = original_history(r)
    m.history = lambda _: ({k: evidence[k] for k in dead}, versions, removed_tables, visual_ids, manifest_refs)
    cleanup, actions = m.stage(r, d, plan, restore=False)
    m.history = original_history
    # Não perder o registro estrutural ao editar model.tmdl na segunda fase.
    mp = d['model']/'definition/model.tmdl'
    if mp in cleanup:
        s = text_at(mp, repairs)
        for t in plan['remover_tabelas']:
            s = re.sub(r'^ref table '+re.escape(t)+r'\s*\n', '', s, flags=re.M)
        cleanup[mp] = s.encode('utf-8')
    staged = {**repairs, **cleanup}
    final = view(d, staged)
    post = structural_validation(final, staged, dead)
    audit = audit_final(final, staged, dead)
    assert not post['referencias_estruturais_invalidas'], json.dumps(post['referencias_estruturais_invalidas'], ensure_ascii=False)
    assert not audit['referencias_354_removidas'], json.dumps(audit['referencias_354_removidas'], ensure_ascii=False)
    assert len(final['measures']) == 39
    assert not (set(final['measures']) & dead)
    for k in preserved:
        assert final['measures'][k]['block'] == d['measures'][k]['block'], 'Bloco de medida preservada mudou: '+str(k)
    assert not any(x['classificacao'] == 'CONFLITO_SEM_USO' for x in audit['grafo'])
    for t in ('f_ficha_tecnica_flow', 'f_ficha_tecnica_ok', 'f_ficha_tecnica'):
        assert text_at(d['tables'][t]['path'], staged) == d['tables'][t]['text']
    assert 'FATURAMENTO' not in final['columns']['d_Cidades']
    conflicts = []
    if audit['referencias_report_orfas']:
        conflicts.append({'objeto': 'Formatação ABC preexistente em dois visuais', 'motivo': '24 referências a seis medidas já ausentes, fora das 354; preservadas por limite de escopo', 'referencias': audit['referencias_report_orfas']})
    query_missing = 'Classificação Insight Ícone Cat_Prod_Cod_Cor'
    if any(query_missing in text_at(p, staged) for p in (d['model']/'DAXQueries').glob('*.dax')):
        conflicts.append({'objeto': 'Consulta 2.dax', 'motivo': 'Medida preexistente ausente e sem evidência histórica no diagnóstico: '+query_missing})
    counts = Counter(a['acao'] for a in actions)
    after_visuals = len(d['visuals'])-counts['REMOVER_VISUAL']
    report = {'modo': 'APLICADO' if args.apply else 'PREPARADO_SEM_ALTERAR_DESTINO', 'reparo_previo': restored,
              'antes_da_limpeza': {'medidas': len(repaired['measures']), 'tabelas': len(repaired['tables']), 'visuais': len(d['visuals']), 'relacionamentos_invalidos': len(pre['relacionamentos_invalidos'])},
              'aplicado': dict(counts), 'preservado': ['Catalogo 26 Exibicao', 'f_ficha_tecnica_flow', 'f_ficha_tecnica_ok'],
              'depois': {'medidas': len(final['measures']), 'tabelas': len(final['tables']), 'visuais': after_visuals,
                         'relacionamentos_invalidos': len(post['relacionamentos_invalidos']), 'referencias_orfas_354': len(audit['referencias_354_removidas']),
                         'referencias_report_orfas_preexistentes': len(audit['referencias_report_orfas']), 'objetos_em_conflito': len(conflicts)},
              'catalogo_dax_original_preservado': True, 'referencia_intacta': True,
              'limitacao_validacao': 'Análise estática dos arquivos PBIP/TMDL/PBIR; sem compilação DAX/TMDL nem refresh autenticado das fontes M.'}
    m.dump(out/'auditoria_destino_final.json', {**post, **audit})
    m.dump(out/'grafo_funcional_destino_final.json', {'destino': str(m.DST), 'medidas': audit['grafo']})
    backup = m.ROOT/'backups/bi_pcp'/('final_'+stamp)
    if args.apply:
        # Conserva os originais do reparo antes de qualquer escrita no destino.
        # O ZIP final obrigatório só é criado após o reparo efetivo validado.
        originals = {p: p.read_bytes() if p.exists() else None for p in repairs}
        try:
            write_changes(repairs)
            actual_repaired = m.inventory(m.DST)
            actual_pre = structural_validation(actual_repaired, {}, dead)
            assert not actual_pre['referencias_estruturais_invalidas']
            backup.mkdir(parents=True, exist_ok=False)
            with zipfile.ZipFile(backup/'bi_pcp_ajustar_integral.zip', 'w', zipfile.ZIP_DEFLATED) as z:
                for p in sorted(m.DST.rglob('*')):
                    if p.is_file():
                        z.write(p, 'ajustar/'+p.relative_to(m.DST).as_posix())
            with zipfile.ZipFile(backup/'bi_pcp_ajustar_integral.zip') as z:
                assert z.testzip() is None
                assert len(z.namelist()) == len(m.snapshot(m.DST))
                for p in m.DST.rglob('*'):
                    if p.is_file():
                        assert m.digest(z.read('ajustar/'+p.relative_to(m.DST).as_posix())) == m.digest(p.read_bytes())
            for p in staged:
                rel = p.relative_to(m.DST)
                if p.exists():
                    dest = backup/'arquivos_antes_limpeza'/rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(p.read_bytes())
                if p in originals and originals[p] is not None:
                    dest = backup/'arquivos_antes_reparo'/rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(originals[p])
            m.dump(backup/'estado_antes_reparo.json', {'hashes': dst_before, 'arquivos_criados_reparo': [str(p.relative_to(m.DST)) for p, b in originals.items() if b is None]})
        except BaseException:
            write_changes(originals)
            raise
        # Backup validado e estrutura íntegra: aplica somente a limpeza.
        try:
            write_changes(cleanup)
            actual = m.inventory(m.DST)
            actual_post = structural_validation(actual, {}, dead)
            actual_audit = audit_final(actual, {}, dead)
            assert not actual_post['referencias_estruturais_invalidas']
            assert not actual_audit['referencias_354_removidas']
            assert len(actual['measures']) == 39 and len(actual['visuals']) == 47
            for k in preserved:
                assert actual['measures'][k]['block'] == d['measures'][k]['block']
            assert m.snapshot(m.REF) == ref_before
            assert m.snapshot(m.DST) == {**{p: h for p, h in dst_before.items() if (m.DST/p) not in staged},
                                        **{p.relative_to(m.DST).as_posix(): m.digest(b) for p, b in staged.items() if b is not None}}
        except BaseException:
            with zipfile.ZipFile(backup/'bi_pcp_ajustar_integral.zip') as z:
                for p in cleanup:
                    member = 'ajustar/'+p.relative_to(m.DST).as_posix()
                    if member in z.namelist():
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_bytes(z.read(member))
            m.dump(backup/'falha_limpeza.json', {'status': 'LIMPEZA_REVERTIDA_PARA_BACKUP_ESTRUTURAL_VALIDO'})
            raise
        # Apaga apenas diretórios vazios dos dez visuais comprovados.
        for key in plan['remover_visuais']:
            folder = d['visuals'][tuple(key)]['path'].parent
            if folder.exists() and not any(folder.iterdir()):
                folder.rmdir()
        manifest = {'status': 'APLICADO_COM_CONFLITOS_PREEXISTENTES' if conflicts else 'APLICADO_VALIDADO',
                    'referencia_somente_leitura': str(m.REF), 'destino': str(m.DST),
                    'RESTAURADO_ESTRUTURALMENTE': {**restored, 'consultas_M_auxiliares': auxiliaries},
                    'NAO_RESTAURADO': {'medidas': ['d_Clientes[Última Compra]'],
                                        'colunas': {t: info['nao_restaurado'] for t, info in restored.items()},
                                        'FATURAMENTO': 'NÃO RESTAURADA: sem consumidor funcional atual; depende de FATLIQUIDO histórico'},
                    'PRESERVADO_NOVO': report['preservado'], 'REMOVIDO': actions, 'CONFLITOS': conflicts,
                    'resumo': report, 'diagnostico_fonte': str(diagnostic_out),
                    'auditoria_destino': str(out/'auditoria_destino_final.json'),
                    'grafo_destino': str(out/'grafo_funcional_destino_final.json'),
                    'hashes_referencia_antes': ref_before, 'hashes_referencia_depois': m.snapshot(m.REF),
                    'hashes_destino_antes_reparo': dst_before, 'hashes_destino_final': m.snapshot(m.DST),
                    'catalogo_dax_original': d['measures'][('Medidas', 'Catalogo 26 Exibicao')]['dax'],
                    'catalogo_bloco_sha256_original': m.digest(d['measures'][('Medidas', 'Catalogo 26 Exibicao')]['block'].encode('utf-8'))}
        m.dump(backup/'manifesto_migracao_final_pcp.json', manifest)
        report['backup'] = str(backup)
        report['manifesto'] = str(backup/'manifesto_migracao_final_pcp.json')
    else:
        assert m.snapshot(m.DST) == dst_before and m.snapshot(m.REF) == ref_before
    m.dump(out/'resultado_terminal.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
