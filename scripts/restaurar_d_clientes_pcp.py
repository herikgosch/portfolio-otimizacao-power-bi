"""Restaura somente a estrutura de d_Clientes, preservando medidas removidas."""
from __future__ import annotations

import datetime, json, re, shutil, zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BI=ROOT/'bi_pcp'
ZIP=ROOT/'backups'/'bi_pcp'/'20261005_092853'/'bi_pcp_completo.zip'
MANIFEST=ROOT/'backups'/'bi_pcp'/'20261005_092853'/'manifesto_limpeza_estrutural_pcp.json'
MEASURE=re.compile(r"(?ms)^\s*measure\s+('(?:''|[^'])*'|[^=\r\n]+)\s*=.*?(?=^\s*(?:measure|column|hierarchy|partition)\s|\Z)")

def name(raw: str) -> str:
    raw=raw.strip()
    return raw[1:-1].replace("''", "'") if raw.startswith("'") else raw

def main():
    model=next(p for p in BI.iterdir() if p.name.endswith('.SemanticModel'))
    target=model/'definition'/'tables'/'d_Clientes.tmdl'
    removed=set(json.loads(MANIFEST.read_text(encoding='utf-8'))['medidas_removidas'])
    with zipfile.ZipFile(ZIP) as z:
        member=next(n for n in z.namelist() if n.endswith('/definition/tables/d_Clientes.tmdl'))
        original=z.read(member).decode('utf-8-sig')
    restored=MEASURE.sub(lambda m: '' if name(m.group(1)) in removed else m.group(0),original)
    if 'measure \'Última Compra\'' in restored or '\n\tcolumn CODCLI' not in restored or '\n\tpartition ' not in restored:
        raise RuntimeError('Reconstrução de d_Clientes não passou nas pré-condições.')
    stamp=datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup=ROOT/'backups'/'bi_pcp'/stamp
    backup.mkdir(parents=True)
    shutil.copy2(target,backup/'d_Clientes.tmdl.antes_restauracao')
    (backup/'manifesto_restauracao_d_clientes.json').write_text(json.dumps({
        'fonte':str(ZIP),'arquivo_restaurado':str(target),
        'medidas_preservadas_como_removidas':sorted(removed & {'Última Compra'}),
        'colunas_restauradas':len(re.findall(r'^\s*column\s+',restored,re.M)),
    },ensure_ascii=False,indent=2),encoding='utf-8')
    target.write_text(restored,encoding='utf-8',newline='')
    print(json.dumps({'backup':str(backup),'colunas_restauradas':len(re.findall(r'^\s*column\s+',restored,re.M))},ensure_ascii=False))

if __name__=='__main__': main()
