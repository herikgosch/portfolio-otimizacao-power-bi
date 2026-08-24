from __future__ import annotations

import csv
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from tkinter import NONE


RAIZ = Path(__file__).resolve().parents[1]

ORIGENS = {
    "bi_abc": RAIZ / "bi_abc",
    "bi_fat": RAIZ / "bi_fat",
}

ARQUIVO_LOTE = RAIZ / "saidas" / "lote_n1_completo.csv"
PASTA_BACKUPS = RAIZ / "backups"

QUANTIDADE_ESPERADA = NONE


RE_MEASURE = re.compile(
    r"""^(\s*)measure\s+(?:'((?:''|[^'])*)'|([^=]+?))\s*="""
)


def limpar_nome(nome: str) -> str:
    return nome.strip().replace("''", "'")


def carregar_lote() -> set[str]:
    if not ARQUIVO_LOTE.exists():
        raise FileNotFoundError(
            f"Lote N1 não encontrado:\n{ARQUIVO_LOTE}"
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

    if not lote:
         raise RuntimeError(
        "Nenhuma medida N1 foi selecionada para remoção."
    )

    return lote


def localizar_semantic_model(pasta_bi: Path) -> Path:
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


def validar_sem_bom(arquivo: Path) -> None:
    if arquivo.read_bytes().startswith(b"\xef\xbb\xbf"):
        raise RuntimeError(
            f"Arquivo TMDL com BOM detectado:\n{arquivo}"
        )


def contar_medidas(semantic_model: Path) -> int:
    pasta_tables = (
        semantic_model
        / "definition"
        / "tables"
    )

    total = 0

    for arquivo in pasta_tables.glob("*.tmdl"):
        linhas = arquivo.read_text(
            encoding="utf-8-sig",
            errors="replace",
        ).splitlines()

        total += sum(
            1
            for linha in linhas
            if RE_MEASURE.match(linha)
        )

    return total


def extrair_blocos_medidas(
    semantic_model: Path,
    nomes_alvo: set[str],
) -> dict[str, dict]:
    pasta_tables = (
        semantic_model
        / "definition"
        / "tables"
    )

    encontrados = {}

    for arquivo in pasta_tables.glob("*.tmdl"):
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
                    "indent": len(match.group(1)),
                    "nome": nome,
                }
            )

        for atual in inicios:
            nome = atual["nome"]

            if nome not in nomes_alvo:
                continue

            if nome in encontrados:
                raise RuntimeError(
                    f"Medida duplicada encontrada: {nome}"
                )

            inicio = atual["indice"]
            indent_medida = atual["indent"]
            fim = len(linhas)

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

            encontrados[nome] = {
                "arquivo": arquivo,
                "arquivo_relativo": str(
                    arquivo.relative_to(
                        semantic_model
                    )
                ),
                "tabela": arquivo.stem,
                "inicio": inicio,
                "fim": fim,
                "bloco_tmdl": "".join(
                    linhas[inicio:fim]
                ),
            }

    return encontrados


def criar_backup(
    timestamp: str,
) -> Path:
    destino_backup = (
        PASTA_BACKUPS
        / f"antes_limpeza_n1_{timestamp}"
    )

    if destino_backup.exists():
        raise RuntimeError(
            f"Backup já existe:\n{destino_backup}"
        )

    destino_backup.mkdir(
        parents=True,
        exist_ok=False,
    )

    for nome_modelo, origem in ORIGENS.items():
        destino = (
            destino_backup
            / nome_modelo
        )

        shutil.copytree(
            origem,
            destino,
        )

    # Guarda também os arquivos de auditoria usados
    # para decidir a remoção.
    arquivos_auditoria = [
        "lote_n1_completo.csv",
        "plano_limpeza_medidas.csv",
        "auditoria_mestre_medidas.csv",
    ]

    pasta_auditoria = (
        destino_backup
        / "auditoria"
    )

    pasta_auditoria.mkdir()

    for nome in arquivos_auditoria:
        origem = (
            RAIZ
            / "saidas"
            / nome
        )

        if origem.exists():
            shutil.copy2(
                origem,
                pasta_auditoria / nome,
            )

    return destino_backup


def criar_manifesto(
    backup: Path,
    lote: set[str],
) -> Path:
    manifesto = {
        "gerado_em": datetime.now().isoformat(),
        "quantidade_medidas": len(lote),
        "modelos": {},
    }

    for nome_modelo, pasta_bi in ORIGENS.items():
        semantic_model = localizar_semantic_model(
            pasta_bi
        )

        blocos = extrair_blocos_medidas(
            semantic_model,
            lote,
        )

        ausentes = (
            lote
            - set(blocos)
        )

        if ausentes:
            raise RuntimeError(
                f"Medidas N1 ausentes em {nome_modelo}:\n"
                + "\n".join(
                    f"  - {nome}"
                    for nome in sorted(
                        ausentes,
                        key=str.casefold,
                    )
                )
            )

        manifesto["modelos"][nome_modelo] = [
            {
                "medida": nome,
                "tabela": dados["tabela"],
                "arquivo": dados[
                    "arquivo_relativo"
                ],
                "bloco_tmdl": dados[
                    "bloco_tmdl"
                ],
            }
            for nome, dados in sorted(
                blocos.items(),
                key=lambda item: (
                    item[0].casefold()
                ),
            )
        ]

    destino = (
        backup
        / "manifesto_recuperacao_n1.json"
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

    objetos = []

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

        objetos.append(
            {
                "indice": indice,
                "indent": len(match.group(1)),
                "nome": nome,
            }
        )

    intervalos = []
    removidas = []

    for atual in objetos:
        if atual["nome"] not in nomes_alvo:
            continue

        inicio = atual["indice"]
        indent_medida = atual["indent"]
        fim = len(linhas)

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
        del linhas[inicio:fim]

    # Escrita transacional:
    # primeiro temporário, depois replace.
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
    lote: set[str],
) -> tuple[int, int]:
    semantic_model = localizar_semantic_model(
        pasta_bi
    )

    total_antes = contar_medidas(
        semantic_model
    )

    encontrados = extrair_blocos_medidas(
        semantic_model,
        lote,
    )

    ausentes = (
        lote
        - set(encontrados)
    )

    if ausentes:
        raise RuntimeError(
            f"Medidas ausentes em {nome_modelo}:\n"
            + "\n".join(
                sorted(
                    ausentes,
                    key=str.casefold,
                )
            )
        )

    por_arquivo = {}

    for medida, dados in encontrados.items():
        arquivo = dados["arquivo"]

        por_arquivo.setdefault(
            arquivo,
            set(),
        ).add(
            medida
        )

    removidas_total = []

    for arquivo, medidas in por_arquivo.items():
        removidas_total.extend(
            remover_medidas_arquivo(
                arquivo,
                medidas,
            )
        )

    if set(removidas_total) != lote:
        raise RuntimeError(
            f"Remoção incompleta em {nome_modelo}."
        )

    restantes = extrair_blocos_medidas(
        semantic_model,
        lote,
    )

    if restantes:
        raise RuntimeError(
            f"Ainda existem medidas N1 "
            f"em {nome_modelo}."
        )

    # Validação de todos os TMDL.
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

    total_depois = contar_medidas(
        semantic_model
    )

    esperado = (
        total_antes
        - len(lote)
    )

    if total_depois != esperado:
        raise RuntimeError(
            f"Contagem inesperada em {nome_modelo}.\n"
            f"Antes: {total_antes}\n"
            f"Depois: {total_depois}\n"
            f"Esperado: {esperado}"
        )

    return (
        total_antes,
        total_depois,
    )


def restaurar_backup(
    backup: Path,
) -> None:
    print()
    print("RESTAURANDO BACKUP...")

    for nome_modelo, destino in ORIGENS.items():
        origem_backup = (
            backup
            / nome_modelo
        )

        if destino.exists():
            shutil.rmtree(
                destino
            )

        shutil.copytree(
            origem_backup,
            destino,
        )

        print(
            f"  OK  {nome_modelo}"
        )


def main() -> None:
    print("=" * 70)
    print("APLICAÇÃO DEFINITIVA - LIMPEZA N1")
    print("=" * 70)

    print()
    print(
        "IMPORTANTE: os dois Power BI Desktop "
        "devem estar fechados."
    )

    lote = carregar_lote()

    print()
    print(
        f"Medidas selecionadas: {len(lote)}"
    )

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    )

    print()
    print("Criando backup completo...")

    backup = criar_backup(
        timestamp
    )

    print(
        f"Backup criado em:\n{backup}"
    )

    print()
    print(
        "Gerando manifesto de recuperação..."
    )

    manifesto = criar_manifesto(
        backup,
        lote,
    )

    print(
        f"Manifesto:\n{manifesto}"
    )

    resultados = {}

    try:
        for nome_modelo, pasta_bi in (
            ORIGENS.items()
        ):
            print()
            print(nome_modelo)
            print("-" * 60)

            antes, depois = aplicar_em_modelo(
                nome_modelo,
                pasta_bi,
                lote,
            )

            resultados[nome_modelo] = {
                "antes": antes,
                "depois": depois,
            }

            print(
                f"Medidas antes:  {antes}"
            )
            print(
                f"Medidas depois: {depois}"
            )
            print(
                f"Removidas:      {antes - depois}"
            )
            print(
                "UTF-8 sem BOM:   OK"
            )

    except Exception:
        print()
        print("=" * 70)
        print("ERRO DURANTE A LIMPEZA")
        print("=" * 70)

        restaurar_backup(
            backup
        )

        print()
        print(
            "Os modelos originais foram "
            "restaurados automaticamente."
        )

        raise

    log = {
        "executado_em": datetime.now().isoformat(),
        "backup": str(backup),
        "manifesto": str(manifesto),
        "quantidade_removida": len(lote),
        "resultados": resultados,
    }

    log_path = (
        RAIZ
        / "saidas"
        / f"resultado_limpeza_n1_{timestamp}.json"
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
    print("LIMPEZA N1 CONCLUÍDA")
    print("=" * 70)
    print()
    print(
        f"Backup preservado em:\n{backup}"
    )
    print()
    print(
        f"Log da execução:\n{log_path}"
    )


if __name__ == "__main__":
    main()