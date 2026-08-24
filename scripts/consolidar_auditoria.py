from __future__ import annotations

import csv
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
SAIDAS = RAIZ / "saidas"


def ler_csv(nome: str) -> list[dict]:
    caminho = SAIDAS / nome

    if not caminho.exists():
        raise FileNotFoundError(
            f"Arquivo não encontrado: {caminho}"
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


def indexar(
    linhas: list[dict],
    chave: str = "medida",
) -> dict[str, dict]:
    return {
        linha[chave]: linha
        for linha in linhas
    }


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
    comparacao = ler_csv(
        "comparacao_medidas.csv"
    )

    uso_abc = indexar(
        ler_csv(
            "uso_medidas_relatorio_bi_abc.csv"
        )
    )

    uso_fat = indexar(
        ler_csv(
            "uso_medidas_relatorio_bi_fat.csv"
        )
    )

    fortes_abc = {
        linha["medida"]
        for linha in ler_csv(
            "candidatas_fortes_remocao_bi_abc.csv"
        )
    }

    fortes_fat = {
        linha["medida"]
        for linha in ler_csv(
            "candidatas_fortes_remocao_bi_fat.csv"
        )
    }

    auditoria = []

    for item in comparacao:
        medida = item["medida"]

        existe_abc = medida in uso_abc
        existe_fat = medida in uso_fat

        forte_abc = medida in fortes_abc
        forte_fat = medida in fortes_fat

        usada_abc = (
            uso_abc.get(
                medida,
                {},
            ).get(
                "usada_no_relatorio",
                ""
            )
        )

        usada_fat = (
            uso_fat.get(
                medida,
                {},
            ).get(
                "usada_no_relatorio",
                ""
            )
        )

        dep_abc = (
            uso_abc.get(
                medida,
                {},
            ).get(
                "qtd_dependentes_diretos",
                ""
            )
        )

        dep_fat = (
            uso_fat.get(
                medida,
                {},
            ).get(
                "qtd_dependentes_diretos",
                ""
            )
        )

        status_comparacao = item["status"]

        # ------------------------------------------------------
        # Recomendação preliminar
        # ------------------------------------------------------

        if (
            existe_abc
            and existe_fat
            and forte_abc
            and forte_fat
        ):
            recomendacao = "CANDIDATA_REMOCAO_AMBOS"

        elif forte_abc and not forte_fat:
            recomendacao = "CANDIDATA_REMOCAO_BI_ABC"

        elif forte_fat and not forte_abc:
            recomendacao = "CANDIDATA_REMOCAO_BI_FAT"

        elif status_comparacao == "DAX_DIFERENTE":
            recomendacao = "REVISAR_DAX_DIFERENTE"

        else:
            recomendacao = "MANTER_OU_REVISAR"

        auditoria.append(
            {
                "medida": medida,
                "status_comparacao": status_comparacao,

                "existe_bi_abc": (
                    "SIM"
                    if existe_abc
                    else "NAO"
                ),
                "existe_bi_fat": (
                    "SIM"
                    if existe_fat
                    else "NAO"
                ),

                "usada_relatorio_bi_abc": usada_abc,
                "usada_relatorio_bi_fat": usada_fat,

                "dependentes_bi_abc": dep_abc,
                "dependentes_bi_fat": dep_fat,

                "candidata_forte_bi_abc": (
                    "SIM"
                    if forte_abc
                    else "NAO"
                ),
                "candidata_forte_bi_fat": (
                    "SIM"
                    if forte_fat
                    else "NAO"
                ),

                "recomendacao": recomendacao,
            }
        )

    auditoria.sort(
        key=lambda x: (
            x["recomendacao"],
            x["medida"].casefold(),
        )
    )

    destino_mestre = salvar_csv(
        "auditoria_mestre_medidas.csv",
        auditoria,
    )

    remocao_ambos = [
        linha
        for linha in auditoria
        if linha["recomendacao"]
        == "CANDIDATA_REMOCAO_AMBOS"
    ]

    destino_ambos = salvar_csv(
        "candidatas_remocao_ambos.csv",
        remocao_ambos,
    )

    divergencias = [
        linha
        for linha in auditoria
        if linha["status_comparacao"]
        == "DAX_DIFERENTE"
    ]

    destino_divergencias = salvar_csv(
        "medidas_dax_diferente.csv",
        divergencias,
    )

    exclusivas = [
        linha
        for linha in auditoria
        if linha["status_comparacao"].startswith(
            "SOMENTE_"
        )
    ]

    destino_exclusivas = salvar_csv(
        "medidas_exclusivas.csv",
        exclusivas,
    )

    qtd_ambos = len(remocao_ambos)

    qtd_so_abc = sum(
        1
        for linha in auditoria
        if linha["recomendacao"]
        == "CANDIDATA_REMOCAO_BI_ABC"
    )

    qtd_so_fat = sum(
        1
        for linha in auditoria
        if linha["recomendacao"]
        == "CANDIDATA_REMOCAO_BI_FAT"
    )

    print("=" * 70)
    print("AUDITORIA MESTRE DE MEDIDAS")
    print("=" * 70)
    print()
    print(
        f"Medidas distintas analisadas: "
        f"{len(auditoria)}"
    )
    print()
    print(
        "Candidatas fortes nos DOIS BIs: "
        f"{qtd_ambos}"
    )
    print(
        "Candidatas somente no BI ABC:   "
        f"{qtd_so_abc}"
    )
    print(
        "Candidatas somente no BI FAT:   "
        f"{qtd_so_fat}"
    )
    print(
        "Mesmo nome / DAX diferente:     "
        f"{len(divergencias)}"
    )
    print(
        "Medidas exclusivas:             "
        f"{len(exclusivas)}"
    )
    print()
    print(f"Auditoria mestre: {destino_mestre}")
    print(f"Remoção em ambos: {destino_ambos}")
    print(f"DAX diferente:    {destino_divergencias}")
    print(f"Exclusivas:        {destino_exclusivas}")


if __name__ == "__main__":
    main()