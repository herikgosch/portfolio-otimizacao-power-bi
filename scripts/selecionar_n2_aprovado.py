from __future__ import annotations

import csv
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]

SAIDAS = RAIZ / "saidas"

PLANO = SAIDAS / "plano_limpeza_medidas.csv"
DESTINO = SAIDAS / "lote_n2_aprovado.csv"

NIVEL_N2 = "N2_REMOVER_AMBOS_DAX_DIFERENTE"

MEDIDAS_APROVADAS = {
    "1ABC RANK 12M Cat_Prod",
    "1ABC RANK 3M Cat_Prod",
    "1ABC RANK 6M Cat_Prod",
    "1ABC RANK 6M Cat_Prod_Fam",
}


def carregar_csv(
    caminho: Path,
) -> list[dict[str, str]]:
    if not caminho.exists():
        raise FileNotFoundError(
            f"Arquivo não encontrado:\n{caminho}"
        )

    with caminho.open(
        "r",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        return list(
            csv.DictReader(
                f,
                delimiter=";",
            )
        )


def main() -> None:
    plano = carregar_csv(PLANO)

    encontradas = {
        linha["medida"].strip()
        for linha in plano
        if (
            linha.get("nivel_limpeza", "")
            == NIVEL_N2
        )
        and linha.get("medida")
    }

    faltando = (
        MEDIDAS_APROVADAS
        - encontradas
    )

    inesperadas = (
        encontradas
        - MEDIDAS_APROVADAS
    )

    print("=" * 70)
    print("LOTE N2 APROVADO")
    print("=" * 70)

    print()
    print(
        "N2 encontrados na auditoria: "
        f"{len(encontradas)}"
    )

    print(
        "N2 aprovados manualmente: "
        f"{len(MEDIDAS_APROVADAS)}"
    )

    if faltando:
        print()
        print(
            "Medidas aprovadas que não "
            "aparecem mais como N2:"
        )

        for medida in sorted(
            faltando,
            key=str.casefold,
        ):
            print(f"  - {medida}")

    if inesperadas:
        print()
        print(
            "Novas medidas N2 "
            "não aprovadas:"
        )

        for medida in sorted(
            inesperadas,
            key=str.casefold,
        ):
            print(f"  - {medida}")

    if faltando or inesperadas:
        raise RuntimeError(
            "O lote N2 atual não corresponde "
            "exatamente ao lote aprovado.\n"
            "Nenhuma remoção foi realizada."
        )

    lote = [
        {
            "medida": medida,
            "nivel_limpeza": NIVEL_N2,
        }
        for medida in sorted(
            MEDIDAS_APROVADAS,
            key=str.casefold,
        )
    ]

    with DESTINO.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "medida",
                "nivel_limpeza",
            ],
            delimiter=";",
        )

        writer.writeheader()
        writer.writerows(lote)

    quantidade = len(lote)

    print()
    print(
        f"Medidas selecionadas: {quantidade}"
    )

    print("Aplicação prevista:")
    print(f"  bi_abc: {quantidade}")
    print(f"  bi_fat: {quantidade}")

    print()
    print("Medidas:")

    for linha in lote:
        print(
            f"  - {linha['medida']}"
        )

    print()
    print(f"Arquivo:\n{DESTINO}")

    print()
    print("Validação do lote N2: OK")


if __name__ == "__main__":
    main()