from __future__ import annotations

import csv
import argparse
import json
import re
from collections import defaultdict
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]

MODELOS = {
    "bi_abc": RAIZ / "bi_abc",
    "bi_fat": RAIZ / "bi_fat",
}

PASTA_SAIDA = RAIZ / "saidas"


def selecionar_modelos(nome_bi: str | None) -> dict[str, Path]:
    """Retorna os modelos legados ou somente o BI solicitado."""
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

RE_BRACKET_REFERENCE = re.compile(r"\[([^\[\]]+)\]")


def localizar_pasta(pasta_bi: Path, sufixo: str) -> Path:
    encontrados = [
        p
        for p in pasta_bi.iterdir()
        if p.is_dir() and p.name.endswith(sufixo)
    ]

    if len(encontrados) != 1:
        raise RuntimeError(
            f"Esperado exatamente 1 pasta {sufixo} em {pasta_bi}; "
            f"encontrados: {len(encontrados)}"
        )

    return encontrados[0]


def limpar_nome(nome: str) -> str:
    return nome.strip().replace("''", "'")


def extrair_nomes_medidas(semantic_model: Path) -> set[str]:
    pasta_tables = semantic_model / "definition" / "tables"

    medidas = set()

    for arquivo in sorted(pasta_tables.glob("*.tmdl")):
        linhas = arquivo.read_text(
            encoding="utf-8-sig",
            errors="replace",
        ).splitlines()

        for linha in linhas:
            match = RE_MEASURE.match(linha)

            if not match:
                continue

            nome = limpar_nome(
                match.group(1)
                if match.group(1) is not None
                else match.group(2)
            )

            medidas.add(nome)

    return medidas


def registrar_string(
    valor: str,
    arquivo: Path,
    nomes_exatos: dict[str, str],
    ocorrencias: dict[str, set[str]],
    raiz_report: Path,
) -> None:
    relativo = str(arquivo.relative_to(raiz_report))

    valor_normalizado = valor.casefold()

    # Caso mais comum no PBIR:
    # "Property": "Nome da Medida"
    if valor_normalizado in nomes_exatos:
        nome_real = nomes_exatos[valor_normalizado]
        ocorrencias[nome_real].add(relativo)

    # Também procura referências no formato:
    # [Nome da Medida]
    for referencia in RE_BRACKET_REFERENCE.findall(valor):
        ref_normalizada = referencia.strip().casefold()

        if ref_normalizada in nomes_exatos:
            nome_real = nomes_exatos[ref_normalizada]
            ocorrencias[nome_real].add(relativo)


def percorrer_json(
    objeto,
    arquivo: Path,
    nomes_exatos: dict[str, str],
    ocorrencias: dict[str, set[str]],
    raiz_report: Path,
) -> None:
    if isinstance(objeto, dict):
        for chave, valor in objeto.items():
            if isinstance(chave, str):
                registrar_string(
                    chave,
                    arquivo,
                    nomes_exatos,
                    ocorrencias,
                    raiz_report,
                )

            percorrer_json(
                valor,
                arquivo,
                nomes_exatos,
                ocorrencias,
                raiz_report,
            )

    elif isinstance(objeto, list):
        for item in objeto:
            percorrer_json(
                item,
                arquivo,
                nomes_exatos,
                ocorrencias,
                raiz_report,
            )

    elif isinstance(objeto, str):
        registrar_string(
            objeto,
            arquivo,
            nomes_exatos,
            ocorrencias,
            raiz_report,
        )


def analisar_relatorio(
    report: Path,
    medidas: set[str],
) -> dict[str, set[str]]:
    nomes_exatos = {
        nome.casefold(): nome
        for nome in medidas
    }

    ocorrencias = defaultdict(set)

    arquivos_analisados = 0
    arquivos_invalidos = 0

    extensoes = {
        ".json",
        ".pbir",
    }

    for arquivo in report.rglob("*"):
        if not arquivo.is_file():
            continue

        if arquivo.suffix.lower() not in extensoes:
            continue

        try:
            texto = arquivo.read_text(
                encoding="utf-8-sig",
                errors="strict",
            )

            objeto = json.loads(texto)

        except (UnicodeDecodeError, json.JSONDecodeError):
            arquivos_invalidos += 1
            continue

        arquivos_analisados += 1

        percorrer_json(
            objeto,
            arquivo,
            nomes_exatos,
            ocorrencias,
            report,
        )

    print(f"Arquivos JSON/PBIR analisados: {arquivos_analisados}")

    if arquivos_invalidos:
        print(
            "Arquivos ignorados por não serem JSON válido: "
            f"{arquivos_invalidos}"
        )

    return ocorrencias


def carregar_dependencias(nome_modelo: str) -> dict[str, dict]:
    arquivo = (
        PASTA_SAIDA
        / f"dependencias_medidas_{nome_modelo}.csv"
    )

    if not arquivo.exists():
        raise FileNotFoundError(
            f"Execute mapear_dependencias.py antes.\n"
            f"Arquivo não encontrado: {arquivo}"
        )

    resultado = {}

    with arquivo.open(
        "r",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        reader = csv.DictReader(
            f,
            delimiter=";",
        )

        for linha in reader:
            resultado[linha["medida"]] = linha

    return resultado


def salvar_uso(
    nome_modelo: str,
    medidas: set[str],
    ocorrencias: dict[str, set[str]],
    dependencias: dict[str, dict],
) -> None:
    PASTA_SAIDA.mkdir(
        parents=True,
        exist_ok=True,
    )

    linhas = []

    for medida in sorted(
        medidas,
        key=str.casefold,
    ):
        arquivos = sorted(
            ocorrencias.get(medida, set()),
            key=str.casefold,
        )

        dep = dependencias.get(
            medida,
            {},
        )

        usada_relatorio = bool(arquivos)

        qtd_dependentes = int(
            dep.get(
                "qtd_dependentes_diretos",
                0,
            )
            or 0
        )

        if usada_relatorio:
            status = "USADA_NO_RELATORIO"

        elif qtd_dependentes > 0:
            status = "DEPENDENCIA_DE_OUTRA_MEDIDA"

        else:
            status = "CANDIDATA_A_REVISAO"

        linhas.append(
            {
                "medida": medida,
                "usada_no_relatorio": (
                    "SIM"
                    if usada_relatorio
                    else "NAO"
                ),
                "qtd_arquivos_relatorio": len(arquivos),
                "arquivos_relatorio": " | ".join(arquivos),
                "qtd_dependentes_diretos": qtd_dependentes,
                "dependentes_diretos": dep.get(
                    "dependentes_diretos",
                    "",
                ),
                "status_preliminar": status,
            }
        )

    destino = (
        PASTA_SAIDA
        / f"uso_medidas_relatorio_{nome_modelo}.csv"
    )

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

    candidatas = [
        linha
        for linha in linhas
        if linha["status_preliminar"]
        == "CANDIDATA_A_REVISAO"
    ]

    destino_candidatas = (
        PASTA_SAIDA
        / f"candidatas_revisao_{nome_modelo}.csv"
    )

    with destino_candidatas.open(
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
        writer.writerows(candidatas)

    usadas = sum(
        1
        for linha in linhas
        if linha["usada_no_relatorio"] == "SIM"
    )

    somente_dependencia = sum(
        1
        for linha in linhas
        if linha["status_preliminar"]
        == "DEPENDENCIA_DE_OUTRA_MEDIDA"
    )

    print()
    print(f"Medidas totais: {len(linhas)}")
    print(f"Usadas no relatório: {usadas}")
    print(
        "Não usadas diretamente, mas dependência: "
        f"{somente_dependencia}"
    )
    print(
        "Candidatas preliminares à revisão: "
        f"{len(candidatas)}"
    )
    print(f"Arquivo: {destino}")
    print(f"Candidatas: {destino_candidatas}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Mapeia uso direto de medidas nos relatórios Power BI."
    )
    parser.add_argument(
        "--bi",
        help="Audita somente a pasta de BI informada.",
    )
    args = parser.parse_args()

    print("=" * 70)
    print("MAPA DE USO DAS MEDIDAS NOS RELATÓRIOS")
    print("=" * 70)

    for nome_modelo, pasta_bi in selecionar_modelos(args.bi).items():
        print()
        print(nome_modelo)
        print("-" * 60)

        semantic_model = localizar_pasta(
            pasta_bi,
            ".SemanticModel",
        )

        report = localizar_pasta(
            pasta_bi,
            ".Report",
        )

        medidas = extrair_nomes_medidas(
            semantic_model
        )

        dependencias = carregar_dependencias(
            nome_modelo
        )

        ocorrencias = analisar_relatorio(
            report,
            medidas,
        )

        salvar_uso(
            nome_modelo,
            medidas,
            ocorrencias,
            dependencias,
        )


if __name__ == "__main__":
    main()
