from __future__ import annotations

import csv
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]

SAIDAS = RAIZ / "saidas"
CONFIG = RAIZ / "config"

PLANO = SAIDAS / "plano_limpeza_medidas.csv"
PROTEGIDAS = CONFIG / "medidas_protegidas.csv"
DESTINO = SAIDAS / "lote_n4_aprovado.csv"

MAPA_NIVEIS = {
    "N4_EXCLUSIVA_ABC_CANDIDATA_REMOCAO": "bi_abc",
    "N4_EXCLUSIVA_FAT_CANDIDATA_REMOCAO": "bi_fat",
}

MEDIDAS_APROVADAS = {
    "bi_abc": {
        "Qtd Produto Motor CODPRO",
    },
    "bi_fat": set(),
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


def carregar_protegidas() -> set[str]:
    linhas = carregar_csv(PROTEGIDAS)

    protegidas = {
        (
            linha.get("medida")
            or ""
        ).strip()
        for linha in linhas
        if (
            linha.get("medida")
            or ""
        ).strip()
    }

    return protegidas


def carregar_n4_atual() -> dict[str, set[str]]:
    plano = carregar_csv(PLANO)

    resultado = {
        "bi_abc": set(),
        "bi_fat": set(),
    }

    for linha in plano:
        nivel = (
            linha.get("nivel_limpeza")
            or ""
        ).strip()

        modelo = MAPA_NIVEIS.get(nivel)

        if modelo is None:
            continue

        medida = (
            linha.get("medida")
            or ""
        ).strip()

        if not medida:
            raise RuntimeError(
                "Foi encontrada uma linha N4 "
                "sem nome de medida."
            )

        resultado[modelo].add(
            medida
        )

    return resultado


def validar_lote(
    n4_atual: dict[str, set[str]],
    protegidas: set[str],
) -> None:
    erros = []

    for modelo in (
        "bi_abc",
        "bi_fat",
    ):
        atuais = n4_atual[modelo]
        aprovadas = MEDIDAS_APROVADAS[modelo]

        ausentes = (
            aprovadas
            - atuais
        )

        if ausentes:
            erros.append(
                (
                    "Medidas aprovadas que não "
                    f"estão mais no N4 de {modelo}:"
                )
            )

            erros.extend(
                f"  - {medida}"
                for medida in sorted(
                    ausentes,
                    key=str.casefold,
                )
            )

        aprovadas_protegidas = (
            aprovadas
            & protegidas
        )

        if aprovadas_protegidas:
            erros.append(
                (
                    "ERRO: medidas aprovadas para "
                    "remoção também estão protegidas "
                    f"em {modelo}:"
                )
            )

            erros.extend(
                f"  - {medida}"
                for medida in sorted(
                    aprovadas_protegidas,
                    key=str.casefold,
                )
            )

        nao_aprovadas = (
            atuais
            - aprovadas
        )

        nao_protegidas = (
            nao_aprovadas
            - protegidas
        )

        if nao_protegidas:
            erros.append(
                (
                    "Existem medidas N4 ainda não "
                    f"revisadas em {modelo}:"
                )
            )

            erros.extend(
                f"  - {medida}"
                for medida in sorted(
                    nao_protegidas,
                    key=str.casefold,
                )
            )

    if erros:
        raise RuntimeError(
            "\n".join(erros)
            + "\n\nNenhuma remoção foi preparada."
        )


def main() -> None:
    n4_atual = carregar_n4_atual()
    protegidas = carregar_protegidas()

    validar_lote(
        n4_atual,
        protegidas,
    )

    lote = []

    for modelo in (
        "bi_abc",
        "bi_fat",
    ):
        for medida in sorted(
            MEDIDAS_APROVADAS[modelo],
            key=str.casefold,
        ):
            lote.append(
                {
                    "medida": medida,
                    "modelo": modelo,
                }
            )

    if not lote:
        raise RuntimeError(
            "Nenhuma medida N4 foi aprovada "
            "para remoção."
        )

    with DESTINO.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "medida",
                "modelo",
            ],
            delimiter=";",
        )

        writer.writeheader()
        writer.writerows(
            lote
        )

    qtd_atual_abc = len(
        n4_atual["bi_abc"]
    )

    qtd_atual_fat = len(
        n4_atual["bi_fat"]
    )

    qtd_abc = len(
        MEDIDAS_APROVADAS["bi_abc"]
    )

    qtd_fat = len(
        MEDIDAS_APROVADAS["bi_fat"]
    )

    protegidas_n4 = (
        (
            n4_atual["bi_abc"]
            | n4_atual["bi_fat"]
        )
        & protegidas
    )

    print("=" * 70)
    print("LOTE N4 APROVADO")
    print("=" * 70)

    print()
    print("N4 encontrados na auditoria:")

    print(
        f"  bi_abc: {qtd_atual_abc}"
    )

    print(
        f"  bi_fat: {qtd_atual_fat}"
    )

    print()
    print("Aprovados para remoção:")

    print(
        f"  bi_abc: {qtd_abc}"
    )

    print(
        f"  bi_fat: {qtd_fat}"
    )

    print(
        f"  total:  {qtd_abc + qtd_fat}"
    )

    print()
    print(
        "N4 preservados por proteção manual: "
        f"{len(protegidas_n4)}"
    )

    for medida in sorted(
        protegidas_n4,
        key=str.casefold,
    ):
        print(
            f"  - {medida}"
        )

    print()
    print("Medidas aprovadas:")

    for linha in lote:
        print(
            f"  - {linha['modelo']}: "
            f"{linha['medida']}"
        )

    print()
    print(
        f"Arquivo:\n{DESTINO}"
    )

    print()
    print(
        "Validação do lote N4: OK"
    )


if __name__ == "__main__":
    main()