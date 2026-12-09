from __future__ import annotations

import argparse
import csv
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
SAIDAS = RAIZ / "saidas"


def ler_csv(caminho: Path) -> list[dict]:
    if not caminho.exists():
        raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")

    with caminho.open("r", newline="", encoding="utf-8-sig") as arquivo:
        return list(csv.DictReader(arquivo, delimiter=";"))


def indexar(linhas: list[dict]) -> dict[str, dict]:
    return {linha["medida"]: linha for linha in linhas}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Consolida a auditoria de um único BI."
    )
    parser.add_argument("--bi", required=True, help="Nome da pasta do BI.")
    args = parser.parse_args()

    nome_bi = args.bi
    dependencias = ler_csv(
        SAIDAS / f"dependencias_medidas_{nome_bi}.csv"
    )
    uso_relatorio = indexar(ler_csv(
        SAIDAS / f"uso_medidas_relatorio_{nome_bi}.csv"
    ))
    uso_modelo = indexar(ler_csv(
        SAIDAS / f"uso_modelo_semantico_{nome_bi}.csv"
    ))

    linhas = []
    for dependencia in sorted(dependencias, key=lambda item: item["medida"].casefold()):
        medida = dependencia["medida"]
        relatorio = uso_relatorio.get(medida, {})
        modelo = uso_modelo.get(medida, {})
        usada_relatorio = relatorio.get("usada_no_relatorio", "NAO")
        qtd_dependentes = int(
            dependencia.get("qtd_dependentes_diretos", 0) or 0
        )
        referenciada_modelo = modelo.get(
            "referenciada_no_modelo_semantico", "NAO"
        )
        candidata_forte = (
            modelo.get("status_final_preliminar")
            == "CANDIDATA_FORTE_A_REMOCAO"
        )

        if usada_relatorio == "SIM":
            observacao = "Uso direto identificado no relatório."
        elif qtd_dependentes > 0:
            observacao = "Utilizada por outra medida."
        elif referenciada_modelo == "SIM":
            observacao = "Referência adicional identificada no modelo semântico."
        elif candidata_forte:
            observacao = "Sem uso detectado; candidata forte somente para revisão."
        else:
            observacao = "Sem conclusão automática; revisar evidências disponíveis."

        linhas.append({
            "medida": medida,
            "tabela": dependencia.get("tabela", ""),
            # O CSV de dependências atual não expõe o DAX. Mantemos a coluna
            # para compatibilidade futura sem reler/alterar o SemanticModel.
            "dax": dependencia.get("dax", ""),
            "usada_diretamente_relatorio": usada_relatorio,
            "qtd_dependentes_diretos": qtd_dependentes,
            "qtd_dependentes_transitivos": dependencia.get(
                "qtd_dependentes_totais", ""
            ),
            "e_dependencia_de_outra_medida": "SIM" if qtd_dependentes else "NAO",
            "referencia_adicional_modelo_semantico": referenciada_modelo,
            "qtd_referencias_modelo": modelo.get("qtd_referencias_modelo", "0"),
            "candidata_forte": "SIM" if candidata_forte else "NAO",
            "observacoes": observacao,
        })

    destino = SAIDAS / f"auditoria_individual_{nome_bi}.csv"
    with destino.open("w", newline="", encoding="utf-8-sig") as arquivo:
        campos = [
            "medida", "tabela", "dax", "usada_diretamente_relatorio",
            "qtd_dependentes_diretos", "qtd_dependentes_transitivos",
            "e_dependencia_de_outra_medida",
            "referencia_adicional_modelo_semantico",
            "qtd_referencias_modelo", "candidata_forte", "observacoes",
        ]
        writer = csv.DictWriter(arquivo, fieldnames=campos, delimiter=";")
        writer.writeheader()
        writer.writerows(linhas)

    print("=" * 70)
    print("AUDITORIA INDIVIDUAL DE MEDIDAS")
    print("=" * 70)
    print(f"BI: {nome_bi}")
    print(f"Medidas consolidadas: {len(linhas)}")
    print(f"Arquivo: {destino}")


if __name__ == "__main__":
    main()
