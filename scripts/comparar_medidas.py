from __future__ import annotations

import csv
import re
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]

PASTA_BI_1 = RAIZ / "bi_abc"
PASTA_BI_2 = RAIZ / "bi_fat"

NOME_BI_1 = "bi_abc"
NOME_BI_2 = "bi_fat"

PASTA_SAIDA = RAIZ / "saidas"


RE_MEASURE = re.compile(
    r"""^\s*measure\s+(?:'((?:''|[^'])*)'|([^=]+?))\s*=\s*(.*)$"""
)

PROPRIEDADES_TMDL = (
    "formatString:",
    "displayFolder:",
    "lineageTag:",
    "description:",
    "isHidden:",
    "dataCategory:",
    "annotation ",
)


def localizar_semantic_model(pasta_bi: Path) -> Path:
    encontrados = [
        p
        for p in pasta_bi.iterdir()
        if p.is_dir() and p.name.endswith(".SemanticModel")
    ]

    if not encontrados:
        raise FileNotFoundError(
            f"Nenhuma pasta .SemanticModel encontrada em: {pasta_bi}"
        )

    if len(encontrados) > 1:
        nomes = "\n".join(f"  - {p.name}" for p in encontrados)
        raise RuntimeError(
            f"Mais de um SemanticModel encontrado em {pasta_bi}:\n{nomes}"
        )

    return encontrados[0]


def normalizar_dax(texto: str) -> str:
    """
    Normalização apenas para comparação.

    Mantém o conteúdo da expressão, mas remove diferenças irrelevantes
    de espaços, tabs e quebras de linha.
    """
    return " ".join(texto.split())


def limpar_nome_medida(nome: str) -> str:
    nome = nome.strip()

    # TMDL representa apóstrofo dentro de identificador quoted como ''
    return nome.replace("''", "'")


def extrair_medidas_arquivo(arquivo: Path) -> list[dict]:
    linhas = arquivo.read_text(
        encoding="utf-8-sig",
        errors="replace",
    ).splitlines()

    medidas = []
    i = 0

    while i < len(linhas):
        linha = linhas[i]
        match = RE_MEASURE.match(linha)

        if not match:
            i += 1
            continue

        nome_quoted = match.group(1)
        nome_unquoted = match.group(2)
        resto_primeira_linha = match.group(3)

        nome = limpar_nome_medida(
            nome_quoted if nome_quoted is not None else nome_unquoted
        )

        bloco = []

        if resto_primeira_linha.strip():
            bloco.append(resto_primeira_linha)

        i += 1

        while i < len(linhas):
            proxima = linhas[i]

            # Próxima medida: encerra a atual.
            if RE_MEASURE.match(proxima):
                break

            bloco.append(proxima)
            i += 1

        expressao = []
        display_folder = ""
        format_string = ""
        lineage_tag = ""

        for linha_bloco in bloco:
            texto = linha_bloco.strip()

            if texto.startswith("displayFolder:"):
                display_folder = texto.split(":", 1)[1].strip()
                continue

            if texto.startswith("formatString:"):
                format_string = texto.split(":", 1)[1].strip()
                continue

            if texto.startswith("lineageTag:"):
                lineage_tag = texto.split(":", 1)[1].strip()
                continue

            if texto.startswith(PROPRIEDADES_TMDL):
                continue

            expressao.append(linha_bloco)

        # Remove linhas vazias somente das extremidades.
        while expressao and not expressao[0].strip():
            expressao.pop(0)

        while expressao and not expressao[-1].strip():
            expressao.pop()

        dax = "\n".join(expressao).strip()

        medidas.append(
            {
                "tabela": arquivo.stem,
                "medida": nome,
                "dax": dax,
                "dax_normalizado": normalizar_dax(dax),
                "display_folder": display_folder,
                "format_string": format_string,
                "lineage_tag": lineage_tag,
                "arquivo": str(arquivo),
            }
        )

    return medidas


def extrair_medidas_modelo(semantic_model: Path) -> dict[str, dict]:
    pasta_tables = semantic_model / "definition" / "tables"

    if not pasta_tables.exists():
        raise FileNotFoundError(
            f"Pasta definition/tables não encontrada em:\n{semantic_model}"
        )

    resultado = {}

    for arquivo in sorted(pasta_tables.glob("*.tmdl")):
        for medida in extrair_medidas_arquivo(arquivo):
            nome = medida["medida"]

            if nome in resultado:
                raise RuntimeError(
                    f"Medida duplicada encontrada no modelo: {nome}"
                )

            resultado[nome] = medida

    return resultado


def comparar(
    medidas_1: dict[str, dict],
    medidas_2: dict[str, dict],
) -> list[dict]:
    todos_nomes = sorted(
        set(medidas_1) | set(medidas_2),
        key=str.casefold,
    )

    resultado = []

    for nome in todos_nomes:
        m1 = medidas_1.get(nome)
        m2 = medidas_2.get(nome)

        if m1 is None:
            status = f"SOMENTE_{NOME_BI_2.upper()}"

        elif m2 is None:
            status = f"SOMENTE_{NOME_BI_1.upper()}"

        elif m1["dax_normalizado"] != m2["dax_normalizado"]:
            status = "DAX_DIFERENTE"

        elif (
            m1["display_folder"] != m2["display_folder"]
            or m1["format_string"] != m2["format_string"]
        ):
            status = "DAX_IGUAL_METADADOS_DIFERENTES"

        else:
            status = "IGUAL"

        resultado.append(
            {
                "medida": nome,
                "status": status,
                f"tabela_{NOME_BI_1}": m1["tabela"] if m1 else "",
                f"tabela_{NOME_BI_2}": m2["tabela"] if m2 else "",
                f"pasta_{NOME_BI_1}": m1["display_folder"] if m1 else "",
                f"pasta_{NOME_BI_2}": m2["display_folder"] if m2 else "",
                f"formato_{NOME_BI_1}": m1["format_string"] if m1 else "",
                f"formato_{NOME_BI_2}": m2["format_string"] if m2 else "",
                f"dax_{NOME_BI_1}": m1["dax"] if m1 else "",
                f"dax_{NOME_BI_2}": m2["dax"] if m2 else "",
            }
        )

    return resultado


def salvar_csv(resultado: list[dict]) -> Path:
    PASTA_SAIDA.mkdir(parents=True, exist_ok=True)

    destino = PASTA_SAIDA / "comparacao_medidas.csv"

    with destino.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=resultado[0].keys(),
            delimiter=";",
        )
        writer.writeheader()
        writer.writerows(resultado)

    return destino


def imprimir_resumo(
    medidas_1: dict[str, dict],
    medidas_2: dict[str, dict],
    comparacao: list[dict],
) -> None:
    contagens = {}

    for item in comparacao:
        status = item["status"]
        contagens[status] = contagens.get(status, 0) + 1

    print()
    print("=" * 70)
    print("COMPARAÇÃO DE MEDIDAS POWER BI")
    print("=" * 70)
    print()
    print(f"{NOME_BI_1}: {len(medidas_1)} medidas")
    print(f"{NOME_BI_2}: {len(medidas_2)} medidas")
    print()

    ordem = [
        "IGUAL",
        "DAX_IGUAL_METADADOS_DIFERENTES",
        "DAX_DIFERENTE",
        f"SOMENTE_{NOME_BI_1.upper()}",
        f"SOMENTE_{NOME_BI_2.upper()}",
    ]

    for status in ordem:
        print(f"{status:<40} {contagens.get(status, 0):>6}")

    print()
    print("=" * 70)


def main() -> None:
    semantic_1 = localizar_semantic_model(PASTA_BI_1)
    semantic_2 = localizar_semantic_model(PASTA_BI_2)

    print(f"Modelo 1: {semantic_1.name}")
    print(f"Modelo 2: {semantic_2.name}")

    medidas_1 = extrair_medidas_modelo(semantic_1)
    medidas_2 = extrair_medidas_modelo(semantic_2)

    comparacao = comparar(
        medidas_1,
        medidas_2,
    )

    imprimir_resumo(
        medidas_1,
        medidas_2,
        comparacao,
    )

    arquivo_saida = salvar_csv(comparacao)

    print(f"Relatório salvo em:")
    print(arquivo_saida)


if __name__ == "__main__":
    main()