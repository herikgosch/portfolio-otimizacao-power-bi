from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
SAIDAS = RAIZ / "saidas"


def ler_csv(nome: str) -> list[dict]:
    caminho = SAIDAS / nome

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


def salvar_csv(
    nome: str,
    linhas: list[dict],
) -> Path:
    destino = SAIDAS / nome

    if not linhas:
        return destino

    with destino.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=linhas[0].keys(),
            delimiter=";",
        )
        writer.writeheader()
        writer.writerows(linhas)

    return destino


def main() -> None:
    auditoria = ler_csv(
        "auditoria_mestre_medidas.csv"
    )

    resultado = []

    for linha in auditoria:
        medida = linha["medida"]
        comparacao = linha["status_comparacao"]

        forte_abc = (
            linha["candidata_forte_bi_abc"] == "SIM"
        )

        forte_fat = (
            linha["candidata_forte_bi_fat"] == "SIM"
        )

        existe_abc = (
            linha["existe_bi_abc"] == "SIM"
        )

        existe_fat = (
            linha["existe_bi_fat"] == "SIM"
        )

        if forte_abc and forte_fat:
            if comparacao == "IGUAL":
                nivel = "N1_REMOVER_AMBOS_DAX_IGUAL"
            elif (
                comparacao
                == "DAX_IGUAL_METADADOS_DIFERENTES"
            ):
                nivel = (
                    "N1_REMOVER_AMBOS_"
                    "METADADOS_DIFERENTES"
                )
            elif comparacao == "DAX_DIFERENTE":
                nivel = (
                    "N2_REMOVER_AMBOS_"
                    "DAX_DIFERENTE"
                )
            else:
                nivel = "N2_REMOVER_AMBOS_REVISAR"

        elif forte_abc and not forte_fat:
            if not existe_fat:
                nivel = (
                    "N4_EXCLUSIVA_ABC_"
                    "CANDIDATA_REMOCAO"
                )
            else:
                nivel = (
                    "N3_REMOVER_SOMENTE_ABC"
                )

        elif forte_fat and not forte_abc:
            if not existe_abc:
                nivel = (
                    "N4_EXCLUSIVA_FAT_"
                    "CANDIDATA_REMOCAO"
                )
            else:
                nivel = (
                    "N3_REMOVER_SOMENTE_FAT"
                )

        else:
            nivel = "MANTER_OU_REVISAR"

        resultado.append(
            {
                "medida": medida,
                "nivel_limpeza": nivel,
                "status_comparacao": comparacao,
                "existe_bi_abc": linha[
                    "existe_bi_abc"
                ],
                "existe_bi_fat": linha[
                    "existe_bi_fat"
                ],
                "usada_relatorio_bi_abc": linha[
                    "usada_relatorio_bi_abc"
                ],
                "usada_relatorio_bi_fat": linha[
                    "usada_relatorio_bi_fat"
                ],
                "dependentes_bi_abc": linha[
                    "dependentes_bi_abc"
                ],
                "dependentes_bi_fat": linha[
                    "dependentes_bi_fat"
                ],
                "candidata_forte_bi_abc": linha[
                    "candidata_forte_bi_abc"
                ],
                "candidata_forte_bi_fat": linha[
                    "candidata_forte_bi_fat"
                ],
            }
        )

    resultado.sort(
        key=lambda x: (
            x["nivel_limpeza"],
            x["medida"].casefold(),
        )
    )

    destino = salvar_csv(
        "plano_limpeza_medidas.csv",
        resultado,
    )

    contagem = Counter(
        linha["nivel_limpeza"]
        for linha in resultado
    )

    print("=" * 70)
    print("PLANO DE LIMPEZA DE MEDIDAS")
    print("=" * 70)
    print()

    ordem = [
        "N1_REMOVER_AMBOS_DAX_IGUAL",
        "N1_REMOVER_AMBOS_METADADOS_DIFERENTES",
        "N2_REMOVER_AMBOS_DAX_DIFERENTE",
        "N2_REMOVER_AMBOS_REVISAR",
        "N3_REMOVER_SOMENTE_ABC",
        "N3_REMOVER_SOMENTE_FAT",
        "N4_EXCLUSIVA_ABC_CANDIDATA_REMOCAO",
        "N4_EXCLUSIVA_FAT_CANDIDATA_REMOCAO",
        "MANTER_OU_REVISAR",
    ]

    for status in ordem:
        print(
            f"{status:<48}"
            f"{contagem.get(status, 0):>6}"
        )

    print()
    print(f"Arquivo: {destino}")


if __name__ == "__main__":
    main()