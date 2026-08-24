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

PASTA_TESTE = RAIZ / "teste_limpeza_n1_completo"

ARQUIVO_LOTE = (
    RAIZ
    / "saidas"
    / "lote_n1_completo.csv"
)

QUANTIDADE_ESPERADA = None


RE_MEASURE = re.compile(
    r"""^(\s*)measure\s+(?:'((?:''|[^'])*)'|([^=]+?))\s*="""
)


def limpar_nome(nome: str) -> str:
    return nome.strip().replace("''", "'")


def carregar_lote() -> set[str]:
    if not ARQUIVO_LOTE.exists():
        raise FileNotFoundError(
            f"Arquivo do lote não encontrado:\n{ARQUIVO_LOTE}"
        )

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

    lote = {
        linha["medida"]
        for linha in linhas
        if linha.get("medida")
    }

    return lote


def localizar_semantic_model(
    pasta_bi: Path,
) -> Path:
    encontrados = [
        p
        for p in pasta_bi.iterdir()
        if p.is_dir()
        and p.name.endswith(".SemanticModel")
    ]

    if len(encontrados) != 1:
        raise RuntimeError(
            f"Esperado exatamente 1 SemanticModel em:\n"
            f"{pasta_bi}\n"
            f"Encontrados: {len(encontrados)}"
        )

    return encontrados[0]


def localizar_medidas(
    semantic_model: Path,
    nomes_alvo: set[str],
) -> dict[str, tuple[Path, int]]:
    encontrados = {}

    pasta_tables = (
        semantic_model
        / "definition"
        / "tables"
    )

    if not pasta_tables.exists():
        raise FileNotFoundError(
            f"Pasta definition/tables não encontrada:\n"
            f"{pasta_tables}"
        )

    for arquivo in pasta_tables.glob("*.tmdl"):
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
                if nome in encontrados:
                    raise RuntimeError(
                        f"Medida encontrada mais de uma vez "
                        f"no modelo: {nome}"
                    )

                encontrados[nome] = (
                    arquivo,
                    indice,
                )

    return encontrados


def validar_sem_bom(
    arquivo: Path,
) -> None:
    conteudo_bytes = arquivo.read_bytes()

    if conteudo_bytes.startswith(
        b"\xef\xbb\xbf"
    ):
        raise RuntimeError(
            f"ERRO: arquivo TMDL gravado com BOM:\n"
            f"{arquivo}"
        )


def remover_medidas_arquivo(
    arquivo: Path,
    nomes_alvo: set[str],
) -> list[str]:
    linhas = arquivo.read_text(
        encoding="utf-8-sig",
        errors="replace",
    ).splitlines(
        keepends=True
    )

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
                "indent": len(
                    match.group(1)
                ),
                "nome": nome,
            }
        )

    intervalos = []
    removidas = []

    for atual in inicios:
        if atual["nome"] not in nomes_alvo:
            continue

        inicio = atual["indice"]
        indent_medida = atual["indent"]

        fim = len(linhas)

        # A medida termina quando aparece
        # o próximo objeto TMDL com indentação
        # igual ou menor.
        for indice in range(
            inicio + 1,
            len(linhas),
        ):
            texto = linhas[indice].rstrip(
                "\r\n"
            )

            if not texto.strip():
                continue

            indent = (
                len(texto)
                - len(texto.lstrip())
            )

            if indent <= indent_medida:
                fim = indice
                break

        # Não leva linhas vazias pertencentes
        # ao próximo objeto.
        while (
            fim > inicio + 1
            and not linhas[fim - 1].strip()
        ):
            fim -= 1

        intervalos.append(
            (
                inicio,
                fim,
            )
        )

        removidas.append(
            atual["nome"]
        )

    # Remove de baixo para cima para
    # preservar os índices já calculados.
    for inicio, fim in sorted(
        intervalos,
        reverse=True,
    ):
        del linhas[inicio:fim]

        # Evita acumular várias linhas
        # vazias após a remoção.
        while (
            inicio < len(linhas) - 1
            and not linhas[inicio].strip()
            and not linhas[inicio + 1].strip()
        ):
            del linhas[inicio]

    # IMPORTANTE:
    # Power BI/TMDL exige UTF-8 SEM BOM.
    arquivo.write_text(
        "".join(linhas),
        encoding="utf-8",
    )

    validar_sem_bom(
        arquivo
    )

    return removidas


def processar_modelo(
    nome_modelo: str,
    origem: Path,
    lote: set[str],
) -> None:
    if not origem.exists():
        raise FileNotFoundError(
            f"Pasta de origem não encontrada:\n"
            f"{origem}"
        )

    destino = (
        PASTA_TESTE
        / nome_modelo
    )

    if destino.exists():
        shutil.rmtree(
            destino
        )

    shutil.copytree(
        origem,
        destino,
    )

    print()
    print(nome_modelo)
    print("-" * 60)
    print(
        f"Cópia criada em: {destino}"
    )

    semantic_model = localizar_semantic_model(
        destino
    )

    encontrados = localizar_medidas(
        semantic_model,
        lote,
    )

    ausentes = (
        lote
        - set(encontrados)
    )

    if ausentes:
        print()
        print(
            "ERRO: algumas medidas do lote "
            "não foram encontradas:"
        )

        for medida in sorted(
            ausentes,
            key=str.casefold,
        ):
            print(
                f"  AUSENTE  {medida}"
            )

        raise RuntimeError(
            f"Remoção cancelada em "
            f"{nome_modelo}."
        )

    por_arquivo: dict[
        Path,
        set[str],
    ] = {}

    for medida, (
        arquivo,
        _,
    ) in encontrados.items():
        por_arquivo.setdefault(
            arquivo,
            set(),
        ).add(
            medida
        )

    removidas_total = []

    for arquivo, medidas in (
        por_arquivo.items()
    ):
        removidas = (
            remover_medidas_arquivo(
                arquivo,
                medidas,
            )
        )

        removidas_total.extend(
            removidas
        )

    if set(removidas_total) != lote:
        faltantes = (
            lote
            - set(removidas_total)
        )

        extras = (
            set(removidas_total)
            - lote
        )

        mensagem = [
            f"Validação de remoção falhou "
            f"em {nome_modelo}."
        ]

        if faltantes:
            mensagem.append(
                "Não removidas: "
                + ", ".join(
                    sorted(
                        faltantes,
                        key=str.casefold,
                    )
                )
            )

        if extras:
            mensagem.append(
                "Removidas indevidamente: "
                + ", ".join(
                    sorted(
                        extras,
                        key=str.casefold,
                    )
                )
            )

        raise RuntimeError(
            "\n".join(mensagem)
        )

    # Confirma que nenhuma medida
    # do lote continua no modelo.
    restantes = localizar_medidas(
        semantic_model,
        lote,
    )

    if restantes:
        raise RuntimeError(
            "Ainda existem medidas do lote "
            f"em {nome_modelo}:\n"
            + "\n".join(
                f"  - {nome}"
                for nome in sorted(
                    restantes,
                    key=str.casefold,
                )
            )
        )

    # Validação adicional:
    # verifica TODOS os TMDL da cópia.
    pasta_tables = (
        semantic_model
        / "definition"
        / "tables"
    )

    for arquivo_tmdl in (
        pasta_tables.glob("*.tmdl")
    ):
        validar_sem_bom(
            arquivo_tmdl
        )

    print(
        f"Medidas removidas: "
        f"{len(removidas_total)}"
    )

    for medida in sorted(
        removidas_total,
        key=str.casefold,
    ):
        print(
            f"  OK  {medida}"
        )

    print(
        "Validação UTF-8 sem BOM: OK"
    )


def main() -> None:
    print("=" * 70)
    print(
        "REMOÇÃO CONTROLADA - "
        "LOTE N1 COMPLETO"
    )
    print("=" * 70)

    lote = carregar_lote()

    print()
    print(
        f"Medidas selecionadas: "
        f"{len(lote)}"
    )

    if not lote:
        raise RuntimeError(
            "Nenhuma medida N1 foi selecionada para remoção."
        )

    PASTA_TESTE.mkdir(
        parents=True,
        exist_ok=True,
    )

    for (
        nome_modelo,
        origem,
    ) in ORIGENS.items():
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
        "Os arquivos originais NÃO "
        "foram alterados."
    )
    print(
        f"Use as cópias em:\n"
        f"{PASTA_TESTE}"
    )


if __name__ == "__main__":
    main()