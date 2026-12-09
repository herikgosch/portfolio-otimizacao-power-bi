from __future__ import annotations

import csv
import argparse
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


RE_REFERENCIA_COLCHETES = re.compile(
    r"\[([^\[\]]+)\]"
)

RE_OBJETO_MEASURE = re.compile(
    r"""^\s*measure\s+(?:'((?:''|[^'])*)'|([^=]+?))\s*(=)?\s*$""",
    re.IGNORECASE,
)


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


def carregar_candidatas(nome_modelo: str) -> dict[str, dict]:
    arquivo = (
        PASTA_SAIDA
        / f"candidatas_revisao_{nome_modelo}.csv"
    )

    if not arquivo.exists():
        raise FileNotFoundError(
            f"Arquivo não encontrado: {arquivo}\n"
            "Execute mapear_uso_relatorio.py primeiro."
        )

    candidatas = {}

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
            candidatas[linha["medida"]] = linha

    return candidatas


def normalizar_nome(nome: str) -> str:
    return nome.strip().replace("''", "'")


def registrar_ocorrencia(
    ocorrencias: dict[str, set[str]],
    medida: str,
    arquivo: Path,
    linha_numero: int,
    semantic_model: Path,
    tipo: str,
) -> None:
    relativo = arquivo.relative_to(semantic_model)

    ocorrencias[medida].add(
        f"{relativo} | linha {linha_numero} | {tipo}"
    )


def analisar_modelo_semantico(
    semantic_model: Path,
    candidatas: dict[str, dict],
) -> dict[str, set[str]]:
    candidatos_casefold = {
        nome.casefold(): nome
        for nome in candidatas
    }

    ocorrencias = defaultdict(set)

    arquivos_analisados = 0

    extensoes = {
        ".tmdl",
        ".json",
        ".pbism",
    }

    for arquivo in semantic_model.rglob("*"):
        if not arquivo.is_file():
            continue

        if arquivo.suffix.lower() not in extensoes:
            continue

        try:
            linhas = arquivo.read_text(
                encoding="utf-8-sig",
                errors="replace",
            ).splitlines()
        except OSError:
            continue

        arquivos_analisados += 1

        for numero_linha, linha in enumerate(
            linhas,
            start=1,
        ):
            # -------------------------------------------------
            # 1. Referências DAX no formato [Nome da Medida]
            # -------------------------------------------------

            referencias = RE_REFERENCIA_COLCHETES.findall(
                linha
            )

            for referencia in referencias:
                chave = referencia.strip().casefold()

                if chave not in candidatos_casefold:
                    continue

                medida = candidatos_casefold[chave]

                registrar_ocorrencia(
                    ocorrencias,
                    medida,
                    arquivo,
                    numero_linha,
                    semantic_model,
                    "REFERENCIA_COLCHETES",
                )

            # -------------------------------------------------
            # 2. Referências estruturais TMDL:
            #
            # measure 'Nome'
            #
            # sem "=" significa que não é a definição normal
            # da medida dentro da tabela.
            # -------------------------------------------------

            match_measure = RE_OBJETO_MEASURE.match(linha)

            if match_measure:
                nome = normalizar_nome(
                    match_measure.group(1)
                    if match_measure.group(1) is not None
                    else match_measure.group(2)
                )

                tem_igual = match_measure.group(3) is not None

                chave = nome.casefold()

                if (
                    chave in candidatos_casefold
                    and not tem_igual
                ):
                    medida = candidatos_casefold[chave]

                    registrar_ocorrencia(
                        ocorrencias,
                        medida,
                        arquivo,
                        numero_linha,
                        semantic_model,
                        "REFERENCIA_ESTRUTURAL",
                    )

    print(
        f"Arquivos do modelo analisados: "
        f"{arquivos_analisados}"
    )

    return ocorrencias


def salvar_resultados(
    nome_modelo: str,
    candidatas: dict[str, dict],
    ocorrencias: dict[str, set[str]],
) -> None:
    linhas = []
    campos = [
        "medida",
        "usada_no_relatorio",
        "qtd_dependentes_diretos",
        "referenciada_no_modelo_semantico",
        "qtd_referencias_modelo",
        "referencias_modelo",
        "status_final_preliminar",
    ]

    for medida in sorted(
        candidatas,
        key=str.casefold,
    ):
        refs = sorted(
            ocorrencias.get(medida, set()),
            key=str.casefold,
        )

        usada_modelo = bool(refs)

        linhas.append(
            {
                "medida": medida,
                "usada_no_relatorio": candidatas[medida].get(
                    "usada_no_relatorio",
                    "",
                ),
                "qtd_dependentes_diretos": candidatas[
                    medida
                ].get(
                    "qtd_dependentes_diretos",
                    "",
                ),
                "referenciada_no_modelo_semantico": (
                    "SIM"
                    if usada_modelo
                    else "NAO"
                ),
                "qtd_referencias_modelo": len(refs),
                "referencias_modelo": " | ".join(refs),
                "status_final_preliminar": (
                    "REVISAR_REFERENCIA_MODELO"
                    if usada_modelo
                    else "CANDIDATA_FORTE_A_REMOCAO"
                ),
            }
        )

    destino = (
        PASTA_SAIDA
        / f"uso_modelo_semantico_{nome_modelo}.csv"
    )

    with destino.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=campos,
            delimiter=";",
        )

        writer.writeheader()
        writer.writerows(linhas)

    candidatas_fortes = [
        linha
        for linha in linhas
        if linha["status_final_preliminar"]
        == "CANDIDATA_FORTE_A_REMOCAO"
    ]

    destino_fortes = (
        PASTA_SAIDA
        / f"candidatas_fortes_remocao_{nome_modelo}.csv"
    )

    with destino_fortes.open(
        "w",
        newline="",
        encoding="utf-8-sig",
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=campos,
            delimiter=";",
        )

        writer.writeheader()
        writer.writerows(candidatas_fortes)

    referenciadas = len(linhas) - len(candidatas_fortes)

    print()
    print(f"Candidatas recebidas: {len(linhas)}")
    print(
        "Com referência adicional no modelo: "
        f"{referenciadas}"
    )
    print(
        "Candidatas fortes à remoção: "
        f"{len(candidatas_fortes)}"
    )
    print(f"Arquivo completo: {destino}")
    print(f"Candidatas fortes: {destino_fortes}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Mapeia referências de medidas em objetos do modelo."
    )
    parser.add_argument(
        "--bi",
        help="Audita somente a pasta de BI informada.",
    )
    args = parser.parse_args()

    print("=" * 70)
    print("USO DE MEDIDAS EM OUTROS OBJETOS DO MODELO")
    print("=" * 70)

    for nome_modelo, pasta_bi in selecionar_modelos(args.bi).items():
        print()
        print(nome_modelo)
        print("-" * 60)

        semantic_model = localizar_semantic_model(
            pasta_bi
        )

        candidatas = carregar_candidatas(
            nome_modelo
        )

        ocorrencias = analisar_modelo_semantico(
            semantic_model,
            candidatas,
        )

        salvar_resultados(
            nome_modelo,
            candidatas,
            ocorrencias,
        )


if __name__ == "__main__":
    main()
