from __future__ import annotations

import csv
import argparse
import re
import unicodedata
from collections import defaultdict
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]

MODELOS = {
    "bi_abc": RAIZ / "bi_abc",
    "bi_fat": RAIZ / "bi_fat",
}

PASTA_SAIDA = RAIZ / "saidas"


def selecionar_modelos(nome_bi: str | None) -> dict[str, Path]:
    """Retorna o conjunto legado ou um único BI solicitado."""
    if nome_bi is None:
        return MODELOS

    pasta_bi = RAIZ / nome_bi
    if not pasta_bi.is_dir():
        raise FileNotFoundError(
            f"Pasta do BI não encontrada: {pasta_bi}"
        )

    return {nome_bi: pasta_bi}


RE_MEASURE = re.compile(
    r"""^\s*measure\s+(?:'((?:''|[^'])*)'|([^=]+?))\s*=\s*(.*)$"""
)

RE_REFERENCIA = re.compile(r"\[([^\[\]]+)\]")


def normalizar_nome(nome: str) -> str:
    return unicodedata.normalize("NFC", nome).strip().casefold()


def localizar_semantic_model(pasta_bi: Path) -> Path:
    encontrados = [
        p
        for p in pasta_bi.iterdir()
        if p.is_dir() and p.name.endswith(".SemanticModel")
    ]

    if len(encontrados) != 1:
        raise RuntimeError(
            f"Esperado exatamente 1 SemanticModel em {pasta_bi}; "
            f"encontrados: {len(encontrados)}"
        )

    return encontrados[0]


def limpar_nome(nome: str) -> str:
    return nome.strip().replace("''", "'")


def extrair_medidas_arquivo(arquivo: Path) -> list[dict]:
    linhas = arquivo.read_text(
        encoding="utf-8-sig",
        errors="replace",
    ).splitlines()

    resultado = []
    i = 0

    propriedades = (
        "formatString:",
        "displayFolder:",
        "lineageTag:",
        "description:",
        "isHidden:",
        "dataCategory:",
        "annotation ",
    )

    while i < len(linhas):
        match = RE_MEASURE.match(linhas[i])

        if not match:
            i += 1
            continue

        nome = limpar_nome(
            match.group(1)
            if match.group(1) is not None
            else match.group(2)
        )

        primeira_expressao = match.group(3)

        bloco = []

        if primeira_expressao.strip():
            bloco.append(primeira_expressao)

        i += 1

        while i < len(linhas):
            if RE_MEASURE.match(linhas[i]):
                break

            bloco.append(linhas[i])
            i += 1

        expressao = []

        for linha in bloco:
            texto = linha.strip()

            if texto.startswith(propriedades):
                continue

            expressao.append(linha)

        while expressao and not expressao[0].strip():
            expressao.pop(0)

        while expressao and not expressao[-1].strip():
            expressao.pop()

        resultado.append(
            {
                "medida": nome,
                "tabela": arquivo.stem,
                "dax": "\n".join(expressao).strip(),
            }
        )

    return resultado


def extrair_modelo(semantic_model: Path) -> dict[str, dict]:
    pasta_tables = semantic_model / "definition" / "tables"

    medidas = {}

    for arquivo in sorted(pasta_tables.glob("*.tmdl")):
        for medida in extrair_medidas_arquivo(arquivo):
            nome = medida["medida"]

            if nome in medidas:
                raise RuntimeError(
                    f"Medida duplicada encontrada: {nome}"
                )

            medidas[nome] = medida

    return medidas


def identificar_dependencias(
    medidas: dict[str, dict],
) -> dict[str, set[str]]:
    indice = {normalizar_nome(nome): nome for nome in medidas}
    if len(indice) != len(medidas):
        raise ValueError("Nomes de medidas ambíguos após normalização NFC/casefold")

    dependencias = {}

    for nome, dados in medidas.items():
        deps = {
            indice[normalizar_nome(ref)]
            for ref in RE_REFERENCIA.findall(dados["dax"])
            if normalizar_nome(ref) in indice
        }
        deps.discard(nome)

        dependencias[nome] = deps

    return dependencias


def construir_dependentes(
    dependencias: dict[str, set[str]],
) -> dict[str, set[str]]:
    dependentes = defaultdict(set)

    for medida, deps in dependencias.items():
        for dependencia in deps:
            dependentes[dependencia].add(medida)

    return dependentes


def calcular_dependentes_transitivos(
    medida: str,
    dependentes: dict[str, set[str]],
) -> set[str]:
    visitados = set()
    pilha = list(dependentes.get(medida, set()))

    while pilha:
        atual = pilha.pop()

        if atual in visitados:
            continue

        visitados.add(atual)
        pilha.extend(
            dependentes.get(atual, set()) - visitados
        )

    return visitados


def salvar_resultados(
    nome_modelo: str,
    medidas: dict[str, dict],
    dependencias: dict[str, set[str]],
) -> None:
    PASTA_SAIDA.mkdir(parents=True, exist_ok=True)

    dependentes = construir_dependentes(dependencias)

    resumo = []

    for nome in sorted(medidas, key=str.casefold):
        deps = sorted(
            dependencias.get(nome, set()),
            key=str.casefold,
        )

        usados_por = sorted(
            dependentes.get(nome, set()),
            key=str.casefold,
        )

        transitivos = calcular_dependentes_transitivos(
            nome,
            dependentes,
        )

        resumo.append(
            {
                "medida": nome,
                "tabela": medidas[nome]["tabela"],
                "qtd_dependencias_diretas": len(deps),
                "dependencias_diretas": " | ".join(deps),
                "qtd_dependentes_diretos": len(usados_por),
                "dependentes_diretos": " | ".join(usados_por),
                "qtd_dependentes_totais": len(transitivos),
                "sem_dependentes": (
                    "SIM"
                    if not usados_por
                    else "NAO"
                ),
            }
        )

    destino_resumo = (
        PASTA_SAIDA
        / f"dependencias_medidas_{nome_modelo}.csv"
    )

    with destino_resumo.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=resumo[0].keys(),
            delimiter=";",
        )
        writer.writeheader()
        writer.writerows(resumo)

    arestas = []

    for medida, deps in dependencias.items():
        for dependencia in sorted(deps, key=str.casefold):
            arestas.append(
                {
                    "medida": medida,
                    "depende_de": dependencia,
                }
            )

    destino_arestas = (
        PASTA_SAIDA
        / f"mapa_dependencias_{nome_modelo}.csv"
    )

    with destino_arestas.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["medida", "depende_de"],
            delimiter=";",
        )
        writer.writeheader()
        writer.writerows(arestas)

    sem_dependentes = [
        linha
        for linha in resumo
        if linha["sem_dependentes"] == "SIM"
    ]

    print()
    print(f"{nome_modelo}")
    print("-" * 60)
    print(f"Medidas: {len(medidas)}")
    print(f"Relações entre medidas: {len(arestas)}")
    print(
        "Medidas sem outras medidas dependentes: "
        f"{len(sem_dependentes)}"
    )
    print(f"Arquivo: {destino_resumo}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Mapeia dependências entre medidas Power BI."
    )
    parser.add_argument(
        "--bi",
        help="Audita somente a pasta de BI informada.",
    )
    args = parser.parse_args()

    print("=" * 70)
    print("MAPA DE DEPENDÊNCIAS DE MEDIDAS")
    print("=" * 70)

    for nome_modelo, pasta in selecionar_modelos(args.bi).items():
        semantic_model = localizar_semantic_model(pasta)

        medidas = extrair_modelo(semantic_model)

        dependencias = identificar_dependencias(medidas)

        salvar_resultados(
            nome_modelo,
            medidas,
            dependencias,
        )


if __name__ == "__main__":
    main()
