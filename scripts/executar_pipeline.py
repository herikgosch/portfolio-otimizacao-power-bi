from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
SCRIPTS = RAIZ / "scripts"


ETAPAS_AUDITORIA = [
    (
        "Comparar bibliotecas de medidas",
        "comparar_medidas.py",
    ),
    (
        "Mapear dependências",
        "mapear_dependencias.py",
    ),
    (
        "Mapear uso nos relatórios",
        "mapear_uso_relatorio.py",
    ),
    (
        "Mapear uso no modelo semântico",
        "mapear_uso_modelo_semantico.py",
    ),
    (
        "Consolidar auditoria",
        "consolidar_auditoria.py",
    ),
    (
        "Classificar limpeza",
        "classificar_limpeza.py",
    ),
    (
        "Selecionar lote N1",
        "selecionar_n1_completo.py",
    ),
]


def executar_script(
    titulo: str,
    nome_script: str,
    *argumentos: str,
) -> None:
    caminho = (
        SCRIPTS
        / nome_script
    )

    if not caminho.exists():
        raise FileNotFoundError(
            "Script não encontrado:\n"
            f"{caminho}"
        )

    print()
    print("=" * 80)
    print(titulo.upper())
    print("=" * 80)

    print(
        f"Executando: {nome_script}"
    )

    print()

    resultado = subprocess.run(
        [
            sys.executable,
            str(caminho),
            *argumentos,
        ],
        cwd=RAIZ,
    )

    if resultado.returncode != 0:
        print()
        print("=" * 80)
        print("PIPELINE INTERROMPIDO")
        print("=" * 80)

        print(
            f"Falha na etapa: {titulo}\n"
            f"Script: {nome_script}\n"
            f"Código de saída: "
            f"{resultado.returncode}"
        )

        raise SystemExit(
            resultado.returncode
        )

    print()
    print(f"OK: {titulo}")


def executar_auditoria() -> None:
    print()
    print("#" * 80)
    print(
        "AUDITORIA COMPLETA "
        "DE MEDIDAS POWER BI"
    )
    print("#" * 80)

    for titulo, script in (
        ETAPAS_AUDITORIA
    ):
        executar_script(
            titulo,
            script,
        )

    print()
    print("#" * 80)
    print(
        "AUDITORIA CONCLUÍDA "
        "COM SUCESSO"
    )
    print("#" * 80)

    print()
    print(
        "Resultado principal:\n"
        f"{RAIZ / 'saidas' / 'plano_limpeza_medidas.csv'}"
    )


def executar_teste_n1() -> None:
    executar_auditoria()

    executar_script(
        "Criar cópias de teste "
        "e remover lote N1",
        "remover_n1_completo.py",
    )


def executar_aplicacao_n1() -> None:
    executar_auditoria()

    executar_script(
        "Aplicar limpeza N1 "
        "definitiva",
        "aplicar_limpeza_n1.py",
    )


def executar_teste_n4() -> None:
    executar_auditoria()

    executar_script(
        "Selecionar lote N4 aprovado",
        "selecionar_n4_aprovado.py",
    )

    executar_script(
        "Criar cópias de teste "
        "e remover lote N4",
        "processar_n4_aprovado.py",
        "--teste",
    )


def executar_aplicacao_n4() -> None:
    executar_auditoria()

    executar_script(
        "Selecionar lote N4 aprovado",
        "selecionar_n4_aprovado.py",
    )

    executar_script(
        "Aplicar limpeza N4 definitiva",
        "processar_n4_aprovado.py",
        "--aplicar",
    )


def executar_teste_n2() -> None:
    executar_auditoria()

    executar_script(
        "Selecionar lote N2 aprovado",
        "selecionar_n2_aprovado.py",
    )

    executar_script(
        "Criar cópias de teste "
        "e remover lote N2",
        "processar_n2_aprovado.py",
        "--teste",
    )


def executar_aplicacao_n2() -> None:
    executar_auditoria()

    executar_script(
        "Selecionar lote N2 aprovado",
        "selecionar_n2_aprovado.py",
    )

    executar_script(
        "Aplicar limpeza N2 definitiva",
        "processar_n2_aprovado.py",
        "--aplicar",
    )


def executar_teste_n3() -> None:
    executar_auditoria()

    executar_script(
        "Gerar e congelar lote N3",
        "selecionar_n3_completo.py",
        "--gerar",
    )

    executar_script(
        "Criar cópias de teste "
        "e remover lote N3",
        "processar_n3_completo.py",
        "--teste",
    )


def executar_aplicacao_n3() -> None:
    executar_auditoria()

    executar_script(
        "Validar lote N3 testado",
        "selecionar_n3_completo.py",
        "--validar",
    )

    executar_script(
        "Aplicar limpeza N3 definitiva",
        "processar_n3_completo.py",
        "--aplicar",
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Executa auditoria e "
            "limpeza controlada de "
            "medidas Power BI."
        )
    )

    grupo = (
        parser
        .add_mutually_exclusive_group(
            required=True
        )
    )

    grupo.add_argument(
        "--auditar",
        action="store_true",
        help=(
            "Executa toda a auditoria "
            "sem alterar os modelos."
        ),
    )

    grupo.add_argument(
        "--teste-n1",
        action="store_true",
        help=(
            "Executa a auditoria e "
            "testa o lote N1."
        ),
    )

    grupo.add_argument(
        "--aplicar-n1",
        action="store_true",
        help=(
            "Executa a auditoria e "
            "aplica a limpeza N1."
        ),
    )

    grupo.add_argument(
        "--teste-n4",
        action="store_true",
        help=(
            "Executa a auditoria e "
            "testa o lote N4 aprovado."
        ),
    )

    grupo.add_argument(
        "--aplicar-n4",
        action="store_true",
        help=(
            "Executa a auditoria e "
            "aplica o lote N4 aprovado."
        ),
    )

    grupo.add_argument(
        "--teste-n2",
        action="store_true",
        help=(
            "Executa a auditoria e "
            "testa o lote N2 aprovado."
        ),
    )

    grupo.add_argument(
        "--aplicar-n2",
        action="store_true",
        help=(
            "Executa a auditoria e "
            "aplica o lote N2 aprovado."
        ),
    )

    grupo.add_argument(
        "--teste-n3",
        action="store_true",
        help=(
            "Executa a auditoria, "
            "congela todo o N3 atual "
            "e testa a remoção em cópias."
        ),
    )

    grupo.add_argument(
        "--aplicar-n3",
        action="store_true",
        help=(
            "Valida que o N3 continua "
            "igual ao lote testado e "
            "aplica a remoção com backup."
        ),
    )

    args = parser.parse_args()

    if args.auditar:
        executar_auditoria()

    elif args.teste_n1:
        executar_teste_n1()

    elif args.aplicar_n1:
        executar_aplicacao_n1()

    elif args.teste_n4:
        executar_teste_n4()

    elif args.aplicar_n4:
        executar_aplicacao_n4()

    elif args.teste_n2:
        executar_teste_n2()

    elif args.aplicar_n2:
        executar_aplicacao_n2()

    elif args.teste_n3:
        executar_teste_n3()

    elif args.aplicar_n3:
        executar_aplicacao_n3()


if __name__ == "__main__":
    main()