"""Aplica o inventário de alcance do PCP, com backup integral recuperável."""
from __future__ import annotations

import argparse, csv, datetime, json, re, shutil, zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
MEASURE=re.compile(r"^\s*measure\s+('(?:''|[^'])*'|[^=\r\n]+)\s*=",re.M|re.I)

def clean(s):
    s=s.strip()
    return s[1:-1].replace("''", "'") if s.startswith("'") and s.endswith("'") else s

def rows(name):
    with (ROOT/'saidas'/name).open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f,delimiter=';'))

def remove_measures(path, names):
    text=path.read_text(encoding='utf-8-sig')
    found=list(MEASURE.finditer(text)); spans=[]
    for i,m in enumerate(found):
        if clean(m.group(1)) in names:
            spans.append((m.start(),found[i+1].start() if i+1<len(found) else len(text)))
    for a,b in reversed(spans): text=text[:a]+text[b:]
    path.write_text(text,encoding='utf-8',newline='')
    return len(spans)

def remove_culture_entry(path, measure):
    text=path.read_text(encoding='utf-8-sig')
    start=text.find('linguisticMetadata = ')
    if start < 0: return False
    at=start+len('linguisticMetadata = ')
    data,end=json.JSONDecoder().raw_decode(text[at:])
    entities=data.get('Entities',{})
    remove=[k for k,v in entities.items() if isinstance(v,dict) and v.get('Definition',{}).get('Binding',{}).get('ConceptualProperty')==measure]
    for k in remove: del entities[k]
    if not remove:return False
    rendered=json.dumps(data,ensure_ascii=False,separators=(',',':'))
    path.write_text(text[:at]+rendered+text[at+end:],encoding='utf-8',newline='')
    return True

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--apply',action='store_true',required=True);ns=ap.parse_args()
    base=ROOT/'bi_pcp'; model=next(p for p in base.iterdir() if p.name.endswith('.SemanticModel')); report=next(p for p in base.iterdir() if p.name.endswith('.Report'))
    mr=rows('inventario_alcancabilidade_bi_pcp_medidas.csv'); tr=rows('inventario_alcancabilidade_bi_pcp_tabelas.csv'); vr=rows('inventario_alcancabilidade_bi_pcp_visuais.csv')
    dead={r['medida'] for r in mr if r['status']=='REMOVER_MEDIDA_MORTA'}
    dead_tables={r['tabela'] for r in tr if r['status']=='REMOVER_TABELA_MORTA'}
    legacy=[r for r in vr if r['classificacao']=='REMOVER_VISUAL_LEGADO']
    mixed=[r for r in vr if r['classificacao']=='REMOVER_REFERENCIAS_ABC_AA']
    # O backup é criado antes de qualquer escrita ou exclusão.
    stamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup=ROOT/'backups'/'bi_pcp'/stamp
    backup.mkdir(parents=True)
    # ZIP evita o limite de caminho do Windows em artefatos PBIP profundos,
    # preservando todos os arquivos e a árvore interna do BI.
    archive=backup/'bi_pcp_completo.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for source in base.rglob('*'):
            if source.is_file(): z.write(source,source.relative_to(base.parent))
    manifest={'backup':str(backup),'arquivo_backup':str(archive),'medidas_removidas':sorted(dead),'tabelas_removidas':sorted(dead_tables),'visuais_removidos':[r['visual_id'] for r in legacy],'referencias_visuais_removidas':[(r['visual_id'],r['medidas_obsoletas_abc_aa']) for r in mixed]}
    (backup/'manifesto_limpeza_estrutural_pcp.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    by_table={}
    for r in mr:
        if r['medida'] in dead: by_table.setdefault(r['tabela'],set()).add(r['medida'])
    removed=0
    for table,names in by_table.items(): removed+=remove_measures(model/'definition'/'tables'/f'{table}.tmdl',names)
    # Em visuais integralmente legados, remover o contêiner. Não há referências
    # externas a esses IDs, verificado antes da aplicação.
    for r in legacy:
        visual_dir=report/'definition'/'pages'/r['pagina']/'visuals'/r['visual_id']
        # Em pastas sincronizadas pelo OneDrive a remoção do diretório vazio pode
        # ficar momentaneamente bloqueada. Remover todos os artefatos do visual é
        # suficiente para o PBIP; o diretório vazio é inofensivo.
        if visual_dir.exists():
            for item in sorted(visual_dir.rglob('*'),key=lambda p:len(p.parts),reverse=True):
                if item.is_file(): item.unlink()
                elif item.is_dir():
                    try: item.rmdir()
                    except OSError: pass
            try: visual_dir.rmdir()
            except OSError: pass
    # O único visual misto usa a medida obsoleta somente na regra condicional;
    # remover a regra preserva as projeções PCP do visual.
    for r in mixed:
        p=report/'definition'/'pages'/r['pagina']/'visuals'/r['visual_id']/'visual.json'
        obj=json.loads(p.read_text(encoding='utf-8-sig'))
        obsolete=set(r['medidas_obsoletas_abc_aa'].split(' | '))
        values=obj['visual'].get('objects',{}).get('values',[])
        obj['visual']['objects']['values']=[v for v in values if not any(x in json.dumps(v,ensure_ascii=False) for x in obsolete)]
        p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    for table in dead_tables:
        p=model/'definition'/'tables'/f'{table}.tmdl'
        if p.exists(): p.unlink()
    # AA TICKET CLIENTES consta entre as medidas removidas: limpar snapshot e culture.
    aa='AA TICKET CLIENTES'
    remove_measures(model/'TMDLScripts'/'Script 1.tmdl',{aa})
    remove_culture_entry(model/'definition'/'cultures'/'pt-BR.tmdl',aa)
    print(json.dumps({'backup':str(backup),'medidas_removidas':removed,'tabelas_removidas':len(dead_tables),'visuais_removidos':len(legacy),'referencias_visuais_removidas':len(mixed)},ensure_ascii=False))

if __name__=='__main__':main()
