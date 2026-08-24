from __future__ import annotations

import csv
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
SAIDAS = RAIZ / "saidas"

ORIGEM = SAIDAS / "plano_limpeza_medidas.csv"
DESTINO = SAIDAS / "lote_n1_completo.csv"


with ORIGEM.open(
    "r",
    newline="",
    encoding="utf-8-sig",
) as f:
    linhas = list(
        csv.DictReader(
            f,
            delimiter=";",
        )
    )


NIVEIS_N1 = {
    "N1_REMOVER_AMBOS_DAX_IGUAL",
    "N1_REMOVER_AMBOS_METADADOS_DIFERENTES",
}


lote = [
    linha
    for linha in linhas
    if linha["nivel_limpeza"] in NIVEIS_N1
]

lote.sort(
    key=lambda x: x["medida"].casefold()
)


# Se ainda existem medidas N1, preserva todas
# as colunas existentes no plano de limpeza.
if lote:
    fieldnames = list(
        lote[0].keys()
    )

# Se N1 chegou a zero, precisamos mesmo assim
# gerar um CSV válido apenas com o cabeçalho.
else:
    fieldnames = [
        "medida",
        "nivel_limpeza",
    ]


with DESTINO.open(
    "w",
    newline="",
    encoding="utf-8-sig",
) as f:
    writer = csv.DictWriter(
        f,
        fieldnames=fieldnames,
        delimiter=";",
    )

    writer.writeheader()

    if lote:
        writer.writerows(
            lote
        )


print("=" * 70)
print("LOTE N1 COMPLETO")
print("=" * 70)
print()
print(
    f"Medidas selecionadas: {len(lote)}"
)

if not lote:
    print(
        "N1 esgotado: nenhuma medida "
        "segura da categoria N1 para remover."
    )

print(
    f"Arquivo: {DESTINO}"
)