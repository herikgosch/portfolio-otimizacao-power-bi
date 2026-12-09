from __future__ import annotations

import argparse
import csv
from collections import Counter
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
SAIDAS = RAIZ / "saidas"
ARQUIVO_PROTEGIDAS = RAIZ / "config" / "medidas_protegidas.csv"


def ler_csv(caminho: Path) -> list[dict]:
    if not caminho.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")

    with caminho.open("r", newline="", encoding="utf-8-sig") as arquivo:
        return list(csv.DictReader(arquivo, delimiter=";"))


def carregar_protegidas(nome_bi: str) -> dict[str, str]:
    """Carrega proteções globais legadas e proteções específicas do BI informado.

    A coluna ``bi`` é opcional para manter compatibilidade: uma linha sem ela
    (ou com valor vazio) continua global. Linhas preenchidas aceitam um ou mais
    BIs separados por vírgula.
    """
    if not ARQUIVO_PROTEGIDAS.exists():
        return {}

    bi_atual = nome_bi.casefold()
    protegidas = {}
    for linha in ler_csv(ARQUIVO_PROTEGIDAS):
        medida = linha.get("medida", "").strip()
        escopo = linha.get("bi", "").strip()
        bis_da_linha = {
            bi.strip().casefold()
            for bi in escopo.split(",")
            if bi.strip()
        }
        global_legado = not bis_da_linha or bool(
            bis_da_linha & {"*", "global", "todos"}
        )
        if medida and (global_legado or bi_atual in bis_da_linha):
            protegidas[medida.casefold()] = linha.get("motivo", "").strip()
    return protegidas


def classificar(linha: dict, protegidas: dict[str, str]) -> tuple[str, str]:
    medida = linha["medida"]
    motivo_protecao = protegidas.get(medida.casefold())
    if motivo_protecao is not None:
        return "PROTEGIDA", motivo_protecao or "Medida protegida manualmente."

    if linha["usada_diretamente_relatorio"] == "SIM":
        return "MANTER_USADA_RELATORIO", "Uso direto identificado no relatório."

    if linha["e_dependencia_de_outra_medida"] == "SIM":
        return "MANTER_DEPENDENCIA", "Utilizada por outra medida."

    if linha["referencia_adicional_modelo_semantico"] == "SIM":
        return (
            "MANTER_REFERENCIA_MODELO",
            "Referência adicional identificada no modelo semântico.",
        )

    return (
        "CANDIDATA_FORTE_REVISAO",
        "Sem uso detectado; requer revisão humana antes de qualquer remoção.",
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Classifica a auditoria de um único BI sem remover medidas."
    )
    parser.add_argument("--bi", required=True, help="Nome da pasta do BI.")
    args = parser.parse_args()

    nome_bi = args.bi
    auditoria = ler_csv(SAIDAS / f"auditoria_individual_{nome_bi}.csv")
    protegidas = carregar_protegidas(nome_bi)

    resultado = []
    for linha in auditoria:
        classificacao, motivo = classificar(linha, protegidas)
        resultado.append({
            **linha,
            "classificacao": classificacao,
            "motivo_classificacao": motivo,
        })

    resultado.sort(key=lambda linha: (linha["classificacao"], linha["medida"].casefold()))
    destino = SAIDAS / f"plano_limpeza_individual_{nome_bi}.csv"
    campos = list(resultado[0].keys()) if resultado else [
        "medida", "classificacao", "motivo_classificacao"
    ]
    with destino.open("w", newline="", encoding="utf-8-sig") as arquivo:
        writer = csv.DictWriter(arquivo, fieldnames=campos, delimiter=";")
        writer.writeheader()
        writer.writerows(resultado)

    contagem = Counter(linha["classificacao"] for linha in resultado)
    print("=" * 70)
    print("PLANO DE LIMPEZA INDIVIDUAL")
    print("=" * 70)
    print(f"BI: {nome_bi}")
    for classificacao in (
        "MANTER_USADA_RELATORIO", "MANTER_DEPENDENCIA",
        "MANTER_REFERENCIA_MODELO", "CANDIDATA_FORTE_REVISAO", "PROTEGIDA",
    ):
        print(f"{classificacao:<34} {contagem.get(classificacao, 0):>6}")
    print(f"Arquivo: {destino}")


if __name__ == "__main__":
    main()
