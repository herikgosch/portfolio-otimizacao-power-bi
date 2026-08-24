from __future__ import annotations

import csv
import re
import shutil
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]

ORIGENS = {
    "bi_abc": RAIZ / "bi_abc",
    "bi_fat": RAIZ / "bi_fat",
}

PASTA_TESTE = RAIZ / "teste_limpeza"
ARQUIVO_LOTE = RAIZ / "saidas" / "primeiro_lote_teste.csv"

RE_MEASURE = re.compile(
    r"""^(\s*)measure\s+(?:'((?:''|[^'])*)'|([^=]+?))\s*="""
)


def limpar_nome(nome: str) -> str:
    return nome.strip().replace("''", "'")


def carregar_lote() -> set[str]:
    with ARQUIVO_LOTE.open(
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

    return {
        linha["medida"]
        for linha in linhas
    }


def localizar_semantic_model(pasta_bi: Path) -> Path:
    encontrados = [
        p
        for p in pasta_bi.iterdir()
        if p.is_dir()
        and p.name.endswith(".SemanticModel")
    ]

    if len(encontrados) != 1:
        raise RuntimeError(
            f"Esperado exatamente 1 SemanticModel em {pasta_bi}; "
            f"encontrados: {len(encontrados)}"
        )

    return encontrados[0]


def localizar_medidas(
    semantic_model: Path,
    nomes_alvo: set[str],
) -> dict[str, tuple[Path, int]]:
    encontrados = {}

    tables = (
        semantic_model
        / "definition"
        / "tables"
    )

    for arquivo in tables.glob("*.tmdl"):
        linhas = arquivo.read_text(
            encoding="utf-8-sig",
            errors="replace",
        ).splitlines()

        for indice, linha in enumerate(linhas):
            match = RE_MEASURE.match(linha)

            if not match:
                continue

            nome = limpar_nome(
                match.group(2)
                if match.group(2) is not None
                else match.group(3)
            )

            if nome in nomes_alvo:
                encontrados[nome] = (
                    arquivo,
                    indice,
                )

    return encontrados


def remover_medidas_arquivo(
    arquivo: Path,
    nomes_alvo: set[str],
) -> list[str]:
    linhas = arquivo.read_text(
        encoding="utf-8-sig",
        errors="replace",
    ).splitlines(keepends=True)

    inicios = []

    for indice, linha in enumerate(linhas):
        match = RE_MEASURE.match(
            linha.rstrip("\r\n")
        )

        if not match:
            continue

        nome = limpar_nome(
            match.group(2)
            if match.group(2) is not None
            else match.group(3)
        )

        inicios.append(
            {
                "indice": indice,
                "indent": len(match.group(1)),
                "nome": nome,
            }
        )

    intervalos = []
    removidas = []

    for posicao, atual in enumerate(inicios):
        if atual["nome"] not in nomes_alvo:
            continue

        inicio = atual["indice"]
        indent_medida = atual["indent"]

        fim = len(linhas)

        # Procura o próximo objeto irmão da medida.
        for indice in range(
            inicio + 1,
            len(linhas),
        ):
            texto = linhas[indice].rstrip(
                "\r\n"
            )

            if not texto.strip():
                continue

            indent = len(texto) - len(
                texto.lstrip()
            )

            # Um objeto com indentação igual ou menor
            # encerra o bloco da medida.
            if indent <= indent_medida:
                fim = indice
                break

        # Inclui linhas vazias imediatamente após a medida,
        # sem avançar sobre o próximo objeto.
        while (
            fim > inicio + 1
            and not linhas[fim - 1].strip()
        ):
            fim -= 1

        intervalos.append(
            (inicio, fim)
        )

        removidas.append(
            atual["nome"]
        )

    # Remove de baixo para cima para não alterar índices.
    for inicio, fim in sorted(
        intervalos,
        reverse=True,
    ):
        del linhas[inicio:fim]

        # Evita excesso de linhas vazias.
        while (
            inicio < len(linhas) - 1
            and not linhas[inicio].strip()
            and not linhas[inicio + 1].strip()
        ):
            del linhas[inicio]

    arquivo.write_text(
        "".join(linhas),
        encoding="utf-8-sig",
    )

    return removidas


def processar_modelo(
    nome_modelo: str,
    origem: Path,
    lote: set[str],
) -> None:
    destino = (
        PASTA_TESTE
        / nome_modelo
    )

    if destino.exists():
        shutil.rmtree(destino)

    shutil.copytree(
        origem,
        destino,
    )

    semantic_model = localizar_semantic_model(
        destino
    )

    encontrados = localizar_medidas(
        semantic_model,
        lote,
    )

    ausentes = lote - set(encontrados)

    if ausentes:
        print()
        print(
            f"ERRO: algumas medidas não foram "
            f"encontradas em {nome_modelo}:"
        )

        for medida in sorted(
            ausentes,
            key=str.casefold,
        ):
            print(f"  - {medida}")

        raise RuntimeError(
            "Remoção cancelada."
        )

    por_arquivo = {}

    for medida, (
        arquivo,
        _,
    ) in encontrados.items():
        por_arquivo.setdefault(
            arquivo,
            set(),
        ).add(medida)

    removidas_total = []

    for arquivo, medidas in por_arquivo.items():
        removidas = remover_medidas_arquivo(
            arquivo,
            medidas,
        )

        removidas_total.extend(
            removidas
        )

    if set(removidas_total) != lote:
        raise RuntimeError(
            f"Validação de remoção falhou "
            f"em {nome_modelo}."
        )

    # Confirma que as medidas realmente sumiram.
    restantes = localizar_medidas(
        semantic_model,
        lote,
    )

    if restantes:
        raise RuntimeError(
            f"Ainda existem medidas do lote "
            f"em {nome_modelo}: "
            f"{sorted(restantes)}"
        )

    print()
    print(nome_modelo)
    print("-" * 60)
    print(
        f"Cópia criada em: {destino}"
    )
    print(
        f"Medidas removidas: "
        f"{len(removidas_total)}"
    )

    for medida in sorted(
        removidas_total,
        key=str.casefold,
    ):
        print(f"  OK  {medida}")


def main() -> None:
    print("=" * 70)
    print("REMOÇÃO CONTROLADA - LOTE DE TESTE")
    print("=" * 70)

    lote = carregar_lote()

    print()
    print(
        f"Medidas selecionadas: {len(lote)}"
    )

    if len(lote) != 10:
        raise RuntimeError(
            "Esperadas exatamente 10 medidas "
            "no primeiro lote."
        )

    PASTA_TESTE.mkdir(
        parents=True,
        exist_ok=True,
    )

    for nome_modelo, origem in ORIGENS.items():
        processar_modelo(
            nome_modelo,
            origem,
            lote,
        )

    print()
    print("=" * 70)
    print("TESTE PREPARADO")
    print("=" * 70)
    print()
    print(
        "Os arquivos originais NÃO foram alterados."
    )
    print(
        f"Use as cópias em: {PASTA_TESTE}"
    )


if __name__ == "__main__":
    main()