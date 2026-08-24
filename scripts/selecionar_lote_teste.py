from __future__ import annotations

import csv
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
SAIDAS = RAIZ / "saidas"

ARQUIVO_ORIGEM = SAIDAS / "plano_limpeza_medidas.csv"
ARQUIVO_SAIDA = SAIDAS / "primeiro_lote_teste.csv"

QUANTIDADE = 10


with ARQUIVO_ORIGEM.open(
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


candidatas = [
    linha
    for linha in linhas
    if linha["nivel_limpeza"]
    == "N1_REMOVER_AMBOS_DAX_IGUAL"
]

candidatas.sort(
    key=lambda x: x["medida"].casefold()
)

lote = candidatas[:QUANTIDADE]


with ARQUIVO_SAIDA.open(
    "w",
    newline="",
    encoding="utf-8-sig",
) as f:
    writer = csv.DictWriter(
        f,
        fieldnames=lote[0].keys(),
        delimiter=";",
    )

    writer.writeheader()
    writer.writerows(lote)


print("=" * 70)
print("PRIMEIRO LOTE DE TESTE")
print("=" * 70)
print()

for numero, linha in enumerate(
    lote,
    start=1,
):
    print(
        f"{numero:>2}. {linha['medida']}"
    )

print()
print(
    f"Candidatas N1 disponíveis: "
    f"{len(candidatas)}"
)
print(
    f"Selecionadas para teste: "
    f"{len(lote)}"
)
print()
print(f"Arquivo: {ARQUIVO_SAIDA}")