"""Limpeza final autorizada PCP. Prévia por padrão; --apply grava no destino.

Requer backup integral já verificado. Valida somente o conjunto final, nunca
dependências intermediárias entre as medidas históricas aprovadas.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import zipfile

import migrar_limpeza_final_pcp as m
import aplicar_migracao_final_pcp as a
import corrigir_fase2_pcp as f

PROTECTED = {'d_Clientes', 'd_Cidades', 'f_OP_Componentes', 'f_ficha_tecnica',
             'f_ficha_tecnica_ok', 'f_ficha_tecnica_flow'}


def source(obj):
    match = re.search(r'^(\t+)source\s*=\s*', obj['block'], re.M)
    if not match:
        return ''
    text = obj['block'][match.end():]
    end = re.search(r'^'+re.escape(match[1])+r'\S', text, re.M)
    return text[:end.start() if end else len(text)].strip().strip('`').strip()


def dax_errors(dax, table, inv, local_columns=()):
    """Resolve referências DAX com escopo de tabela e colunas virtuais explícitas."""
    tables = {t.casefold(): t for t in inv['tables']}
    measures = {n.casefold() for _, n in inv['measures']}
    cols = {t: {c.casefold() for c in cs} for t, cs in inv['columns'].items()}
    code = a.executable(dax)
    variables = {x.casefold() for x in re.findall(r'\bVAR\s+(\w+)', code, re.I)}
    extensions = {x.replace('""', '"').casefold() for x in re.findall(r'"((?:""|[^"])*)"', dax)}
    extensions |= {x.casefold() for x in local_columns}
    errors = []
    for rawt, n in a.QUALIFIED.findall(code):
        t = m.clean(rawt)
        if t.casefold() in variables:
            continue
        canonical = tables.get(t.casefold())
        if canonical is None:
            errors.append({'tipo': 'tabela', 'referencia': t})
        elif n.casefold() not in cols[canonical] and (canonical, n) not in inv['measures']:
            if not any(ta.casefold() == t.casefold() and na.casefold() == n.casefold() for ta, na in inv['measures']):
                errors.append({'tipo': 'coluna', 'referencia': f'{t}[{n}]'})
    rest = a.QUALIFIED.sub('', code)
    for n in re.findall(r'\[([^\]]+)\]', rest):
        if n.casefold() not in measures | cols.get(table, set()) | extensions:
            errors.append({'tipo': 'medida' if table == 'Medidas' else 'coluna', 'referencia': '['+n+']'})
    # Tabelas usadas como argumentos também precisam existir, sem [coluna].
    bare = re.sub(r'\[[^\]]+\]', '', rest)
    for raw in re.findall(r"'(?:''|[^'])*'|\b(?:d_|f_|tmp_|TMP_|LocalDateTable_|DateTableTemplate_)[\w-]+", bare):
        t = m.clean(raw)
        if t.casefold() not in tables and t.casefold() not in variables:
            errors.append({'tipo': 'tabela', 'referencia': t})
    return errors


def report_refs(obj, path='$', scope=None):
    """Resolve SourceRef.Entity e SourceRef.Source pelo From do escopo local."""
    scope = scope or {}
    if isinstance(obj, dict):
        scope = dict(scope)
        for item in obj.get('From', []):
            if isinstance(item, dict) and item.get('Name') and item.get('Entity'):
                scope[item['Name']] = item['Entity']
                yield 'Table', item['Entity'], None, path+'.From'
        for typ in ('Measure', 'Column'):
            if isinstance(obj.get(typ), dict):
                value = obj[typ]
                sr = value.get('Expression', {}).get('SourceRef', {})
                yield typ, sr.get('Entity') or scope.get(sr.get('Source')), value.get('Property'), path
        for key, value in obj.items():
            if key in {'metadata', 'queryRef'} and isinstance(value, str) and '.' in value:
                field = re.sub(r'^(?:Sum|Min|Max|Avg|Count|CountNonNull)\((.*)\)$', r'\1', value)
                t, n = field.split('.', 1)
                yield 'Field', t, n, path+'.'+key
            if key == 'SourceRef' and isinstance(value, dict):
                yield 'Table', value.get('Entity') or scope.get(value.get('Source')), None, path+'.'+key
            yield from report_refs(value, path+'.'+key, scope)
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            yield from report_refs(item, path+f'[{i}]', scope)


def report_audit(inv, changes):
    rows, invalid, visual_checks = [], [], []
    for path in inv['report'].rglob('*.json'):
        text = a.text_at(path, changes)
        if not text:
            continue
        obj = json.loads(text)
        file_rows = []
        for typ, t, n, loc in report_refs(obj):
            valid = t in inv['tables']
            if typ == 'Measure':
                valid &= (t, n) in inv['measures']
            elif typ == 'Column':
                valid &= n in inv['columns'].get(t, {})
            elif typ == 'Field':
                valid &= n in inv['columns'].get(t, {}) or (t, n) in inv['measures']
            row = dict(arquivo=str(path.relative_to(m.DST)), tipo=typ, tabela=t,
                       objeto=n, caminho=loc, valida=valid)
            rows.append(row)
            file_rows.append(row)
            if not valid:
                invalid.append(row)
        if path.name == 'visual.json':
            visual_checks.append(dict(arquivo=str(path.relative_to(m.DST)),
                                      referencias=len(file_rows), invalidas=sum(not x['valida'] for x in file_rows)))
    return dict(referencias=rows, invalidas=invalid, visuais_verificados=visual_checks)


def linguistic(text):
    match = re.search(r'linguisticMetadata\s*=\s*', text)
    if not match:
        return None
    obj, end = json.JSONDecoder().raw_decode(text[match.end():])
    return match, obj, end


def clean_culture(text, inv):
    result = linguistic(text)
    if not result:
        return text, []
    match, obj, end = result
    removed = []
    for name, entity in list(obj.get('Entities', {}).items()):
        binding = entity.get('Definition', {}).get('Binding', {})
        t, n = binding.get('ConceptualEntity'), binding.get('ConceptualProperty')
        if t and (t not in inv['tables'] or n and n not in inv['columns'].get(t, {}) and (t, n) not in inv['measures']):
            removed.append(name)
            del obj['Entities'][name]
    if removed:
        for name, relation in list(obj.get('Relationships', {}).items()):
            encoded = json.dumps(relation, ensure_ascii=False)
            binding = relation.get('Binding', {}).get('ConceptualEntity')
            if binding and binding not in inv['tables'] or any(json.dumps(x, ensure_ascii=False) in encoded for x in removed):
                del obj['Relationships'][name]
        text = text[:match.end()]+json.dumps(obj, ensure_ascii=False, separators=(',', ':'))+text[match.end()+end:]
    return text, removed


def declarations(text, kind):
    # Inclui nomes repetidos em pais diferentes, ao contrário de um dict global.
    pattern = re.compile(r'^(\t+)'+kind+r"\s+('(?:''|[^'])*'|[^=\r\n]+?)\s*(?:=|(?=\r?$))", re.M)
    out = []
    for match in pattern.finditer(text):
        nxt = re.search(r'^'+re.escape(match[1])+r'\S', text[match.end():], re.M)
        end = match.end()+nxt.start() if nxt else len(text)
        out.append((m.clean(match[2]), match.start(), end, text[match.start():end]))
    return out


def snapshot_cleanup(text, inv, actions, file):
    def remove(entries, reason):
        nonlocal text
        if entries:
            text = m.remove_spans(text, [(x[1], x[2]) for x in entries])
            actions.append(dict(acao='LIMPAR_BLOCOS_SNAPSHOT', arquivo=file,
                                motivo=reason, objetos=[x[0] for x in entries]))
    remove([x for x in declarations(text, 'table') if x[0] not in inv['tables']], 'Tabela ausente no modelo final')
    # Edita cada tabela individualmente para manter o escopo das colunas.
    for t, start, end, block in reversed(declarations(text, 'table')):
        edits = []
        for kind in ('measure', 'column'):
            for n, obj in m.objects(block, kind).items():
                absent = (t, n) not in inv['measures'] if kind == 'measure' else n not in inv['columns'][t]
                errors = dax_errors(obj['dax'], t, inv) if obj['dax'] else []
                if absent or errors:
                    edits.append((obj['start'], obj['end']))
                    actions.append(dict(acao='LIMPAR_OBJETO_SNAPSHOT', arquivo=file, tipo=kind,
                                        objeto=f'{t}[{n}]', motivo='Ausente no modelo final' if absent else errors))
        new = m.remove_spans(block, edits)
        text = text[:start]+new+text[end:]
    valid_rel = {x['relationship'] for x in a.relationships(inv, {})}
    remove([x for x in declarations(text, 'relationship') if x[0] not in valid_rel], 'Relacionamento histórico ausente no modelo final')
    remove([x for x in declarations(text, 'variation') if any(xid not in valid_rel for xid in re.findall(r'^\s+relationship: (.+)$', x[3], re.M))],
           'Variation de relacionamento histórico')
    expressions = {m.clean(x) for x in re.findall(r'^expression (.+?) =', m.read(inv['model']/'definition/expressions.tmdl'), re.M)}
    remove([x for x in declarations(text, 'expression') if x[0] not in expressions], 'Consulta M histórica ausente no modelo final')
    # Os snapshots M não devem continuar consumindo consultas históricas removidas.
    available = set(inv['tables']) | expressions
    def missing_m(block):
        code = re.sub(r'//[^\n]*|/\*.*?\*/|#"(?:""|[^"])*"|"(?:""|[^"])*"', '', block, flags=re.S)
        local = set(re.findall(r'\b(\w+)\s*=', code))
        return set(re.findall(r'\b(?:tmp_|TMP_|d_|f_)[\wÀ-ÿ]*', code))-local-available
    remove([x for x in declarations(text, 'partition') if '= m' in x[3].splitlines()[0] and missing_m(x[3])], 'Partição snapshot consome consulta histórica ausente')
    remove([x for x in declarations(text, 'expression') if missing_m(x[3])], 'Expressão snapshot consome consulta histórica ausente')
    # Hierarquias/ordenação do snapshot acompanham as colunas efetivamente mantidas.
    for t, start, end, block in reversed(declarations(text, 'table')):
        cs = set(m.objects(block, 'column'))
        dead_levels = [x for x in declarations(block, 'level')
                       if any(m.clean(c) not in cs for c in re.findall(r'^\s+column: (.+)$', x[3], re.M))]
        block = m.remove_spans(block, [(x[1], x[2]) for x in dead_levels])
        block = re.sub(r'^\s+sortByColumn: (.+)\n', lambda x: '' if m.clean(x[1]) not in cs else x[0], block, flags=re.M)
        text = text[:start]+block+text[end:]
    text, aliases = clean_culture(text, inv)
    if aliases:
        actions.append(dict(acao='LIMPAR_CULTURE_SNAPSHOT', arquivo=file, entradas=aliases))
    text = re.sub(r'(annotation PBI_QueryOrder = )(\[[^\n]*\])',
                  lambda x: x[1]+json.dumps([n for n in json.loads(x[2]) if n in available], ensure_ascii=False, separators=(',', ':')), text)
    return text


def full_audit(inv, changes, historical):
    structure = f.validate(inv, changes)
    errors = list(structure['referencias_estruturais_invalidas'])
    units = []
    for t, entry in inv['tables'].items():
        for kind in ('measure', 'column'):
            for n, obj in m.objects(entry['text'], kind).items():
                if obj['dax']:
                    units.append((t, n, kind, obj['dax']))
        for n, obj in m.objects(entry['text'], 'partition').items():
            if '= calculated' in obj['block'].splitlines()[0]:
                units.append((t, n, 'calculated table', source(obj)))
    for t, n, kind, dax in units:
        local_columns = inv['columns'][t] if kind == 'calculated table' else ()
        errors += [dict(objeto=f'{t}[{n}]', categoria=kind, **e) for e in dax_errors(dax, t, inv, local_columns)]
    structure['referencias_estruturais_invalidas'] = errors
    report = report_audit(inv, changes)
    culture_errors, culture_measures, culture_entries = [], set(), 0
    for path in (inv['model']/'definition/cultures').glob('*.tmdl'):
        text = a.text_at(path, changes)
        result = linguistic(text)
        if result:
            _, obj, _ = result
            culture_entries += len(obj.get('Entities', {}))
            _, invalid = clean_culture(text, inv)
            culture_errors += invalid
            for entity in obj.get('Entities', {}).values():
                binding = entity.get('Definition', {}).get('Binding', {})
                key = (binding.get('ConceptualEntity'), binding.get('ConceptualProperty'))
                if key in inv['measures']:
                    culture_measures.add(key)
    assert culture_measures == set(inv['measures']), 'Culture de medida preservada ausente'
    auxiliary_errors, auxiliary_counts = [], Counter()
    relationship_ids = {x['relationship'] for x in structure['relacionamentos']}
    for path in (inv['model']/'TMDLScripts').glob('*.tmdl'):
        text = a.text_at(path, changes)
        for t, _, _, block in declarations(text, 'table'):
            if t not in inv['tables']:
                auxiliary_errors.append(dict(arquivo=path.name, tabela=t))
                continue
            for kind in ('measure', 'column'):
                for n, obj in m.objects(block, kind).items():
                    auxiliary_counts['snapshot_'+kind] += 1
                    auxiliary_errors += [dict(arquivo=path.name, objeto=f'{t}[{n}]', **e) for e in dax_errors(obj['dax'], t, inv)]
                    if kind == 'measure' and (t, n) not in inv['measures'] or kind == 'column' and n not in inv['columns'][t]:
                        auxiliary_errors.append(dict(arquivo=path.name, objeto=f'{t}[{n}]', erro='Definição histórica restante'))
            for prop, value in re.findall(r'^\s+(column|sortByColumn|relationship|defaultHierarchy):\s*(.+)$', block, re.M):
                value = value.strip()
                valid = True
                if prop in {'column', 'sortByColumn'}:
                    valid = m.clean(value) in inv['columns'][t]
                elif prop == 'relationship':
                    valid = value in relationship_ids
                elif prop == 'defaultHierarchy':
                    target, name = value.rsplit('.', 1)
                    valid = m.clean(name) in m.objects(inv['tables'].get(m.clean(target), {}).get('text', ''), 'hierarchy')
                if not valid:
                    auxiliary_errors.append(dict(arquivo=path.name, objeto=t, propriedade=prop, valor=value))
            for n, obj in m.objects(block, 'partition').items():
                if '= calculated' in obj['block'].splitlines()[0]:
                    auxiliary_errors += [dict(arquivo=path.name, objeto=f'{t}[{n}]', **e)
                                         for e in dax_errors(source(obj), t, inv, inv['columns'][t])]
        for n, _, _, block in declarations(text, 'relationship'):
            auxiliary_counts['snapshot_relationship'] += 1
            for endpoint in re.findall(r'^\s+(?:from|to)Column: (.+)$', block, re.M):
                t, c = endpoint.strip().rsplit('.', 1)
                if m.clean(c) not in inv['columns'].get(m.clean(t), {}):
                    auxiliary_errors.append(dict(arquivo=path.name, relacionamento=n, endpoint=endpoint))
        _, bad = clean_culture(text, inv)
        auxiliary_errors += [dict(arquivo=path.name, culture=x) for x in bad]
    for path in (inv['model']/'DAXQueries').glob('*.dax'):
        text = a.text_at(path, changes)
        auxiliary_errors += [dict(arquivo=path.name, **e) for e in dax_errors(text, '', inv)]
        auxiliary_counts['daxqueries'] += 1
    description = inv['columns']['f_OP_Componentes']['descricao_comp']['dax']
    related = [x for x in structure['relacionamentos'] if x.get('fromTable') == 'f_OP_Componentes'
               and x.get('toTable') == 'f_ficha_tecnica']
    assert m.norm(description) == m.norm('RELATED(f_ficha_tecnica[DESC_COMPONENTE])') and related
    specifics = dict(descricao_comp=dict(dax=description, referencias_validas=True,
                                         relacionamentos=[x['relationship'] for x in related]),
                     tabelas_protegidas=sorted(PROTECTED),
                     calculadas_verificadas=dict(Counter(kind for _, _, kind, _ in units)))
    return dict(modelo=structure, report=report, culture=dict(invalidas=culture_errors,
                entradas=culture_entries, medidas_preservadas=len(culture_measures)),
                auxiliares=dict(invalidas=auxiliary_errors, verificados=dict(auxiliary_counts)),
                verificacoes_especificas=specifics, medidas_historicas_restantes=sorted(set(inv['measures']) & historical))


def assert_valid(audit):
    assert not audit['modelo']['relacionamentos_invalidos']
    assert not audit['modelo']['referencias_estruturais_invalidas'], audit['modelo']['referencias_estruturais_invalidas']
    assert not audit['report']['invalidas'], audit['report']['invalidas']
    assert not audit['culture']['invalidas'], audit['culture']['invalidas']
    assert not audit['auxiliares']['invalidas'], audit['auxiliares']['invalidas']
    assert not audit['medidas_historicas_restantes']


def main(apply):
    backup = Path(m.read(m.OUT/'backup_final_atual.txt').strip())
    assert backup.resolve().is_relative_to((m.ROOT/'backups/bi_pcp').resolve())
    before = json.loads(m.read(backup/'snapshot_destino_antes.json'))
    ref_before = json.loads(m.read(backup/'snapshot_referencia_somente_leitura.json'))
    assert m.snapshot(m.DST) == before, 'Destino mudou depois do backup'
    assert m.snapshot(m.REF) == ref_before
    long_backup = Path('\\\\?\\'+str((backup/'ajustar').resolve()))
    assert m.snapshot(long_backup) == before
    with zipfile.ZipFile(backup/'ajustar_completo.zip') as z:
        assert z.testzip() is None
        assert {n.removeprefix('ajustar/'):m.digest(z.read(n)) for n in z.namelist()} == before
    r, d = m.inventory(m.REF), m.inventory(m.DST)
    plan = json.loads(m.read(backup/'diagnostico_pre_alteracao.json'))
    historical = {tuple(k) for k in plan['remover_medidas']}
    selected = historical & set(d['measures'])
    preserved = set(r['measures']) | {('Medidas', 'Catalogo 26 Exibicao')}
    assert len(historical) == 354 and len(selected) == 342
    assert not selected & preserved, 'Reclassificação entre as 39 preservadas'
    assert len(r['measures']) == 38 and len(preserved) == 39
    assert set(d['measures']) == selected | preserved and len(d['measures']) == 381
    assert historical - selected == {('Medidas', n) for n in f.NAMES}
    assert all(m.norm(d['measures'][k]['dax']) == m.norm(r['measures'][k]['dax']) for k in r['measures'])
    assert PROTECTED <= set(d['tables'])
    plan['remover_medidas'] = [list(k) for k in sorted(selected)]
    changes, actions = m.stage(r, d, plan)
    final = a.view(d, changes)
    assert set(final['measures']) == preserved
    assert all(final['measures'][k]['block'] == d['measures'][k]['block'] for k in preserved)
    assert m.norm(final['columns']['f_OP_Componentes']['descricao_comp']['dax']) == m.norm('RELATED(f_ficha_tecnica[DESC_COMPONENTE])')
    for t in plan['remover_tabelas']:
        consumers = []
        for name, entry in final['tables'].items():
            if re.search(r'(?<![\w])'+re.escape(t)+r'(?![\w])', entry['text']):
                consumers.append(name)
        assert not consumers, consumers
    # Remoção cirúrgica das formatações ABC preexistentes em visuais mistos.
    report_before = report_audit(final, changes)
    stale = {(x['tabela'], x['objeto']) for x in report_before['invalidas'] if x['tipo'] in {'Measure', 'Column', 'Field'} and x['tabela']}
    report_log = []
    dead_report = {(t.casefold(), n.casefold()) for t, n in stale}
    # Selectors podem armazenar o campo como Sum(Tabela.Coluna).
    dead_report |= {(func+'('+t.casefold(), n.casefold()+')') for t, n in stale
                    for func in ('sum', 'min', 'max', 'avg', 'count', 'countnonnull')}
    for path in d['report'].rglob('*.json'):
        text = a.text_at(path, changes)
        if not text:
            continue
        original = json.loads(text)
        cleaned = m.report_cleanup(original, dead_report, report_log, str(path.relative_to(m.DST)))
        if cleaned != original:
            changes[path] = f.payload(path.read_bytes(), json.dumps(cleaned, ensure_ascii=False, indent=2)+'\n')
    actions += [dict(acao='REMOVER_REFERENCIA_REPORT_PREEXISTENTE', **x) for x in report_log]
    for path in (d['model']/'TMDLScripts').glob('*.tmdl'):
        text = a.text_at(path, changes)
        new = snapshot_cleanup(text, final, actions, str(path.relative_to(m.DST)))
        if new != text:
            changes[path] = f.payload(path.read_bytes(), new)
    # Preserva o BOM e as quebras de linha dos arquivos tocados.
    for path, data in list(changes.items()):
        if data is not None:
            changes[path] = f.payload(path.read_bytes(), data.decode('utf-8-sig'))
    audit = full_audit(final, changes, historical)
    # Nenhuma referência funcional de um visual sobrevivente pode desaparecer.
    before_report = report_audit(a.view(d, {}), {})
    valid_before = {}
    for row in before_report['referencias']:
        key = (row['tipo'], row['tabela'], row['objeto'])
        functional = row['tabela'] in final['tables']
        if row['tipo'] == 'Measure':
            functional &= (row['tabela'], row['objeto']) in final['measures']
        elif row['tipo'] in {'Column', 'Field'}:
            functional &= row['objeto'] in final['columns'].get(row['tabela'], {}) or (row['tabela'], row['objeto']) in final['measures']
        if functional:
            valid_before.setdefault(row['arquivo'], set()).add(key)
    valid_after = {}
    for row in audit['report']['referencias']:
        valid_after.setdefault(row['arquivo'], set()).add((row['tipo'], row['tabela'], row['objeto']))
    removed_files = {str(p.relative_to(m.DST)) for p, data in changes.items() if data is None}
    assert all(refs <= valid_after.get(path, set()) for path, refs in valid_before.items() if path not in removed_files), 'Referência funcional perdida no Report'
    for path in (d['model']/'definition/cultures').glob('*.tmdl'):
        initial = linguistic(m.read(path))[1]['Entities']
        kept = linguistic(a.text_at(path, changes))[1]['Entities']
        assert all(entity == initial[name] for name, entity in kept.items())
        assert len(initial)-len(kept) == 342
    m.dump(backup/'validacao_final_previa.json', audit)
    with zipfile.ZipFile(backup/'previa_arquivos_finais.zip', 'w', zipfile.ZIP_DEFLATED) as z:
        for path, data in changes.items():
            if data is not None:
                z.writestr(path.relative_to(m.DST).as_posix(), data)
    assert_valid(audit)
    assert len(audit['report']['visuais_verificados']) == 47
    for t in PROTECTED:
        assert d['tables'][t]['path'] not in changes
    # Tabelas funcionais e relacionamentos mantidos integralmente.
    assert all(entry['path'] not in changes for t, entry in d['tables'].items()
               if t != 'Medidas' and t not in plan['remover_tabelas'])
    assert d['model']/'definition/relationships.tmdl' not in changes
    files = [dict(arquivo=path.relative_to(m.DST).as_posix(),
                  acao='EXCLUIR' if data is None else 'EDITAR', sha_antes=m.digest(path.read_bytes()),
                  sha_depois=m.digest(data) if data is not None else None) for path, data in changes.items()]
    m.dump(backup/'plano_limpeza_final.json', dict(acoes=actions, arquivos=files, referencias_obsoletas_adicionais=sorted(stale)))
    counts = Counter(x['acao'] for x in actions)
    print(json.dumps(dict(modo='APLICAR' if apply else 'PREVIA', medidas_finais=len(final['measures']),
                         tabelas_finais=len(final['tables']), visuais_finais=len(audit['report']['visuais_verificados']),
                         acoes=dict(counts), erros_modelo=len(audit['modelo']['referencias_estruturais_invalidas']),
                         erros_report=len(audit['report']['invalidas']), erros_auxiliares=len(audit['auxiliares']['invalidas'])), ensure_ascii=False))
    if not apply:
        assert m.snapshot(m.DST) == before and m.snapshot(m.REF) == ref_before
        return
    assert m.snapshot(m.DST) == before and m.snapshot(m.REF) == ref_before
    a.write_changes(changes)
    current = m.inventory(m.DST)
    after = m.snapshot(m.DST)
    expected = dict(before)
    for row in files:
        if row['acao'] == 'EXCLUIR':
            del expected[row['arquivo']]
        else:
            expected[row['arquivo']] = row['sha_depois']
    assert after == expected
    post = full_audit(current, {}, historical)
    m.dump(backup/'validacao_final_modelo_report.json', post)
    assert_valid(post)
    assert m.snapshot(m.REF) == ref_before
    assert set(current['measures']) == preserved
    assert all(current['measures'][k]['block'] == d['measures'][k]['block'] for k in preserved)
    summary = dict(antes=dict(medidas=381, historicas_pendentes=342, tabelas=42, visuais=57),
                   removido=dict(medidas=342, medidas_fase2=12, total_historico=354, tabelas=1, visuais=10,
                                 culture=counts['REMOVER_CULTURE'], TMDLScripts=counts['LIMPAR_TMDLSCRIPT'],
                                 DAXQueries=counts['LIMPAR_DAXQUERY'], referencias_report=counts['REMOVER_REFERENCIA_REPORT']+counts['REMOVER_REFERENCIA_REPORT_PREEXISTENTE']),
                   depois=dict(medidas=len(current['measures']), tabelas=len(current['tables']), visuais=len(current['visuals']),
                               relacionamentos=len(post['modelo']['relacionamentos']), relacionamentos_invalidos=0,
                               referencias_invalidas_modelo=0, referencias_tabelas_inexistentes=0,
                               referencias_colunas_inexistentes=0, referencias_medidas_inexistentes=0,
                               calculated_columns_invalidas=0, calculated_tables_invalidas=0,
                               REFERENCIAS_INVALIDAS_REPORT=0, referencias_invalidas_culture=0, referencias_invalidas_auxiliares=0),
                   comparacao_referencia=dict(comuns_identicas=38, extras_legitimas=['Catalogo 26 Exibicao'], divergentes=[]),
                   backup=str(backup), manifesto=str(backup/'manifesto_migracao_final_pcp.json'),
                   metodo=post['modelo']['metodo'])
    manifest = dict(status='LIMPEZA_FINAL_APLICADA_VALIDACAO_ESTATICA_APROVADA', destino=str(m.DST), referencia=str(m.REF),
                    resultado=summary, PRESERVADO=dict(medidas_nucleo=[list(k) for k in sorted(r['measures'])],
                    Catalogo_26_Exibicao=dict(dax=d['measures'][('Medidas','Catalogo 26 Exibicao')]['dax'], bloco_inalterado=True),
                    tabelas_funcionais=sorted(current['tables']), tabelas_protegidas_inalteradas=sorted(PROTECTED),
                    visuais=[list(k) for k in sorted(current['visuals'])],
                    visuais_novos_legitimos=[list(k) for k in sorted(set(current['visuals'])-set(r['visuals']))],
                    visuais_modificados_legitimos_destino=[list(k) for k in sorted(set(current['visuals']) & set(r['visuals']))
                                                          if d['visuals'][k]['obj'] != r['visuals'][k]['obj']],
                    referencias_funcionais_report_preservadas=True, culture_preservada_sem_substituir_referencia=True),
                    REMOVIDO=dict(medidas_etapa=[list(k) for k in sorted(selected)], medidas_fase2=[list(k) for k in sorted(historical-selected)],
                    total_historico_aplicado=354, tabelas=plan['remover_tabelas'], visuais=plan['remover_visuais'],
                    referencias_report_preexistentes=[list(k) for k in sorted(stale)], acoes=actions),
                    REPARADO_ANTERIORMENTE=['d_Clientes','d_Cidades','tmp_Estados','tmp_Cidades','tmp_Cidade_Representante',
                                           'f_OP_Componentes[descricao_comp] = RELATED(f_ficha_tecnica[DESC_COMPONENTE])'],
                    arquivos_alterados=files, referencia_inalterada_sha256=True,
                    snapshots=dict(antes='snapshot_destino_antes.json', depois='snapshot_destino_depois.json', referencia='snapshot_referencia_somente_leitura.json'),
                    backup_integral=dict(pasta='ajustar', zip='ajustar_completo.zip', arquivos=len(before), sha256_zip=m.digest((backup/'ajustar_completo.zip').read_bytes())),
                    validacao='validacao_final_modelo_report.json')
    m.dump(backup/'snapshot_destino_depois.json', after)
    m.dump(backup/'manifesto_migracao_final_pcp.json', manifest)
    m.dump(backup/'resultado_terminal.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    main(parser.parse_args().apply)
