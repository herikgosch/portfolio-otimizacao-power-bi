from __future__ import annotations

import argparse
import csv
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]

SAIDAS = RAIZ / "saidas"

PLANO = SAIDAS / "plano_limpeza_medidas.csv"
DESTINO = SAIDAS / "lote_n3_completo.csv"

MAPA_NIVEIS = {
    "N3_REMOVER_SOMENTE_ABC": "bi_abc",
    "N3_REMOVER_SOMENTE_FAT": "bi_fat",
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


def montar_lote_atual() -> list[dict[str, str]]:
    plano = carregar_csv(PLANO)

    lote = []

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
                "Foi encontrada uma linha N3 "
                "sem nome de medida."
            )

        lote.append(
            {
                "medida": medida,
                "modelo": modelo,
                "nivel_limpeza": nivel,
            }
        )

    chaves = [
        (
            linha["modelo"],
            linha["medida"],
        )
        for linha in lote
    ]

    if len(chaves) != len(set(chaves)):
        raise RuntimeError(
            "O plano N3 contém medidas "
            "duplicadas para o mesmo modelo."
        )

    lote.sort(
        key=lambda linha: (
            linha["modelo"],
            linha["medida"].casefold(),
        )
    )

    return lote


def carregar_lote_salvo() -> list[dict[str, str]]:
    if not DESTINO.exists():
        raise FileNotFoundError(
            "Lote N3 testado não encontrado:\n"
            f"{DESTINO}\n"
            "Execute primeiro --teste-n3."
        )

    lote = carregar_csv(DESTINO)

    obrigatorias = {
        "medida",
        "modelo",
        "nivel_limpeza",
    }

    if lote:
        ausentes = (
            obrigatorias
            - set(lote[0])
        )

        if ausentes:
            raise RuntimeError(
                "O lote N3 salvo está com "
                "estrutura inválida.\n"
                "Colunas ausentes: "
                + ", ".join(
                    sorted(ausentes)
                )
            )

    return lote


def chave_lote(
    linha: dict[str, str],
) -> tuple[str, str, str]:
    return (
        (
            linha.get("modelo")
            or ""
        ).strip(),
        (
            linha.get("medida")
            or ""
        ).strip(),
        (
            linha.get("nivel_limpeza")
            or ""
        ).strip(),
    )


def imprimir_resumo(
    lote: list[dict[str, str]],
) -> None:
    qtd_abc = sum(
        1
        for linha in lote
        if linha["modelo"] == "bi_abc"
    )

    qtd_fat = sum(
        1
        for linha in lote
        if linha["modelo"] == "bi_fat"
    )

    print()
    print(
        f"Medidas selecionadas: {len(lote)}"
    )
    print(f"  bi_abc: {qtd_abc}")
    print(f"  bi_fat: {qtd_fat}")


def gerar_lote() -> None:
    lote = montar_lote_atual()

    if not lote:
        raise RuntimeError(
            "Nenhuma medida N3 encontrada.\n"
            "Nenhuma remoção foi preparada."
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
                "nivel_limpeza",
            ],
            delimiter=";",
        )

        writer.writeheader()
        writer.writerows(lote)

    print("=" * 70)
    print("LOTE N3 COMPLETO")
    print("=" * 70)

    imprimir_resumo(lote)

    print()
    print("Lote congelado para teste.")

    print()
    print(f"Arquivo:\n{DESTINO}")

    print()
    print("Validação do lote N3: OK")


def validar_lote() -> None:
    atual = montar_lote_atual()
    salvo = carregar_lote_salvo()

    conjunto_atual = {
        chave_lote(linha)
        for linha in atual
    }

    conjunto_salvo = {
        chave_lote(linha)
        for linha in salvo
    }

    entradas = (
        conjunto_atual
        - conjunto_salvo
    )

    saidas = (
        conjunto_salvo
        - conjunto_atual
    )

    print("=" * 70)
    print("VALIDAÇÃO DO LOTE N3 TESTADO")
    print("=" * 70)

    print()
    print(
        f"N3 atual:  {len(conjunto_atual)}"
    )
    print(
        f"N3 testado: {len(conjunto_salvo)}"
    )

    if entradas:
        print()
        print(
            "Novas medidas N3 que NÃO "
            "faziam parte do teste:"
        )

        for modelo, medida, _ in sorted(
            entradas,
            key=lambda item: (
                item[0],
                item[1].casefold(),
            ),
        ):
            print(
                f"  - {modelo}: {medida}"
            )

    if saidas:
        print()
        print(
            "Medidas do lote testado que "
            "não são mais N3:"
        )

        for modelo, medida, _ in sorted(
            saidas,
            key=lambda item: (
                item[0],
                item[1].casefold(),
            ),
        ):
            print(
                f"  - {modelo}: {medida}"
            )

    if entradas or saidas:
        raise RuntimeError(
            "O N3 atual mudou desde o teste.\n"
            "A aplicação foi bloqueada.\n"
            "Execute novamente --teste-n3."
        )

    imprimir_resumo(atual)

    print()
    print(
        "O lote atual corresponde "
        "exatamente ao lote testado."
    )

    print()
    print("Validação do lote N3: OK")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Gera ou valida o lote N3 "
            "completo de medidas."
        )
    )

    grupo = (
        parser
        .add_mutually_exclusive_group(
            required=True
        )
    )

    grupo.add_argument(
        "--gerar",
        action="store_true",
        help=(
            "Gera e congela o lote N3 "
            "atual para teste."
        ),
    )

    grupo.add_argument(
        "--validar",
        action="store_true",
        help=(
            "Valida que o N3 atual continua "
            "idêntico ao lote testado."
        ),
    )

    args = parser.parse_args()

    if args.gerar:
        gerar_lote()

    elif args.validar:
        validar_lote()


if __name__ == "__main__":
    main()