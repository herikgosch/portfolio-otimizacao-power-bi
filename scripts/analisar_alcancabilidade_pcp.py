"""Inventario de alcançabilidade funcional completo para um PBIP.

O ponto de partida é exclusivamente o Report.  Artefatos de histórico (culture,
DAXQueries e TMDLScripts) nunca criam consumidores funcionais.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "saidas"
RE_TABLE = re.compile(r"^table\s+('(?:''|[^'])*'|[^\r\n]+)", re.M | re.I)
RE_COL = re.compile(r"^\s*column\s+('(?:''|[^'])*'|[^\r\n=]+)", re.M | re.I)
RE_MEASURE = re.compile(r"^\s*measure\s+('(?:''|[^'])*'|[^=\r\n]+)\s*=", re.M | re.I)
RE_REF = re.compile(r"(?:(?:'((?:''|[^'])+)'|([\wÀ-ÿ ]+))\[([^\]]+)\])")
RE_REL = re.compile(r"(?:fromColumn|toColumn):\s*(?:'((?:''|[^'])+)'|([^\.\r\n]+))\.('(?:''|[^'])*'|[^\r\n]+)", re.I)

def clean(s: str) -> str:
    s = unicodedata.normalize("NFC", s.strip())
    return s[1:-1].replace("''", "'") if s.startswith("'") and s.endswith("'") else s

def dirs(bi: str):
    base = ROOT / bi
    model = next(p for p in base.iterdir() if p.is_dir() and p.name.endswith('.SemanticModel'))
    report = next(p for p in base.iterdir() if p.is_dir() and p.name.endswith('.Report'))
    return model, report

def blocks(text: str, pat: re.Pattern):
    found = list(pat.finditer(text))
    for i, m in enumerate(found):
        yield clean(m.group(1)), text[m.start(): found[i+1].start() if i+1 < len(found) else len(text)]

def walk(obj, entity=None):
    """Extrai pares (tipo, tabela, propriedade) das expressões JSON do Report."""
    if isinstance(obj, dict):
        # Expressões Power BI sempre carregam Entity no SourceRef contido em Expression.
        for typ in ('Measure', 'Column', 'HierarchyLevel'):
            x = obj.get(typ)
            if isinstance(x, dict) and isinstance(x.get('Property'), str):
                expr = x.get('Expression', {})
                source = expr.get('SourceRef', {}) if isinstance(expr, dict) else {}
                if isinstance(source, dict) and isinstance(source.get('Entity'), str):
                    yield typ, source['Entity'], x['Property']
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj: yield from walk(v)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bi', required=True)
    ns = ap.parse_args()
    model, report = dirs(ns.bi)
    tables, columns, measures, dax = {}, defaultdict(set), {}, {}
    for f in (model/'definition'/'tables').glob('*.tmdl'):
        text = f.read_text(encoding='utf-8-sig', errors='replace')
        tm = RE_TABLE.search(text)
        table = clean(tm.group(1)) if tm else f.stem
        tables[table] = f
        for col, _ in blocks(text, RE_COL): columns[table].add(col)
        for name, block in blocks(text, RE_MEASURE):
            measures[name] = table
            # DAX encerra nas propriedades da medida, mas referências posteriores
            # de metadados não afetam a extração de objetos e são inofensivas aqui.
            dax[name] = block

    # Indexação sem diferenciar caixa, para DAX e JSON.
    measure_key = {unicodedata.normalize("NFC", x).strip().casefold(): x for x in measures}
    table_key = {unicodedata.normalize("NFC", x).strip().casefold(): x for x in tables}
    deps_m, deps_t = defaultdict(set), defaultdict(set)
    for name, code in dax.items():
        for quoted, bare, prop in RE_REF.findall(code):
            table = clean(quoted or bare)
            realtable = table_key.get(unicodedata.normalize("NFC", table).strip().casefold())
            if realtable:
                deps_t[name].add(realtable)
                # Apenas uma coluna conhecida é referência de coluna; [medida] sem
                # qualificador é tratada abaixo.
        for ref in re.findall(r'(?<![\w])\[([^\[\]]+)\]', code):
            real = measure_key.get(unicodedata.normalize("NFC", ref).strip().casefold())
            if real and real != name: deps_m[name].add(real)

    visual_rows, roots, report_columns = [], defaultdict(set), defaultdict(set)
    for f in report.rglob('*.json'):
        if f.name != 'visual.json': continue
        try: obj = json.loads(f.read_text(encoding='utf-8-sig'))
        except (json.JSONDecodeError, UnicodeDecodeError): continue
        page = f.parents[2].name
        vid = obj.get('name', f.parent.name)
        vtype = obj.get('visual', {}).get('visualType', '')
        used_m, used_c = set(), set()
        for typ, table, prop in walk(obj):
            table = table_key.get(unicodedata.normalize("NFC", table).strip().casefold(), table)
            if typ == 'Measure':
                name = measure_key.get(unicodedata.normalize("NFC", prop).strip().casefold(), prop)
                if name in measures: used_m.add(name)
            else:
                used_c.add((table, prop))
        for m in used_m: roots[m].add((page, vid, vtype))
        for t,c in used_c: report_columns[t].add(c)
        visual_rows.append({'pagina':page,'visual_id':vid,'tipo':vtype,
                            'medidas':' | '.join(sorted(used_m,key=str.casefold)),
                            'colunas':' | '.join(f'{t}[{c}]' for t,c in sorted(used_c)),
                            '_m':used_m})

    # Relações são inventariadas; somente tabelas já funcionais podem justificar
    # a outra ponta. Isto evita apagar uma relação usada por filtros cruzados.
    reltext=(model/'definition'/'relationships.tmdl').read_text(encoding='utf-8-sig',errors='replace')
    rels=[]
    for raw in re.findall(r'(?ms)^relationship\s+.*?(?=^relationship\s|\Z)', reltext):
        ends=[]
        for qn,bn,col in RE_REL.findall(raw): ends.append((clean(qn or bn),clean(col)))
        if len(ends)==2: rels.append(tuple(ends))
    # Contaminação ABC/AA: qualquer raiz que dependa da família é candidata a
    # remoção do visual conforme a decisão funcional do PCP.
    legacy_seed={m for m in measures if re.search(r'abc|aa',m,re.I)}
    def closure(m, seen=None):
        seen=set() if seen is None else seen
        if m in seen:return seen
        seen.add(m)
        for d in deps_m[m]: closure(d,seen)
        return seen
    contaminated={m for m in roots if closure(m)&legacy_seed}
    # As raízes contaminadas não são preservadas. Recalcular o grafo a partir do
    # Report já conceitualmente limpo é essencial para capturar toda a cadeia.
    kept_roots=set(roots)-contaminated
    live_m, q = set(kept_roots), deque(kept_roots)
    while q:
        cur=q.popleft()
        for d in deps_m[cur]:
            if d not in live_m: live_m.add(d); q.append(d)
    dead_m=set(measures)-live_m
    for row in visual_rows:
        lm=row['_m'] & contaminated
        row['medidas_obsoletas_abc_aa']=' | '.join(sorted(lm,key=str.casefold))
        row['classificacao'] = ('REMOVER_VISUAL_LEGADO' if lm and row['_m'] <= contaminated
                                else 'REMOVER_REFERENCIAS_ABC_AA' if lm else 'MANTER_FUNCIONAL')
        del row['_m']
    # Colunas dos visuais inteiramente legados deixam de ser raízes também.
    live_tables=set()
    for row in visual_rows:
        if row['classificacao'] != 'REMOVER_VISUAL_LEGADO':
            for item in row['colunas'].split(' | '):
                if '[' in item: live_tables.add(item.split('[',1)[0])
    for m in live_m: live_tables |= deps_t[m]
    # A tabela que hospeda uma medida ainda funcional também é funcional.
    live_tables |= {measures[m] for m in live_m}
    changed=True
    while changed:
        changed=False
        for a,b in rels:
            if a[0] in live_tables and b[0] not in live_tables:
                live_tables.add(b[0]); changed=True
            elif b[0] in live_tables and a[0] not in live_tables:
                live_tables.add(a[0]); changed=True

    OUT.mkdir(exist_ok=True)
    def write(name, rows, fields):
        with (OUT/name).open('w',newline='',encoding='utf-8-sig') as f:
            w=csv.DictWriter(f,fieldnames=fields,delimiter=';');w.writeheader();w.writerows(rows)
    mrows=[]
    for m in sorted(measures,key=str.casefold):
        status='MANTER_FUNCIONAL' if m in live_m else 'REMOVER_MEDIDA_MORTA'
        mrows.append({'medida':m,'tabela':measures[m],'status':status,
                      'raiz_report':'SIM' if m in roots else 'NAO',
                      'visuais_raiz':' | '.join('/'.join(x) for x in sorted(roots[m])),
                      'dependencias':' | '.join(sorted(deps_m[m],key=str.casefold)),
                      'tabelas_dax':' | '.join(sorted(deps_t[m],key=str.casefold))})
    trows=[]
    for t in sorted(tables,key=str.casefold):
        tc=sum(1 for x in measures.values() if x==t)
        involved=[r for r in rels if t in {r[0][0],r[1][0]}]
        status='MANTER_FUNCIONAL' if t in live_tables else 'REMOVER_TABELA_MORTA'
        trows.append({'tabela':t,'colunas':len(columns[t]),'medidas':tc,'relacionamentos':len(involved),
                      'colunas_report':' | '.join(sorted(report_columns[t],key=str.casefold)),
                      'dependida_por_medida_funcional':'SIM' if any(t in deps_t[m] for m in live_m) else 'NAO',
                      'status':status,'motivo':'sem uso no Report ou DAX funcional' if status.startswith('REMOVER') else 'alcancavel funcionalmente'})
    write(f'inventario_alcancabilidade_{ns.bi}_medidas.csv',mrows,list(mrows[0]))
    write(f'inventario_alcancabilidade_{ns.bi}_tabelas.csv',trows,list(trows[0]))
    write(f'inventario_alcancabilidade_{ns.bi}_visuais.csv',visual_rows,[x for x in visual_rows[0]])
    summary={'medidas':len(measures),'tabelas':len(tables),'raizes_medidas':len(kept_roots),'raizes_removidas_abc_aa':len(contaminated),'dependencias_medidas_funcionais':len(live_m)-len(kept_roots),'medidas_mortas':len(dead_m),'medidas_contaminadas_abc_aa':len(contaminated),'tabelas_mortas':sum(t not in live_tables for t in tables),'visuais_legados':sum(r['classificacao']=='REMOVER_VISUAL_LEGADO' for r in visual_rows),'visuais_com_referencia_abc_aa':sum(r['classificacao']=='REMOVER_REFERENCIAS_ABC_AA' for r in visual_rows)}
    (OUT/f'inventario_alcancabilidade_{ns.bi}_resumo.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__ == '__main__': main()
