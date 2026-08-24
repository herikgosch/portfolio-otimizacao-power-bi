from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]

ORIGENS = {
    "bi_abc": RAIZ / "bi_abc",
    "bi_fat": RAIZ / "bi_fat",
}

ARQUIVO_LOTE = (
    RAIZ
    / "saidas"
    / "lote_n4_aprovado.csv"
)

PASTA_TESTE = (
    RAIZ
    / "teste_limpeza_n4_aprovado"
)

PASTA_BACKUPS = RAIZ / "backups"

RE_MEASURE = re.compile(
    r"""^(\s*)measure\s+(?:'((?:''|[^'])*)'|([^=]+?))\s*="""
)


def limpar_nome(
    nome: str,
) -> str:
    return (
        nome.strip()
        .replace("''", "'")
    )


def carregar_lote() -> dict[str, set[str]]:
    if not ARQUIVO_LOTE.exists():
        raise FileNotFoundError(
            f"Lote N4 não encontrado:\n"
            f"{ARQUIVO_LOTE}"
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

    if not linhas:
        raise RuntimeError(
            "O lote N4 está vazio."
        )

    lote = {
        "bi_abc": set(),
        "bi_fat": set(),
    }

    chaves = set()

    for linha in linhas:
        medida = (
            linha.get("medida")
            or ""
        ).strip()

        modelo = (
            linha.get("modelo")
            or ""
        ).strip()

        if not medida:
            raise RuntimeError(
                "O lote N4 contém uma "
                "medida sem nome."
            )

        if modelo not in lote:
            raise RuntimeError(
                "Modelo inválido no lote N4:\n"
                f"{modelo}"
            )

        chave = (
            modelo,
            medida,
        )

        if chave in chaves:
            raise RuntimeError(
                "Medida duplicada no lote N4:\n"
                f"{modelo}: {medida}"
            )

        chaves.add(chave)

        lote[modelo].add(
            medida
        )

    total = sum(
        len(medidas)
        for medidas in lote.values()
    )

    if total == 0:
        raise RuntimeError(
            "Nenhuma medida válida foi "
            "encontrada no lote N4."
        )

    return lote


def localizar_semantic_model(
    pasta_bi: Path,
) -> Path:
    encontrados = [
        p
        for p in pasta_bi.iterdir()
        if (
            p.is_dir()
            and p.name.endswith(
                ".SemanticModel"
            )
        )
    ]

    if len(encontrados) != 1:
        raise RuntimeError(
            "Esperado exatamente "
            "1 SemanticModel em:\n"
            f"{pasta_bi}\n"
            "Encontrados: "
            f"{len(encontrados)}"
        )

    return encontrados[0]


def validar_sem_bom(
    arquivo: Path,
) -> None:
    if arquivo.read_bytes().startswith(
        b"\xef\xbb\xbf"
    ):
        raise RuntimeError(
            "Arquivo TMDL gravado "
            f"com BOM:\n{arquivo}"
        )


def validar_tmdls_sem_bom(
    semantic_model: Path,
) -> None:
    pasta_tables = (
        semantic_model
        / "definition"
        / "tables"
    )

    for arquivo in pasta_tables.glob(
        "*.tmdl"
    ):
        validar_sem_bom(
            arquivo
        )


def contar_medidas(
    semantic_model: Path,
) -> int:
    pasta_tables = (
        semantic_model
        / "definition"
        / "tables"
    )

    total = 0

    for arquivo in pasta_tables.glob(
        "*.tmdl"
    ):
        linhas = arquivo.read_text(
            encoding="utf-8-sig",
            errors="replace",
        ).splitlines()

        total += sum(
            1
            for linha in linhas
            if RE_MEASURE.match(
                linha
            )
        )

    return total


def extrair_blocos_medidas(
    semantic_model: Path,
    nomes_alvo: set[str],
) -> dict[str, dict]:
    if not nomes_alvo:
        return {}

    pasta_tables = (
        semantic_model
        / "definition"
        / "tables"
    )

    encontrados: dict[str, dict] = {}

    for arquivo in pasta_tables.glob(
        "*.tmdl"
    ):
        linhas = arquivo.read_text(
            encoding="utf-8-sig",
            errors="replace",
        ).splitlines(
            keepends=True
        )

        medidas_arquivo = []

        for indice, linha in enumerate(
            linhas
        ):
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

            medidas_arquivo.append(
                {
                    "indice": indice,
                    "indent": len(
                        match.group(1)
                    ),
                    "nome": nome,
                }
            )

        for atual in medidas_arquivo:
            nome = atual["nome"]

            if nome not in nomes_alvo:
                continue

            if nome in encontrados:
                raise RuntimeError(
                    "Medida encontrada mais "
                    "de uma vez:\n"
                    f"{nome}"
                )

            inicio = atual["indice"]
            indent_medida = (
                atual["indent"]
            )

            fim = len(linhas)

            for indice in range(
                inicio + 1,
                len(linhas),
            ):
                texto = linhas[
                    indice
                ].rstrip("\r\n")

                if not texto.strip():
                    continue

                indent = (
                    len(texto)
                    - len(
                        texto.lstrip()
                    )
                )

                if indent <= indent_medida:
                    fim = indice
                    break

            encontrados[nome] = {
                "arquivo": arquivo,
                "arquivo_relativo": str(
                    arquivo.relative_to(
                        semantic_model
                    )
                ),
                "tabela": arquivo.stem,
                "bloco_tmdl": "".join(
                    linhas[inicio:fim]
                ),
            }

    return encontrados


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

    medidas_arquivo = []

    for indice, linha in enumerate(
        linhas
    ):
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

        medidas_arquivo.append(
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

    for atual in medidas_arquivo:
        if atual["nome"] not in nomes_alvo:
            continue

        inicio = atual["indice"]
        indent_medida = atual["indent"]

        fim = len(linhas)

        for indice in range(
            inicio + 1,
            len(linhas),
        ):
            texto = linhas[
                indice
            ].rstrip("\r\n")

            if not texto.strip():
                continue

            indent = (
                len(texto)
                - len(
                    texto.lstrip()
                )
            )

            if indent <= indent_medida:
                fim = indice
                break

        while (
            fim > inicio + 1
            and not linhas[
                fim - 1
            ].strip()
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

    for inicio, fim in sorted(
        intervalos,
        reverse=True,
    ):
        del linhas[
            inicio:fim
        ]

        while (
            inicio < len(linhas) - 1
            and not linhas[
                inicio
            ].strip()
            and not linhas[
                inicio + 1
            ].strip()
        ):
            del linhas[
                inicio
            ]

    temporario = arquivo.with_name(
        arquivo.name + ".tmp"
    )

    temporario.write_text(
        "".join(linhas),
        encoding="utf-8",
    )

    validar_sem_bom(
        temporario
    )

    os.replace(
        temporario,
        arquivo,
    )

    validar_sem_bom(
        arquivo
    )

    return removidas


def aplicar_em_modelo(
    nome_modelo: str,
    pasta_bi: Path,
    medidas: set[str],
) -> tuple[int, int]:
    semantic_model = (
        localizar_semantic_model(
            pasta_bi
        )
    )

    total_antes = contar_medidas(
        semantic_model
    )

    if not medidas:
        validar_tmdls_sem_bom(
            semantic_model
        )

        return (
            total_antes,
            total_antes,
        )

    encontrados = (
        extrair_blocos_medidas(
            semantic_model,
            medidas,
        )
    )

    ausentes = (
        medidas
        - set(encontrados)
    )

    if ausentes:
        raise RuntimeError(
            "Medidas N4 ausentes "
            f"em {nome_modelo}:\n"
            + "\n".join(
                f"  - {nome}"
                for nome in sorted(
                    ausentes,
                    key=str.casefold,
                )
            )
        )

    por_arquivo: dict[
        Path,
        set[str],
    ] = {}

    for medida, dados in (
        encontrados.items()
    ):
        arquivo = dados[
            "arquivo"
        ]

        por_arquivo.setdefault(
            arquivo,
            set(),
        ).add(
            medida
        )

    removidas_total = []

    for arquivo, nomes in (
        por_arquivo.items()
    ):
        removidas_total.extend(
            remover_medidas_arquivo(
                arquivo,
                nomes,
            )
        )

    if set(removidas_total) != medidas:
        raise RuntimeError(
            "Remoção N4 incompleta "
            f"em {nome_modelo}."
        )

    restantes = (
        extrair_blocos_medidas(
            semantic_model,
            medidas,
        )
    )

    if restantes:
        raise RuntimeError(
            "Ainda existem medidas "
            f"N4 em {nome_modelo}:\n"
            + "\n".join(
                sorted(
                    restantes,
                    key=str.casefold,
                )
            )
        )

    validar_tmdls_sem_bom(
        semantic_model
    )

    total_depois = contar_medidas(
        semantic_model
    )

    esperado = (
        total_antes
        - len(medidas)
    )

    if total_depois != esperado:
        raise RuntimeError(
            "Contagem inesperada "
            f"em {nome_modelo}.\n"
            f"Antes: {total_antes}\n"
            f"Depois: {total_depois}\n"
            f"Esperado: {esperado}"
        )

    return (
        total_antes,
        total_depois,
    )


def executar_teste(
    lote: dict[str, set[str]],
) -> None:
    print("=" * 70)
    print(
        "TESTE CONTROLADO - "
        "LIMPEZA N4"
    )
    print("=" * 70)

    PASTA_TESTE.mkdir(
        parents=True,
        exist_ok=True,
    )

    for nome_modelo, origem in (
        ORIGENS.items()
    ):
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

        medidas = lote[
            nome_modelo
        ]

        print()
        print(nome_modelo)
        print("-" * 60)

        print(
            f"Cópia criada em:\n"
            f"{destino}"
        )

        print(
            f"N4 selecionadas: "
            f"{len(medidas)}"
        )

        antes, depois = (
            aplicar_em_modelo(
                nome_modelo,
                destino,
                medidas,
            )
        )

        print(
            f"Medidas antes:  {antes}"
        )

        print(
            f"Medidas depois: {depois}"
        )

        print(
            "Removidas:      "
            f"{antes - depois}"
        )

        print(
            "UTF-8 sem BOM:   OK"
        )

    print()
    print("=" * 70)
    print("TESTE N4 PREPARADO")
    print("=" * 70)

    print()
    print(
        "Os BIs originais NÃO "
        "foram alterados."
    )

    print(
        "Abra e valide os PBIPs em:"
    )

    print(PASTA_TESTE)


def criar_backup(
    timestamp: str,
) -> Path:
    destino = (
        PASTA_BACKUPS
        / (
            "antes_limpeza_n4_"
            f"{timestamp}"
        )
    )

    if destino.exists():
        raise RuntimeError(
            f"Backup já existe:\n"
            f"{destino}"
        )

    destino.mkdir(
        parents=True,
        exist_ok=False,
    )

    for nome_modelo, origem in (
        ORIGENS.items()
    ):
        shutil.copytree(
            origem,
            destino
            / nome_modelo,
        )

    auditoria = (
        destino
        / "auditoria"
    )

    auditoria.mkdir()

    arquivos = [
        RAIZ
        / "saidas"
        / "lote_n4_aprovado.csv",

        RAIZ
        / "saidas"
        / "plano_limpeza_medidas.csv",

        RAIZ
        / "saidas"
        / "auditoria_mestre_medidas.csv",

        RAIZ
        / "config"
        / "medidas_protegidas.csv",
    ]

    for origem in arquivos:
        if origem.exists():
            shutil.copy2(
                origem,
                auditoria
                / origem.name,
            )

    return destino


def criar_manifesto(
    backup: Path,
    lote: dict[str, set[str]],
) -> Path:
    manifesto = {
        "gerado_em":
            datetime.now().isoformat(),

        "tipo":
            "limpeza_n4_aprovada",

        "modelos": {},
    }

    for nome_modelo, pasta_bi in (
        ORIGENS.items()
    ):
        semantic_model = (
            localizar_semantic_model(
                pasta_bi
            )
        )

        medidas = lote[
            nome_modelo
        ]

        blocos = (
            extrair_blocos_medidas(
                semantic_model,
                medidas,
            )
        )

        ausentes = (
            medidas
            - set(blocos)
        )

        if ausentes:
            raise RuntimeError(
                "Manifesto não pôde "
                "ser gerado.\n"
                "Medidas ausentes em "
                f"{nome_modelo}:\n"
                + "\n".join(
                    sorted(
                        ausentes,
                        key=str.casefold,
                    )
                )
            )

        manifesto[
            "modelos"
        ][nome_modelo] = {
            "quantidade":
                len(medidas),

            "medidas": [
                {
                    "medida": nome,
                    "tabela":
                        dados["tabela"],
                    "arquivo":
                        dados[
                            "arquivo_relativo"
                        ],
                    "bloco_tmdl":
                        dados[
                            "bloco_tmdl"
                        ],
                }
                for nome, dados
                in sorted(
                    blocos.items(),
                    key=lambda item:
                        item[0].casefold(),
                )
            ],
        }

    destino = (
        backup
        / "manifesto_recuperacao_n4.json"
    )

    destino.write_text(
        json.dumps(
            manifesto,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return destino


def restaurar_backup(
    backup: Path,
) -> None:
    print()
    print("RESTAURANDO BACKUP...")

    for nome_modelo, destino in (
        ORIGENS.items()
    ):
        origem = (
            backup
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

        print(
            f"  OK  {nome_modelo}"
        )


def executar_aplicacao(
    lote: dict[str, set[str]],
) -> None:
    print("=" * 70)
    print(
        "APLICAÇÃO DEFINITIVA - "
        "LIMPEZA N4"
    )
    print("=" * 70)

    print()
    print(
        "IMPORTANTE: os dois "
        "Power BI Desktop devem "
        "estar fechados."
    )

    timestamp = (
        datetime.now().strftime(
            "%Y%m%d_%H%M%S"
        )
    )

    print()
    print(
        "Criando backup completo..."
    )

    backup = criar_backup(
        timestamp
    )

    print(
        f"Backup criado em:\n"
        f"{backup}"
    )

    print()
    print(
        "Gerando manifesto "
        "de recuperação..."
    )

    manifesto = criar_manifesto(
        backup,
        lote,
    )

    print(
        f"Manifesto:\n"
        f"{manifesto}"
    )

    resultados = {}

    try:
        for nome_modelo, pasta_bi in (
            ORIGENS.items()
        ):
            medidas = lote[
                nome_modelo
            ]

            print()
            print(nome_modelo)
            print("-" * 60)

            print(
                f"N4 selecionadas: "
                f"{len(medidas)}"
            )

            antes, depois = (
                aplicar_em_modelo(
                    nome_modelo,
                    pasta_bi,
                    medidas,
                )
            )

            resultados[
                nome_modelo
            ] = {
                "selecionadas":
                    len(medidas),
                "antes": antes,
                "depois": depois,
                "removidas":
                    antes - depois,
            }

            print(
                f"Medidas antes:  "
                f"{antes}"
            )

            print(
                f"Medidas depois: "
                f"{depois}"
            )

            print(
                "Removidas:      "
                f"{antes - depois}"
            )

            print(
                "UTF-8 sem BOM:   OK"
            )

    except Exception:
        print()
        print("=" * 70)
        print(
            "ERRO DURANTE "
            "A LIMPEZA N4"
        )
        print("=" * 70)

        restaurar_backup(
            backup
        )

        print()
        print(
            "Os modelos originais "
            "foram restaurados."
        )

        raise

    log = {
        "executado_em":
            datetime.now().isoformat(),

        "backup":
            str(backup),

        "manifesto":
            str(manifesto),

        "resultados":
            resultados,
    }

    log_path = (
        RAIZ
        / "saidas"
        / (
            "resultado_limpeza_n4_"
            f"{timestamp}.json"
        )
    )

    log_path.write_text(
        json.dumps(
            log,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print()
    print("=" * 70)
    print("LIMPEZA N4 CONCLUÍDA")
    print("=" * 70)

    print()
    print(
        f"Backup preservado em:\n"
        f"{backup}"
    )

    print()
    print(
        f"Log da execução:\n"
        f"{log_path}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Testa ou aplica o lote "
            "N4 aprovado manualmente."
        )
    )

    grupo = (
        parser
        .add_mutually_exclusive_group(
            required=True
        )
    )

    grupo.add_argument(
        "--teste",
        action="store_true",
        help=(
            "Cria cópias dos BIs e "
            "remove o N4 somente nelas."
        ),
    )

    grupo.add_argument(
        "--aplicar",
        action="store_true",
        help=(
            "Aplica o N4 nos BIs "
            "originais com backup."
        ),
    )

    args = parser.parse_args()

    lote = carregar_lote()

    print()
    print(
        "N4 selecionadas:"
    )

    print(
        "  bi_abc: "
        f"{len(lote['bi_abc'])}"
    )

    print(
        "  bi_fat: "
        f"{len(lote['bi_fat'])}"
    )

    print()

    if args.teste:
        executar_teste(
            lote
        )

    elif args.aplicar:
        executar_aplicacao(
            lote
        )


if __name__ == "__main__":
    main()