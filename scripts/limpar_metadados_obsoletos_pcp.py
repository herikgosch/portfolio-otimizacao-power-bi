"""Remove metadados de medidas já excluídas (culture e formatações de visual)."""
from __future__ import annotations
import json, re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
MANIFEST=ROOT/'backups'/'bi_pcp'/'20261005_092853'/'manifesto_limpeza_estrutural_pcp.json'

def main():
    dead=set(json.loads(MANIFEST.read_text(encoding='utf-8'))['medidas_removidas'])
    model=next(p for p in (ROOT/'bi_pcp').iterdir() if p.name.endswith('.SemanticModel'))
    def clean_linguistic(path, names):
        text=path.read_text(encoding='utf-8-sig'); marker='linguisticMetadata'
        at=text.index(marker); eq=text.index('=',at)+1
        data,end=json.JSONDecoder().raw_decode(text[eq:].lstrip())
        leading=len(text[eq:])-len(text[eq:].lstrip()); entities=data.get('Entities',{})
        removed=[k for k,v in entities.items() if isinstance(v,dict) and v.get('Definition',{}).get('Binding',{}).get('ConceptualProperty') in names]
        for k in removed: del entities[k]
        encoded=json.dumps(data,ensure_ascii=False,separators=(',',':'))
        path.write_text(text[:eq]+text[eq:eq+leading]+encoded+text[eq+leading+end:],encoding='utf-8')
        return removed
    removed_culture=clean_linguistic(model/'definition'/'cultures'/'pt-BR.tmdl',dead)
    # Script 1 é o snapshot explicitamente citado para AA TICKET CLIENTES.
    clean_linguistic(model/'TMDLScripts'/'Script 1.tmdl',{'AA TICKET CLIENTES'})
    # Referências obsoletas em lista de propriedades (columnFormatting etc.) são
    # descartadas; projeções e os visuais legados já foram removidos previamente.
    report=next(p for p in (ROOT/'bi_pcp').iterdir() if p.name.endswith('.Report'))
    changed=0
    needles=tuple('Medidas.'+m for m in dead)
    def prune(x):
        nonlocal changed
        if isinstance(x,list):
            result=[]
            for item in x:
                if isinstance(item,dict) and any(n in json.dumps(item,ensure_ascii=False) for n in needles):
                    changed+=1; continue
                result.append(prune(item))
            return result
        if isinstance(x,dict): return {k:prune(v) for k,v in x.items()}
        return x
    for p in report.rglob('*.json'):
        try: obj=json.loads(p.read_text(encoding='utf-8-sig'))
        except (json.JSONDecodeError,UnicodeDecodeError): continue
        before=json.dumps(obj,ensure_ascii=False)
        obj=prune(obj)
        if json.dumps(obj,ensure_ascii=False)!=before:
            p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print({'culture_entries_removed':len(removed_culture),'report_list_entries_removed':changed})
if __name__=='__main__':main()
