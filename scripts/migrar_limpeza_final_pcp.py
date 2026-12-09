"""Migração conservadora de limpeza histórica PCP; diagnóstico por padrão."""
from pathlib import Path
from collections import defaultdict, Counter
import argparse
import csv
import datetime
import hashlib
import json
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'saidas/migracao_final_pcp'
REF = ROOT/'bi_pcp/ajuste realizados'
DST = ROOT/'bi_pcp/ajustar'

def read(p): return p.read_text(encoding='utf-8-sig')
def clean(s): return s.strip().strip("'").replace("''", "'")
def digest(b): return hashlib.sha256(b).hexdigest()
def snapshot(base): return {p.relative_to(base).as_posix():digest(p.read_bytes()) for p in base.rglob('*') if p.is_file()}
def dump(p, obj): p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def csvout(name, rows, fields):
    with (OUT/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,delimiter=';');w.writeheader();w.writerows(rows)

def objects(s, kind='measure'):
    # Um objeto termina no próximo irmão de mesma indentação, NÃO no próximo
    # measure: mantém colunas, partições e annotations após a última medida.
    pat=re.compile(r'^(?P<indent>\t+)'+kind+r"\s+('(?:''|[^'])*'|[^=\r\n]+?)\s*(?:=|(?=\r?$))",re.M)
    result={}
    for m in pat.finditer(s):
        indent=m['indent']
        nxt=re.search(r'^'+re.escape(indent)+r'\S',s[m.end():],re.M)
        end=m.end()+nxt.start() if nxt else len(s)
        block=s[m.start():end]
        expr=block.split('=',1)[1] if '=' in block.split('\n',1)[0] else ''
        prop=re.search(r'^'+re.escape(indent)+r'\t\S',expr,re.M)
        if prop:expr=expr[:prop.start()]
        result[clean(m[2])]={'start':m.start(),'end':end,'block':block,'dax':expr.strip().strip('`').strip()}
    return result

def norm(s):
    # Preserva literais; ignora apenas indentação e comentários fora de strings.
    ts=re.findall(r'"(?:""|[^"])*"|\[(?:\]\]|[^\]])*\]|\x27(?:\x27\x27|[^\x27])*\x27|/\*.*?\*/|//[^\n]*|--[^\n]*|\w+|[^\s]',s,re.S)
    return tuple(t if t.startswith('"') else t.casefold() for t in ts if not t.startswith(('//','--','/*')))

def inventory(base):
    model=next(base.glob('*.SemanticModel'));report=next(base.glob('*.Report'))
    tables={};measures={};columns={}
    for p in (model/'definition/tables').glob('*.tmdl'):
        s=read(p); t=clean(re.search(r'^table (.+)$',s,re.M)[1])
        tables[t]={'path':p,'text':s};columns[t]=objects(s,'column')
        for n,o in objects(s).items():measures[(t,n)]={**o,'path':p}
    visuals={}
    for p in report.glob('definition/pages/*/visuals/*/visual.json'):
        visuals[(p.parents[2].name,p.parent.name)]={'path':p,'obj':json.loads(read(p))}
    return dict(base=base,model=model,report=report,tables=tables,measures=measures,columns=columns,visuals=visuals)

def refs(x, path='$'):
    if isinstance(x,dict):
        for typ in ('Measure','Column'):
            if isinstance(x.get(typ),dict):
                r=x[typ];yield typ,r.get('Expression',{}).get('SourceRef',{}).get('Entity'),r.get('Property'),path
        for k,v in x.items():yield from refs(v,path+'.'+k)
    elif isinstance(x,list):
        for i,v in enumerate(x):yield from refs(v,path+f'[{i}]')

def history(ref):
    evidence=defaultdict(list);versions=defaultdict(list);removed_tables=set();visual_ids=set();manifest_refs=[]
    for d in sorted((ROOT/'backups/bi_pcp').iterdir()):
        if d.name.startswith('final_'):continue
        for p in d.rglob('*.tmdl'):
            if p.parent.name != 'tables':continue
            for n,o in objects(read(p)).items():
                key=(p.stem,n);versions[key].append((str(p.relative_to(ROOT)),o['dax']))
        for p in d.glob('manifesto_limpeza_estrutural_pcp.json'):
            o=json.loads(read(p));removed_tables.update(o['tabelas_removidas']);visual_ids.update(o['visuais_removidos']);manifest_refs.extend(o['referencias_visuais_removidas'])
            for n in o['medidas_removidas']:
                # Última Compra é a única hospedada fora de Medidas nesse lote.
                evidence[('d_Clientes' if n=='Última Compra' else 'Medidas',n)].append(str(p.relative_to(ROOT)))
    # Os snapshots encadeados mostram o conjunto efetivamente presente durante
    # a limpeza, agora ausente na referência. Não usa CSV de candidatas como aprovação.
    for key, vs in versions.items():
        if key not in ref['measures']:
            evidence[key] += [p for p,_ in vs]
    # Corroboração dos lotes/auditorias, sem promover candidatas não comprovadas.
    for p in (ROOT/'saidas').glob('*bi_pcp.csv'):
        with p.open(encoding='utf-8-sig',newline='') as f:
            for row in csv.DictReader(f,delimiter=';'):
                key=(row.get('tabela','Medidas'),row.get('medida',''))
                if key in evidence:evidence[key].append(str(p.relative_to(ROOT))+': '+row.get('lote',row.get('classificacao_nova',row.get('classificacao','auditoria'))))
    return evidence,versions,removed_tables,visual_ids,manifest_refs

def diagnose():
    OUT.mkdir(parents=True,exist_ok=True)
    r=inventory(REF);d=inventory(DST);ev,versions,dt,vi,mr=history(r)
    rows=[];groups=defaultdict(list)
    for key,o in sorted(d['measures'].items()):
        if key in r['measures']:status='IGUAIS_REFERENCIA' if norm(o['dax'])==norm(r['measures'][key]['dax']) else 'DIFERENTES_REFERENCIA'
        elif key in ev:
            known=versions.get(key,[])
            status='REMOVIDAS_NO_TESTE_APLICAR_LIMPEZA' if any(norm(o['dax'])==norm(code) for _,code in known) else 'CONFLITO_REVISAR'
        else:status='EXTRAS_NOVAS_PRESERVAR'
        groups[status].append(key)
        rows.append(dict(tabela=key[0],medida=key[1],classificacao=status,dax_destino=o['dax'],dax_referencia=r['measures'].get(key,{}).get('dax',''),evidencias=' | '.join(ev.get(key,[]))))
    csvout('diagnostico_medidas.csv',rows,['tabela','medida','classificacao','dax_destino','dax_referencia','evidencias'])
    a=snapshot(REF);b=snapshot(DST)
    files=[dict(arquivo=p,estado='SO_REFERENCIA' if p not in b else 'SO_DESTINO' if p not in a else 'IGUAL' if a[p]==b[p] else 'DIFERENTE',sha_referencia=a.get(p,''),sha_destino=b.get(p,'')) for p in sorted(a.keys()|b.keys())]
    csvout('comparacao_integral_arquivos.csv',files,['arquivo','estado','sha_referencia','sha_destino'])
    removable=set(groups['REMOVIDAS_NO_TESTE_APLICAR_LIMPEZA'])
    conflicts=[dict(objeto=f'{t}[{n}]',motivo='Nome histórico, mas DAX diferente de todos os snapshots conhecidos: preservar.') for t,n in groups['CONFLITO_REVISAR']]
    for t in ['d_Clientes','d_Cidades']:
        if t not in d['tables']:
            uses=[other for other,v in d['tables'].items() if re.search(r'(?<![\w])'+re.escape(t)+r'(?![\w])',v['text'])]
            conflicts.append(dict(objeto=t,motivo='Ausente no destino; ainda referenciada por: '+', '.join(uses)+'. Não restaurar automaticamente como parte de exclusões.'))
    if 'd_Cidades' in r['columns'] and 'FATURAMENTO' in r['columns']['d_Cidades']:
        formula=r['columns']['d_Cidades']['FATURAMENTO']['dax']
        if '[FATLIQUIDO]' in formula and ('Medidas','FATLIQUIDO') not in r['measures']:
            conflicts.append(dict(objeto='Referência: d_Cidades[FATURAMENTO]',motivo='Coluna usa [FATLIQUIDO], já ausente na referência. Cópia integral de d_Cidades reintroduziria referência quebrada; requer decisão funcional.'))
    # Dependências transitivas de todas as medidas preservadas protegem candidatos.
    byname={n:(t,n) for t,n in d['measures']}
    deps={k:{byname[n] for n in re.findall(r'\[([^\]]+)\]',o['dax']) if n in byname} for k,o in d['measures'].items()}
    while True:
        protected={dep for k,ds in deps.items() if k not in removable for dep in ds if dep in removable}
        if not protected:break
        for key in protected:
            removable.remove(key);conflicts.append(dict(objeto=f'{key[0]}[{key[1]}]',motivo='Consumida por medida preservada; remoção bloqueada.'))
    # Colunas calculadas/tabelas também podem consumir medidas.
    for t,cs in d['columns'].items():
        for c,o in cs.items():
            for n in re.findall(r'\[([^\]]+)\]',o['dax']):
                key=byname.get(n)
                if key in removable:
                    removable.remove(key);conflicts.append(dict(objeto=f'{key[0]}[{key[1]}]',motivo=f'Consumida pela coluna {t}[{c}].'))
    tables_remove=[]
    for t in sorted(dt & d['tables'].keys()):
        uses=[]
        for other,entry in d['tables'].items():
            if other==t:continue
            # Inclui consultas M: tabelas auxiliares são dependências de refresh.
            if re.search(r'(?<![\w])'+re.escape(t)+r'(?![\w])',entry['text']):uses.append(other)
        for key,v in d['visuals'].items():
            if any(entity==t for _,entity,_,_ in refs(v['obj'])):uses.append('/'.join(key))
        if uses:conflicts.append(dict(objeto=t,motivo='Tabela histórica ainda consumida (DAX/M/Report): '+', '.join(uses)))
        elif t in r['tables']:conflicts.append(dict(objeto=t,motivo='Tabela presente na referência atual; preservar.'))
        else:tables_remove.append(t)
    visual_remove=[];visual_adjust=[]
    # Visuais históricos que ganharam campos preservados são conflitos, nunca removidos inteiros.
    historical_project=inventory(ROOT/'backups/bi_pcp/20261005_092818/bi_pcp')
    for key,v in d['visuals'].items():
        rr=list(refs(v['obj']));dead=[x for x in rr if (x[1],x[2]) in removable]
        if key[1] in vi:
            alive=[x for x in rr if x[0]=='Measure' and (x[1],x[2]) not in removable]
            old=historical_project['visuals'].get(key)
            oldrefs={(a,b,c) for a,b,c,_ in refs(old['obj'])} if old else set()
            newrefs={(a,b,c) for a,b,c,_ in rr}-oldrefs
            if alive or newrefs:conflicts.append(dict(objeto='/'.join(key),motivo='Visual legado com campos preservados/novos: '+str(alive or newrefs)))
            elif dead:visual_remove.append(key)
        if dead and key not in visual_remove:visual_adjust.append(key)
    # Campos de relatório em visuais NOVOS são consumidores novos: proteger medidas.
    for key,v in d['visuals'].items():
        if key not in r['visuals'] and key[1] not in vi:
            for typ,t,n,path in refs(v['obj']):
                if (t,n) in removable:
                    removable.remove((t,n));conflicts.append(dict(objeto=f'{t}[{n}]',motivo=f'Consumidor em visual novo {key}: {path}.'))
    rels=lambda inv:{m[1]:m[0] for m in re.finditer(r'^relationship ([^\r\n]+).*?(?=^relationship |\Z)',read(inv['model']/'definition/relationships.tmdl'),re.M|re.S)}
    rr,dr=rels(r),rels(d)
    summary=dict(referencia=str(REF),destino=str(DST),
      antes=dict(referencia=dict(medidas=len(r['measures']),tabelas=len(r['tables']),visuais=len(r['visuals'])),destino=dict(medidas=len(d['measures']),tabelas=len(d['tables']),visuais=len(d['visuals']))),
      grupos={k:[f'{t}[{n}]' for t,n in groups[k]] for k in ['IGUAIS_REFERENCIA','DIFERENTES_REFERENCIA','EXTRAS_NOVAS_PRESERVAR','REMOVIDAS_NO_TESTE_APLICAR_LIMPEZA','CONFLITO_REVISAR']},
      somente_referencia=[f'{t}[{n}]' for t,n in sorted(r['measures'].keys()-d['measures'].keys())],
      tabelas_comuns=sorted(r['tables'].keys()&d['tables'].keys()),tabelas_so_destino=sorted(d['tables'].keys()-r['tables'].keys()),tabelas_so_referencia=sorted(r['tables'].keys()-d['tables'].keys()),
      visuais_diferentes=['/'.join(k) for k in sorted(r['visuals'].keys()&d['visuals'].keys()) if r['visuals'][k]['obj']!=d['visuals'][k]['obj']],
      visuais_so_destino=['/'.join(k) for k in sorted(d['visuals'].keys()-r['visuals'].keys())],
      relacionamentos=dict(so_referencia=sorted(rr.keys()-dr.keys()),so_destino=sorted(dr.keys()-rr.keys()),diferentes=sorted(k for k in rr.keys()&dr.keys() if rr[k]!=dr[k])),
      remover_medidas=[list(k) for k in sorted(removable)],remover_tabelas=tables_remove,remover_visuais=visual_remove,ajustar_visuais=visual_adjust,conflitos=conflicts)
    dump(OUT/'diagnostico_pre_alteracao.json',summary)
    history_rows=[dict(acao='REMOVER_MEDIDA',objeto=f'{t}[{n}]',evidencia=' | '.join(e)) for (t,n),e in sorted(ev.items())]
    history_rows += [dict(acao='REMOVER_TABELA',objeto=t,evidencia='manifesto_limpeza_estrutural_pcp.json') for t in sorted(dt)]
    history_rows += [dict(acao='REMOVER_VISUAL',objeto=v,evidencia='manifesto_limpeza_estrutural_pcp.json') for v in sorted(vi)]
    history_rows += [dict(acao='REMOVER_REFERENCIA_REPORT',objeto=f'{v}: {n}',evidencia='manifesto_limpeza_estrutural_pcp.json') for v,n in mr]
    for action in ['REMOVER_CULTURE','LIMPAR_TMDLSCRIPT','LIMPAR_DAXQUERY']:
        history_rows += [dict(acao=action,objeto=f'{t}[{n}]',evidencia='Derivada: somente referências do objeto cuja remoção é aplicada; arquivos novos preservados.') for t,n in sorted(ev)]
    csvout('conjunto_historico_consolidado.csv',history_rows,['acao','objeto','evidencia'])
    print(json.dumps({**summary,'grupos':{k:len(v) for k,v in groups.items()},'remover_medidas':len(removable)},ensure_ascii=False,indent=2))
    return r,d,summary

def remove_spans(s, spans):
    for a,b in sorted(spans,reverse=True):s=s[:a]+s[b:]
    return s

def prune_linguistic(s, dead):
    removed=[]
    # Scripts podem ter snapshot completo de culture; edita o JSON embutido.
    pat=re.compile(r'linguisticMetadata\s*=\s*')
    for m in reversed(list(pat.finditer(s))):
        try:data,end=json.JSONDecoder().raw_decode(s[m.end():])
        except json.JSONDecodeError:continue
        aliases=set()
        entities=data.get('Entities',{})
        for k,v in list(entities.items()):
            binding=v.get('Definition',{}).get('Binding',{}) if isinstance(v,dict) else {}
            if (str(binding.get('ConceptualEntity','')).casefold(),str(binding.get('ConceptualProperty','')).casefold()) in dead:
                aliases.add(k);del entities[k];removed.append(k)
        for k,v in list(data.get('Relationships',{}).items()):
            encoded=json.dumps(v,ensure_ascii=False)
            if any(json.dumps(a,ensure_ascii=False) in encoded for a in aliases):del data['Relationships'][k]
        if aliases:s=s[:m.end()]+json.dumps(data,ensure_ascii=False,separators=(',',':'))+s[m.end()+end:]
    return s,removed

def report_cleanup(obj, dead, log, location):
    DROP=object()
    qualified={f'{t}.{n}'.casefold() for t,n in dead}
    def prune(x,path='$'):
        if isinstance(x,str):return DROP if x.casefold() in qualified else x
        if isinstance(x,list):
            out=[]
            for i,item in enumerate(x):
                result=prune(item,path+f'[{i}]')
                if result is DROP:log.append(dict(arquivo=location,propriedade=path+f'[{i}]',tipo='ITEM_OBSOLETO'))
                else:out.append(result)
            return out
        if isinstance(x,dict):
            for typ in ('Measure','Column'):
                if isinstance(x.get(typ),dict):
                    rr=x[typ];t=rr.get('Expression',{}).get('SourceRef',{}).get('Entity','');n=rr.get('Property','')
                    if (t.casefold(),n.casefold()) in dead:return DROP
            # Selector identifies formatting belonging solely to a removed field.
            selector=x.get('selector',{})
            if isinstance(selector,dict) and str(selector.get('metadata','')).casefold() in qualified:return DROP
            out={}
            for k,v in x.items():
                val=prune(v,path+'.'+k)
                if val is DROP:
                    if path.endswith('.properties'):
                        log.append(dict(arquivo=location,propriedade=path+'.'+k,tipo='PROPRIEDADE_OBSOLETA'));continue
                    return DROP
                out[k]=val
            return out
        return x
    result=prune(obj)
    assert result is not DROP, 'Limpeza escalou ao documento inteiro: '+location
    return result

def stage(r,d,plan,restore=False):
    changes={};actions=[];report_log=[]
    dead={tuple(k) for k in plan['remover_medidas']}
    evidence,*_=history(r)
    # Também podem existir referências históricas a objetos já ausentes no destino.
    cleanup_keys=dead | (set(evidence)-set(d['measures']))
    dead_ci={(t.casefold(),n.casefold()) for t,n in cleanup_keys}
    deadnames={n.casefold() for _,n in cleanup_keys}
    def change(p,s):
        original=p.read_bytes() if p.exists() else None
        payload=s.encode('utf-8')
        if original!=payload:changes[p]=payload
    for t,entry in d['tables'].items():
        selected=[o for (ta,n),o in d['measures'].items() if ta==t and (ta,n) in dead]
        if selected:
            s=remove_spans(entry['text'],[(o['start'],o['end']) for o in selected]);change(entry['path'],s)
            actions += [dict(acao='REMOVER_MEDIDA',objeto=f'{t}[{n}]') for ta,n in sorted(dead) if ta==t]
    for t in plan['remover_tabelas']:
        # Confirma identidade integral contra snapshot anterior à limpeza.
        zp=ROOT/'backups/bi_pcp/20261005_092853/bi_pcp_completo.zip'
        with zipfile.ZipFile(zp) as z:
            names=[n for n in z.namelist() if n.endswith('/definition/tables/'+t+'.tmdl')]
            assert len(names)==1 and norm(z.read(names[0]).decode('utf-8-sig'))==norm(d['tables'][t]['text']), 'Tabela histórica alterada: '+t
        changes[d['tables'][t]['path']]=None;actions.append(dict(acao='REMOVER_TABELA',objeto=t))
    modelpath=d['model']/'definition/model.tmdl';s=read(modelpath)
    for t in plan['remover_tabelas']:
        s=re.sub(r"^ref table (?:'"+re.escape(t)+r"'|"+re.escape(t)+r')\s*\n','',s,flags=re.M)
        s=s.replace(json.dumps(t,ensure_ascii=False)+',','').replace(','+json.dumps(t,ensure_ascii=False),'')
    if restore:
        for t in ['d_Clientes','d_Cidades']:
            if t not in d['tables']:
                changes[d['model']/'definition/tables'/f'{t}.tmdl']=r['tables'][t]['path'].read_bytes()
                s=s.replace('ref cultureInfo pt-BR',f'ref table {t}\n\nref cultureInfo pt-BR')
                actions.append(dict(acao='RESTAURAR_TABELA_AUSENTE',objeto=t))
        rp=d['model']/'definition/relationships.tmdl';rs=read(rp);reference=read(r['model']/'definition/relationships.tmdl')
        for match in re.finditer(r'^relationship ([^\r\n]+).*?(?=^relationship |\Z)',reference,re.M|re.S):
            if match[1] in plan['relacionamentos']['so_referencia']:
                rs+='\n'+match[0];actions.append(dict(acao='RESTAURAR_RELACIONAMENTO',objeto=match[1]))
        change(rp,rs)
    if s!=read(modelpath):change(modelpath,s)
    visual_remove={tuple(k) for k in plan['remover_visuais']}
    for key in visual_remove:
        folder=d['visuals'][key]['path'].parent
        for p in folder.rglob('*'):
            if p.is_file():changes[p]=None
        actions.append(dict(acao='REMOVER_VISUAL',objeto='/'.join(key)))
    # Todos os JSONs, inclusive bookmarks e filtros, são inspecionados. O pruning
    # acontece no campo/propriedade ou item específico, nunca em listas externas.
    for p in d['report'].rglob('*.json'):
        if p in changes and changes[p] is None:continue
        obj=json.loads(read(p));new=report_cleanup(obj,dead_ci,report_log,str(p.relative_to(DST)))
        if obj!=new:change(p,json.dumps(new,ensure_ascii=False,indent=2)+'\n')
    for p in (d['model']/'definition/cultures').glob('*.tmdl'):
        s,removed=prune_linguistic(read(p),dead_ci)
        if removed:
            change(p,s);actions += [dict(acao='REMOVER_CULTURE',objeto=k,arquivo=str(p.relative_to(DST))) for k in removed]
    for p in (d['model']/'TMDLScripts').glob('*.tmdl'):
        original=read(p);s=original;obs=objects(s)
        doomed={n for n in obs if n.casefold() in deadnames}
        # Remove snapshots de definições (sem alterar medidas ativas) que ainda
        # referenciam os objetos removidos; fecha dependências locais do snapshot.
        while True:
            more={n for n,o in obs.items() if n not in doomed and n.casefold() not in {key[1].casefold() for key in d['measures'] if key not in dead}
                  and any(x.casefold() in deadnames|{x.casefold() for x in doomed} for x in re.findall(r'\[([^\]]+)\]',o['dax']))}
            if not more:break
            doomed.update(more)
        s=remove_spans(s,[(obs[n]['start'],obs[n]['end']) for n in doomed])
        obsolete_columns={n:o for n,o in objects(s,'column').items()
                          if any(x.casefold() in deadnames for x in re.findall(r'\[([^\]]+)\]',o['dax']))}
        s=remove_spans(s,[(o['start'],o['end']) for o in obsolete_columns.values()])
        for t in plan['remover_tabelas']:
            blocks=objects(s,'table')
            if t in blocks:s=remove_spans(s,[(blocks[t]['start'],blocks[t]['end'])])
        s,aliases=prune_linguistic(s,dead_ci)
        # Uma seção ref vazia não constitui comando de alteração executável.
        if not objects(s) and not objects(s,'table'):
            s='// Definições históricas removidas pela limpeza PCP validada.\n'
        if s!=original:
            change(p,s);actions.append(dict(acao='LIMPAR_TMDLSCRIPT',objeto=p.name,definicoes_removidas=sorted(doomed),colunas_snapshot_removidas=sorted(obsolete_columns),culture_removida=aliases))
    for p in (d['model']/'DAXQueries').glob('*.dax'):
        original=read(p);s=original
        marker=re.search(r'^\tVAR __ValueFilterDM0\s*=.*?(?=^\tVAR |^EVALUATE)',s,re.M|re.S)
        removed_filter=False
        if marker and any(n.casefold() in deadnames for n in re.findall(r'\[([^\]]+)\]',marker[0])):
            s=s[:marker.start()]+s[marker.end():]
            s=re.sub(r'^\s*__ValueFilterDM0,\s*\n','',s,flags=re.M)
            removed_filter=True
        # Query conhecida usa pares nome/expressão em linhas individuais.
        # Exclui apenas pares que dependem das medidas efetivamente removidas.
        lines=[];removed_pairs=[]
        for line in s.splitlines(keepends=True):
            if re.match(r'^\s*"',line) and any(n.casefold() in deadnames for n in re.findall(r'\[([^\]]+)\]',line)):
                removed_pairs.append(line.strip());continue
            lines.append(line)
        s=''.join(lines)
        # Filtro de relevância depende exclusivamente da antiga família removida.
        s=re.sub(r',\s*(\))',r'\n\1',s)
        if s!=original:change(p,s);actions.append(dict(acao='LIMPAR_DAXQUERY',objeto=p.name,pares_removidos=removed_pairs,filtro_legado_removido=removed_filter))
    actions += [dict(acao='REMOVER_REFERENCIA_REPORT',**entry) for entry in report_log]
    preview=OUT/'previa_alteracoes.json'
    dump(preview,dict(acoes=actions,arquivos=[dict(arquivo=str(p.relative_to(DST)),acao='EXCLUIR' if payload is None else 'EDITAR' if p.exists() else 'CRIAR',sha_antes=digest(p.read_bytes()) if p.exists() else None,sha_depois=digest(payload) if payload is not None else None) for p,payload in changes.items()]))
    return changes,actions

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    ap=argparse.ArgumentParser();ap.add_argument('--stage',action='store_true');ap.add_argument('--restore-missing',action='store_true');args=ap.parse_args()
    r,d,plan=diagnose()
    if args.stage:
        changes,actions=stage(r,d,plan,args.restore_missing)
        print('PRÉVIA:',len(changes),'arquivos;',dict(Counter(a['acao'] for a in actions)))
