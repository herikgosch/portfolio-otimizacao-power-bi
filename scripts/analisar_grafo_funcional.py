from __future__ import annotations

import argparse
import csv
import importlib.util
import re
import unicodedata
from collections import Counter, defaultdict, deque
from pathlib import Path


RAIZ = Path(__file__).resolve().parents[1]
SAIDAS = RAIZ / "saidas"
RE_MEASURE = re.compile(
    r"""^\s*measure\s+(?:'((?:''|[^'])*)'|([^=]+?))\s*=\s*(.*)$""",
    re.IGNORECASE,
)
RE_REFERENCIA = re.compile(r"\[([^\[\]]+)\]")
PROPRIEDADES = (
    "formatString:", "displayFolder:", "lineageTag:", "description:",
    "isHidden:", "dataCategory:", "annotation ",
)


def nome_medida(match: re.Match[str]) -> str:
    return unicodedata.normalize(
        "NFC",
        (match.group(1) if match.group(1) is not None else match.group(2)).strip().replace("''", "'"),
    )


def normalizar_nome(nome: str) -> str:
    """Chave de comparação DAX sem alterar o nome original exibido."""
    return unicodedata.normalize("NFC", nome).strip().casefold()


def indexar_medidas(medidas: dict[str, dict]) -> dict[str, str]:
    indice: dict[str, str] = {}
    for nome in medidas:
        chave = normalizar_nome(nome)
        if chave in indice and indice[chave] != nome:
            raise ValueError(f"Nomes de medidas ambíguos após normalização: {indice[chave]!r} / {nome!r}")
        indice[chave] = nome
    return indice


def resolver_dependencias(medidas: dict[str, dict]) -> dict[str, set[str]]:
    """Resolve [Medida] e 'Tabela'[Medida] sem diferenciar caixa/Unicode."""
    indice = indexar_medidas(medidas)
    dependencias: dict[str, set[str]] = {}
    for nome, dados in medidas.items():
        refs = {
            indice[chave]
            for ref in RE_REFERENCIA.findall(dados["dax"])
            if (chave := normalizar_nome(ref)) in indice
        }
        refs.discard(nome)
        dependencias[nome] = refs
    return dependencias


def localizar_unica(pasta: Path, sufixo: str) -> Path:
    itens = [p for p in pasta.iterdir() if p.is_dir() and p.name.endswith(sufixo)]
    if len(itens) != 1:
        raise RuntimeError(f"Esperado exatamente 1 {sufixo} em {pasta}; encontrados: {len(itens)}")
    return itens[0]


def extrair_medidas(modelo: Path) -> tuple[dict[str, dict], list[tuple[Path, int, int, str]]]:
    medidas: dict[str, dict] = {}
    blocos: list[tuple[Path, int, int, str]] = []
    for arquivo in sorted((modelo / "definition" / "tables").glob("*.tmdl")):
        texto = arquivo.read_text(encoding="utf-8-sig", errors="replace")
        linhas = texto.splitlines(keepends=True)
        offsets: list[int] = []
        posicao = 0
        for linha in linhas:
            offsets.append(posicao)
            posicao += len(linha)

        inicio = []
        for indice, linha in enumerate(linhas):
            match = RE_MEASURE.match(linha)
            if match:
                inicio.append((indice, nome_medida(match), match.group(3)))

        for indice, (inicio_bloco, nome, primeira) in enumerate(inicio):
            fim_bloco = inicio[indice + 1][0] if indice + 1 < len(inicio) else len(linhas)
            fim_char = offsets[fim_bloco] if fim_bloco < len(offsets) else len(texto)
            blocos.append((arquivo, offsets[inicio_bloco], fim_char, nome))

            dax_linhas = [primeira.rstrip()] if primeira.strip() else []
            for linha in linhas[inicio_bloco + 1:fim_bloco]:
                if linha.strip().startswith(PROPRIEDADES):
                    break
                dax_linhas.append(linha.rstrip("\r\n"))
            medidas[nome] = {
                "tabela": arquivo.stem,
                "dax": "\n".join(dax_linhas).strip(),
            }
    return medidas, blocos


def em_bloco(blocos: list[tuple[Path, int, int, str]], arquivo: Path, posicao: int) -> bool:
    return any(p == arquivo and inicio <= posicao < fim for p, inicio, fim, _ in blocos)


def carregar_protegidas(nome_bi: str) -> set[str]:
    caminho = RAIZ / "scripts" / "classificar_limpeza_individual.py"
    spec = importlib.util.spec_from_file_location("classificador_individual", caminho)
    if spec is None or spec.loader is None:
        raise RuntimeError("Não foi possível carregar o classificador individual.")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return set(modulo.carregar_protegidas(nome_bi))


def ocorrencias_funcionais(
    medidas: dict[str, dict],
    modelo: Path,
    report: Path,
    blocos: list[tuple[Path, int, int, str]],
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Retorna evidências funcionais no Report e no SemanticModel.

    DAXQueries, cultures e TMDLScripts são excluídos intencionalmente: não são
    consumidores funcionais por si mesmos. Ocorrências dentro de qualquer bloco
    de medida também são excluídas, pois pertencem ao grafo de dependências.
    """
    evidencias = defaultdict(set)
    report_usos = defaultdict(set)
    padroes = {
        nome: re.compile(
            r"(?<![\w])" + re.escape(unicodedata.normalize("NFC", nome).strip()) + r"(?![\w]|(?:\s+\w))",
            re.IGNORECASE,
        )
        for nome in medidas
    }

    for arquivo in report.rglob("*"):
        if not arquivo.is_file() or arquivo.suffix.lower() not in {".json", ".pbir"}:
            continue
        try:
            texto = arquivo.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        relativo = str(arquivo.relative_to(report))
        texto = unicodedata.normalize("NFC", texto)
        for nome, padrao in padroes.items():
            if padrao.search(texto):
                caminho = f"Report/{relativo}"
                evidencias[nome].add(caminho)
                report_usos[nome].add(caminho)

    for arquivo in modelo.rglob("*"):
        if not arquivo.is_file() or arquivo.suffix.lower() not in {".tmdl", ".pbism"}:
            continue
        partes = {parte.lower() for parte in arquivo.parts}
        if "cultures" in partes or "tmdlscripts" in partes:
            continue
        try:
            texto = arquivo.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        relativo = str(arquivo.relative_to(modelo))
        texto = unicodedata.normalize("NFC", texto)
        for nome, padrao in padroes.items():
            for match in padrao.finditer(texto):
                if arquivo.suffix.lower() == ".tmdl" and em_bloco(blocos, arquivo, match.start()):
                    continue
                evidencias[nome].add(f"SemanticModel/{relativo}")
    return evidencias, report_usos


def componentes_mortos(mortas: set[str], dependencias: dict[str, set[str]]) -> dict[str, str]:
    adjacencias = defaultdict(set)
    for origem, destinos in dependencias.items():
        if origem not in mortas:
            continue
        for destino in destinos & mortas:
            adjacencias[origem].add(destino)
            adjacencias[destino].add(origem)

    resultado = {}
    visitadas = set()
    componentes = []
    for medida in sorted(mortas, key=str.casefold):
        if medida in visitadas:
            continue
        pilha = [medida]
        componente = set()
        while pilha:
            atual = pilha.pop()
            if atual in componente:
                continue
            componente.add(atual)
            visitadas.add(atual)
            pilha.extend(adjacencias[atual] - componente)
        componentes.append(componente)

    componentes.sort(key=lambda itens: (-len(itens), min(itens, key=str.casefold).casefold()))
    for indice, componente in enumerate(componentes, 1):
        nome = f"COMPONENTE_MORTO_{indice:02d}"
        for medida in componente:
            resultado[medida] = nome
    return resultado


def main() -> None:
    parser = argparse.ArgumentParser(description="Analisa alcançabilidade funcional de medidas.")
    parser.add_argument("--bi", required=True, help="Nome da pasta do BI.")
    args = parser.parse_args()

    pasta_bi = RAIZ / args.bi
    modelo = localizar_unica(pasta_bi, ".SemanticModel")
    report = localizar_unica(pasta_bi, ".Report")
    medidas, blocos = extrair_medidas(modelo)
    protegidas = carregar_protegidas(args.bi)
    evidencias, usos_report = ocorrencias_funcionais(medidas, modelo, report, blocos)

    dependencias = resolver_dependencias(medidas)
    dependentes = defaultdict(set)
    for origem, destinos in dependencias.items():
        for destino in destinos:
            dependentes[destino].add(origem)

    protegidas_normalizadas = {normalizar_nome(nome) for nome in protegidas}
    raizes = {nome for nome in medidas if evidencias[nome] or normalizar_nome(nome) in protegidas_normalizadas}
    distancia = {nome: 0 for nome in raizes}
    raizes_origem = {nome: {nome} for nome in raizes}
    fila = deque(raizes)
    while fila:
        atual = fila.popleft()
        for dependencia in dependencias[atual]:
            nova_distancia = distancia[atual] + 1
            mudou = False
            if dependencia not in distancia or nova_distancia < distancia[dependencia]:
                distancia[dependencia] = nova_distancia
                raizes_origem[dependencia] = set(raizes_origem[atual])
                mudou = True
            elif nova_distancia == distancia[dependencia]:
                antes = len(raizes_origem[dependencia])
                raizes_origem[dependencia].update(raizes_origem[atual])
                mudou = len(raizes_origem[dependencia]) != antes
            if mudou:
                fila.append(dependencia)

    aa_ticket = "AA TICKET CLIENTES"
    classificacao = {}
    for nome in medidas:
        if nome in raizes:
            classificacao[nome] = "RAIZ_FUNCIONAL"
        elif nome in distancia:
            classificacao[nome] = "DEPENDENCIA_FUNCIONAL"
        elif nome == aa_ticket:
            classificacao[nome] = "REVISAR"
        else:
            classificacao[nome] = "GRAFO_MORTO"

    mortas = {nome for nome, classe in classificacao.items() if classe == "GRAFO_MORTO"}
    componentes = componentes_mortos(mortas, dependencias)
    campos = [
        "tabela", "medida", "usada_diretamente_report", "referencia_funcional",
        "raiz_funcional", "dependentes_diretos", "dependencias_diretas",
        "alcancavel_de_raiz", "distancia_da_raiz", "raizes_que_alcancam_medida",
        "classificacao_grafo", "componente_morto", "evidencias_funcionais",
    ]
    linhas = []
    for nome in sorted(medidas, key=str.casefold):
        linhas.append({
            "tabela": medidas[nome]["tabela"],
            "medida": nome,
            "usada_diretamente_report": "SIM" if usos_report[nome] else "NAO",
            "referencia_funcional": "SIM" if evidencias[nome] else "NAO",
            "raiz_funcional": "SIM" if nome in raizes else "NAO",
            "dependentes_diretos": " | ".join(sorted(dependentes[nome], key=str.casefold)),
            "dependencias_diretas": " | ".join(sorted(dependencias[nome], key=str.casefold)),
            "alcancavel_de_raiz": "SIM" if nome in distancia else "NAO",
            "distancia_da_raiz": str(distancia[nome]) if nome in distancia else "",
            "raizes_que_alcancam_medida": " | ".join(sorted(raizes_origem.get(nome, set()), key=str.casefold)),
            "classificacao_grafo": classificacao[nome],
            "componente_morto": componentes.get(nome, ""),
            "evidencias_funcionais": " | ".join(sorted(evidencias[nome])),
        })

    SAIDAS.mkdir(exist_ok=True)
    destino_grafo = SAIDAS / f"grafo_funcional_{args.bi}.csv"
    destino_morto = SAIDAS / f"grafo_morto_{args.bi}.csv"
    for destino, conteudo in ((destino_grafo, linhas), (destino_morto, [l for l in linhas if l["classificacao_grafo"] == "GRAFO_MORTO"])):
        with destino.open("w", newline="", encoding="utf-8-sig") as arquivo:
            escritor = csv.DictWriter(arquivo, fieldnames=campos, delimiter=";")
            escritor.writeheader()
            escritor.writerows(conteudo)

    plano = SAIDAS / f"plano_limpeza_individual_{args.bi}.csv"
    legado_dependencia = set()
    if plano.exists():
        with plano.open("r", newline="", encoding="utf-8-sig") as arquivo:
            legado_dependencia = {linha["medida"] for linha in csv.DictReader(arquivo, delimiter=";") if linha.get("classificacao") == "MANTER_DEPENDENCIA"}

    contagem = Counter(classificacao.values())
    print(f"Total de medidas: {len(medidas)}")
    for classe in ("RAIZ_FUNCIONAL", "DEPENDENCIA_FUNCIONAL", "GRAFO_MORTO", "REVISAR"):
        print(f"{classe}: {contagem[classe]}")
    print(f"MANTER_DEPENDENCIA legado -> DEPENDENCIA_FUNCIONAL: {sum(classificacao.get(m) == 'DEPENDENCIA_FUNCIONAL' for m in legado_dependencia)}")
    print(f"MANTER_DEPENDENCIA legado -> GRAFO_MORTO: {sum(classificacao.get(m) == 'GRAFO_MORTO' for m in legado_dependencia)}")
    print(f"MANTER_DEPENDENCIA legado -> RAIZ_FUNCIONAL: {sum(classificacao.get(m) == 'RAIZ_FUNCIONAL' for m in legado_dependencia)}")
    print(f"MANTER_DEPENDENCIA legado -> REVISAR: {sum(classificacao.get(m) == 'REVISAR' for m in legado_dependencia)}")
    print("Componentes mortos:")
    for componente in sorted(set(componentes.values())):
        membros = [m for m, c in componentes.items() if c == componente]
        print(f"  {componente}: {len(membros)} medidas")
    print(f"Grafo completo: {destino_grafo}")
    print(f"Grafo morto: {destino_morto}")


if __name__ == "__main__":
    main()
