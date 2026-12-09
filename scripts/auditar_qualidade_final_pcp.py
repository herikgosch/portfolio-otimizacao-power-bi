"""Auditoria estática curada das 38 medidas; escreve somente em saidas.

As decisões semânticas abaixo resultam de leitura individual do DAX e PBIR.
Normalização lexical não é um provador geral de equivalência de DAX.
"""
from pathlib import Path
from collections import defaultdict, Counter
from itertools import combinations
import csv
import hashlib
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'bi_pcp'
OUT = ROOT / 'saidas'

def snapshot():
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for base in ('bi_pcp', 'bi_abc', 'bi_fat')
            for p in (ROOT/base).rglob('*') if p.is_file()}

def executable(code):
    # Protege strings e identificadores delimitados antes de retirar comentários.
    return re.sub(r'"(?:""|[^"])*"|\[(?:\]\]|[^\]])*\]|\x27(?:\x27\x27|[^\x27])*\x27|/\*.*?\*/|//[^\n]*|--[^\n]*',
                  lambda m: '' if m[0].startswith(('/*', '//', '--')) else m[0], code, flags=re.S)

def tokens(code, rename_vars=False):
    code = executable(code)
    ts = re.findall(r'"(?:""|[^"])*"|\[(?:\]\]|[^\]])*\]|\x27(?:\x27\x27|[^\x27])*\x27|[\w]+|[^\s]', code)
    variables = {}
    for i, t in enumerate(ts[:-1]):
        if t.casefold() == 'var': variables.setdefault(ts[i+1].casefold(), f'__var{len(variables)}')
    return tuple(t if t.startswith('"') else variables.get(t.casefold(), t.casefold()) if rename_vars else t.casefold() for t in ts)

# nome: família, motivo, recomendação. Todas as decisões são explícitas.
RULES = {
 'QTDPRODUTOS': ('demanda histórica', 'Alterna faturamento e pedidos pelo seletor Tipo; não é medida apenas de apresentação.', 'Manter a seleção FAT versus pedidos, inclusive o comportamento sem seleção única.'),
 'Qt estoque': ('estoque', 'Soma física de estoque consumida pela cobertura e pelos filtros.', 'Manter agregação; uma coluna sem SUM explícito não preserva todos os consumidores.'),
 'Meses Efetivos Venda 6M': ('demanda histórica', 'Conta meses válidos após corte de 10% da média; compartilha base com Qtd Venda Efetiva 6M, mas retorna contagem.', 'O CALCULATE([QTDPRODUTOS]) sem filtros dentro de ADDCOLUMNS pode ser omitido: a referência à medida já faz transição de contexto. Preservar janela e corte; não substituir pela soma.'),
 'Qtd Media Mensal 6M': ('demanda histórica', 'Divide quantidade efetiva por meses válidos; adiciona regra de média e divisão segura.', 'Manter DIVIDE e os dois denominadores/quantidades distintos.'),
 'Cobertura Estoque Meses': ('cobertura', 'Converte estoque em meses de demanda; usada inclusive em filtros.', 'Manter unidade em meses; não trocar diretamente pela cobertura em dias.'),
 'Qtd Venda Efetiva 6M': ('demanda histórica', 'Soma vendas de meses válidos; mesma base temporal da contagem, mas agregação final diferente.', 'Omitir futuramente o CALCULATE sem filtros de [QTDPRODUTOS] dentro de ADDCOLUMNS; preservar soma, corte e meses selecionados.'),
 'Rank Cor Produto': ('ranking', 'Compara cores elegíveis por faixa, média ajustada e cobertura exata; ignora OP para a comparação.', 'Manter desempates e elegibilidade. Revisar materialização dos indicadores por cor; ALL e REMOVEFILTERS têm função real, sem retirada automática.'),
 'Rank OP Necessidade': ('ranking', 'Ranqueia OPs selecionadas pela quantidade prevista; usa DENSE e descarta quantidades não positivas.', 'Avaliar tabela virtual com quantidade por OP reutilizada no FILTER e RANKX. CALCULATE([Qtd Prevista OP Final]) sem filtros é sintaticamente dispensável; manter ALLSELECTED e DENSE.'),
 'Rank Prioridade': ('ranking', 'Despacha três rankings conforme o nível produto/cor/OP; não é alias de um único ranking.', 'Manter o despacho por ISINSCOPE e BLANK no total.'),
 'Qtd Prevista OP Final': ('OP', 'Escolhe sequência 1 quando existente com quantidade positiva; caso contrário sequência 2, etapa 50.', 'Final é nomenclatura, não prova de versão antiga. Não substituir por MAX de Qtd OP MultiComponente: sequência e agregação diferem.'),
 'Consumo Unitario MP': ('necessidade MP', 'SELECTEDVALUE exige consumo único e retorna BLANK em ambiguidade; participa de multiplicações e estornos.', 'Manter medida escalar. Coluna direta ou SUM/MAX muda comportamento em múltiplos consumos; não há substituição segura existente.'),
 'Reserva Indevida OP E': ('saldo MP', 'Estorna consumo por OP em situação E, iterando OPs distintas.', 'Manter SUMX por OP e alteração de SITORP; revisar custo apenas com cardinalidade real.'),
 'Saldo MP Corrigido': ('saldo MP', 'Soma saldo e estorno e zera resíduo numérico; não bloqueia saldo originalmente BLANK.', 'Manter tolerância 0,000001. Versão Pool possui grão e política de BLANK diferentes.'),
 'Rank Prioridade Exibicao': ('exibição/status', 'Transforma ranking ausente em 999 nos níveis da matriz e mantém total BLANK; usada em valor, ordenação e filtro.', 'Manter wrapper: substituir por Rank Prioridade altera linhas sem rank, ordenação e filtro.'),
 'Rank Prioridade Produto': ('ranking', 'Compara produtos elegíveis por faixa, média bonificada e cobertura; não equivale ao ranking de cores.', 'Manter regra e desempates; revisar avaliações repetidas da cobertura e médias dentro dos FILTERs, sem presumir que ALL é redundante.'),
 'Fora de Linha Produto': ('produto/cor', 'Retorna Sim somente se todas as cores do produto estiverem fora de linha; afeta elegibilidade.', 'Manter agregação de status por todas as cores; SELECTEDVALUE simples de coluna não é equivalente.'),
 'Cobertura Estoque Dias': ('cobertura', 'Repete exatamente o quociente da cobertura em meses e multiplica por 30; unidade diferente impede duplicata.', 'Reutilizar [Cobertura Estoque Meses] * 30, preservando formato próprio; não substituir diretamente no visual sem multiplicação.'),
 'Suspenso Produto': ('produto/cor', 'Retorna Sim quando todas as cores estão suspensas; alimenta bônus de prioridade.', 'Manter agregação por cores; difere de Fora de Linha Produto na coluna e finalidade.'),
 'Faixa Cobertura Prioridade': ('prioridade', 'Classifica cobertura em 1/2/3/4 e BLANK em 9; é regra de ordenação funcional.', 'Manter limites 30/60/90 e sentinela 9; SWITCH não é apenas apresentação.'),
 'Media Prioridade Produto': ('prioridade', 'Aplica bônus de 20% quando todas as cores do produto estão suspensas.', 'Manter semântica de suspensão agregada; versão Cor usa outro contexto e não a substitui.'),
 'Media Prioridade Cor': ('prioridade', 'Aplica bônus por status da cor e remove filtro de OP da média.', 'Manter remoção de NUMORP e SELECTEDVALUE do status; não substituir pela prioridade do produto.'),
 'Saldo MP Senior': ('saldo MP', 'Agrega SALDO1 sob contexto corrente; base das correções.', 'Manter soma base.'),
 'Saldo MP Ok Exibicao': ('exibição/status', 'Oculta saldo no nível OP e mantém saldo corrigido nos demais níveis.', 'Manter wrapper: trocar pelo saldo base passa a exibir valores em OP e muda BLANK.'),
 'Reserva Indevida OP E MP': ('saldo MP', 'Captura conjunto de pools e amplia contexto de produto/cor/OP mantendo os pools atuais.', 'Manter: conjunto multipool difere da seleção única da versão Pool; não retirar TREATAS/REMOVEFILTERS sem validar contexto.'),
 'MP Necessaria OP': ('necessidade MP', 'Multiplica quantidade baseada em sequência por consumo único, com guardas positivas.', 'Manter: MP Necessaria Componente OP usa MAX e exige escopo OP; não são versões equivalentes.'),
 'Liberar OP Final': ('liberação', 'Exige OP única e converte resultado ausente de atendimento em zero.', 'Manter wrapper: substituir pela medida interna muda BLANK para zero e pode mudar liberação exibida.'),
 'Saldo MP Corrigido Pool': ('saldo MP', 'Corrige saldo de pool único, mas preserva BLANK quando saldo original é ausente.', 'Manter: política de BLANK e seleção de componente/cor diferem da versão sem Pool.'),
 'Saldo MP Senior Pool': ('saldo MP', 'Aplica componente e derivação explicitamente ao saldo, com guardas de seleção única.', 'Reutilizar [Saldo MP Senior] no lugar de SUM(f_saldo_MP[SALDO1]) dentro do CALCULATE, mantendo filtros e guardas; não eliminar wrapper.'),
 'Reserva Indevida OP E Pool': ('saldo MP', 'Estorna pool único e remove também QTDPRV_OP; exige componente e derivação únicos.', 'Manter filtros: versão MP usa conjunto de pools e não remove QTDPRV_OP, logo não é intercambiável.'),
 'Qtd OP MultiComponente': ('OP', 'Usa MAX por OP, ignora SEQCMP, fixa etapa 50 e oculta fora do escopo OP.', 'Manter: Qtd Prevista OP Final usa SUM e seleção de sequência; diferença real nos totais e componentes.'),
 'MP Necessaria Componente OP': ('necessidade MP', 'Calcula necessidade com quantidade MAX por OP e consumo único positivo.', 'Manter grão componente/OP; não substituir por necessidade baseada em sequência.'),
 'Atende Acumulado Todos Componentes OP': ('liberação', 'Verifica todos os pools de componentes da OP contra necessidade acumulada; retorna indicador 0/1.', 'Manter regra de todos os componentes; revisar custo de acumulados/rankings recalculados por pool. Sim/Não de um componente não equivale a este indicador.'),
 'Status Liberacao Final': ('exibição/status', 'Converte indicador em Liberar/Não Liberar por nível; duas ramificações cor/produto repetem a mesma expressão; alimenta valor e cores.', 'Unificar os ramos cor/produto em ISINSCOPE(cor) || ISINSCOPE(produto), após ramo OP. Preservar textos, total BLANK e formatação condicional; medida numérica não substitui o texto diretamente.'),
 'Saldo MP Corrigido Total Pools': ('saldo MP', 'Soma saldo corrigido uma vez por componente/derivação, evitando duplicação por OP.', 'Manter iteração de pools. CALCULATE sem filtros sobre referência de medida dentro de SUMX pode ser omitido sem perder transição de contexto.'),
 'MP Acumulada Componente OP': ('necessidade MP', 'Parecida com MP Acumulada Pool Prioridade, mas não remove cor/OP do rank de produto e não fixa CODETG=50 na BaseOPs.', 'Revisão manual: comparar acumulados por produto/cor/OP, etapa e filtros antes de qualquer migração. Não substituir automaticamente pela versão Pool; ambas permanecem funcionais.'),
 'Atende Acumulado Componente OP': ('liberação', 'Converte comparação de saldo contra acumulado do componente em Sim/Não, mantendo acumulado ausente como BLANK.', 'Manter: não equivale à validação 0/1 de todos os componentes; depende do acumulado a revisar manualmente.'),
 'MP Acumulada Pool Prioridade': ('necessidade MP', 'Acumula OPs concorrentes de um pool por prioridade produto/cor/OP, com desempates técnicos e etapa 50.', 'Manter diferenças de contexto e etapa frente ao acumulado Componente OP; revisar custo dos três rankings por linha virtual e dos REMOVEFILTERS com cardinalidade real.'),
 'Tem OP Liberar': ('liberação', 'Retorna liberação na OP e existência de alguma OP liberável em cor/produto.', 'Manter agregação hierárquica MAXX; não é wrapper redundante de Liberar OP Final. Revisar custo da cadeia de acumulados por OP.'),
}

SIMPLIFY = {'Meses Efetivos Venda 6M', 'Qtd Venda Efetiva 6M', 'Rank OP Necessidade', 'Cobertura Estoque Dias', 'Saldo MP Senior Pool', 'Status Liberacao Final', 'Saldo MP Corrigido Total Pools'}
PRESENTATION = {'Rank Prioridade Exibicao', 'Saldo MP Ok Exibicao'}
EXPENSIVE = {'Rank Cor Produto', 'Rank Prioridade Produto', 'Rank OP Necessidade', 'MP Acumulada Componente OP', 'MP Acumulada Pool Prioridade', 'Atende Acumulado Todos Componentes OP', 'Tem OP Liberar'}
WRAPPERS = {'Rank Prioridade', 'Rank Prioridade Exibicao', 'Saldo MP Ok Exibicao', 'Liberar OP Final', 'Reserva Indevida OP E MP', 'Reserva Indevida OP E Pool', 'Saldo MP Senior Pool', 'Consumo Unitario MP', 'Qtd OP MultiComponente', 'Tem OP Liberar', 'Status Liberacao Final'}
RELATED = [
 ('Meses Efetivos Venda 6M', 'Qtd Venda Efetiva 6M'), ('Cobertura Estoque Meses', 'Cobertura Estoque Dias'),
 ('Rank Cor Produto', 'Rank Prioridade Produto'), ('Qtd Prevista OP Final', 'Qtd OP MultiComponente'),
 ('Fora de Linha Produto', 'Suspenso Produto'), ('Media Prioridade Produto', 'Media Prioridade Cor'),
 ('Saldo MP Senior', 'Saldo MP Senior Pool'), ('Saldo MP Corrigido', 'Saldo MP Corrigido Pool'),
 ('Reserva Indevida OP E MP', 'Reserva Indevida OP E Pool'), ('MP Necessaria OP', 'MP Necessaria Componente OP'),
 ('MP Acumulada Componente OP', 'MP Acumulada Pool Prioridade'),
 ('Atende Acumulado Componente OP', 'Atende Acumulado Todos Componentes OP'),
 ('Rank Prioridade', 'Rank Prioridade Exibicao'), ('Saldo MP Corrigido', 'Saldo MP Ok Exibicao'),
 ('Liberar OP Final', 'Tem OP Liberar'), ('Liberar OP Final', 'Status Liberacao Final'),
 ('Saldo MP Corrigido Pool', 'Saldo MP Corrigido Total Pools'),
]

def main():
    before = snapshot()
    model = next(BASE.glob('*.SemanticModel'))
    report = next(BASE.glob('*.Report'))
    measures = {}
    for p in (model/'definition/tables').glob('*.tmdl'):
        s = p.read_text(encoding='utf-8-sig')
        for m in re.finditer(r'^\tmeasure (.+?) =([^\n]*)(.*?)(?=^\t(?:measure |column |partition )|\Z)', s, re.M | re.S):
            name = m[1].strip().strip("'").replace("''", "'")
            raw = m[2]+m[3]
            dax = re.split(r'^\t\t\S', raw, maxsplit=1, flags=re.M)[0].strip()
            folder = re.search(r'^\t\tdisplayFolder: (.*)$', raw, re.M)
            assert name not in measures
            measures[name] = dict(tabela=p.stem, medida=name, dax=dax,
                                  display_folder=folder[1] if folder else '')
    assert len(measures) == 38 and set(measures) == set(RULES), 'Inventário mudou: renovar revisão curada.'
    keys = {n.casefold(): n for n in measures}
    deps = {}
    for n, row in measures.items():
        refs = re.findall(r'\[([^\]]+)\]', executable(row['dax']))
        deps[n] = {keys[r.casefold()] for r in refs if r.casefold() in keys}
    direct = defaultdict(set)
    missing = set()
    def walk(x, path='$'):
        if isinstance(x, dict):
            if isinstance(x.get('Measure'), dict):
                yield x['Measure'], path
            for k, v in x.items(): yield from walk(v, path+'.'+k)
        elif isinstance(x, list):
            for i, v in enumerate(x): yield from walk(v, path+f'[{i}]')
    for p in report.rglob('*.json'):
        obj = json.loads(p.read_text(encoding='utf-8-sig'))
        page = ''
        if p.name == 'visual.json':
            pg = p.parents[2]
            page = json.loads((pg/'page.json').read_text(encoding='utf-8-sig')).get('displayName', pg.name)
        for ref, path in walk(obj):
            name = ref.get('Property', '')
            entity = ref.get('Expression', {}).get('SourceRef', {}).get('Entity', '')
            location = f'{page}; {p.relative_to(BASE)}; tipo={obj.get("visual", {}).get("visualType", "metadados")}; propriedade={path}'
            if name.casefold() in keys and entity.casefold() == measures[keys[name.casefold()]]['tabela'].casefold():
                direct[keys[name.casefold()]].add(location)
            elif entity == 'Medidas': missing.add((name, location))
    consumers = defaultdict(set)
    for n, ds in deps.items():
        for d in ds: consumers[d].add(n)
    def paths_to_report(n, seen=()):
        if n in seen: return []
        result = [f'{" -> ".join(seen+(n,))}; Report: {loc}' for loc in sorted(direct[n])]
        for c in sorted(consumers[n]): result += paths_to_report(c, seen+(n,))
        return result
    similar = defaultdict(set)
    for a, b in RELATED:
        similar[a].add(b); similar[b].add(a)
    identical, equivalent = [], []
    # Todos os 703 pares passam pela comparação lexical e por renomeação de VAR.
    # Demais equivalências e semelhanças são avaliadas pela revisão curada acima.
    for a, b in combinations(measures, 2):
        if tokens(measures[a]['dax']) == tokens(measures[b]['dax']): identical.append((a,b))
        elif tokens(measures[a]['dax'], True) == tokens(measures[b]['dax'], True): equivalent.append((a,b))
    assert not identical and not equivalent, 'Nova duplicidade exige decisão curada.'
    # Verificação de lógica legada em expressões ativas (metadados/GUIDs excluídos).
    legacy = re.compile(r'ABC|\bAA\b|SAMEPERIODLASTYEAR|PARALLELPERIOD', re.I)
    assert not any(legacy.search(executable(r['dax'])) for r in measures.values())
    rows = []
    for n, row in sorted(measures.items(), key=lambda x:x[0].casefold()):
        family, reason, recommendation = RULES[n]
        classification = ('REVISAR_MANUAL' if n == 'MP Acumulada Componente OP' else
                          'SIMPLIFICAR' if n in SIMPLIFY else 'MANTER_APRESENTACAO' if n in PRESENTATION else 'MANTER_FUNCIONAL')
        usage = [f'DIRETO: {loc}' for loc in sorted(direct[n])]
        usage += [f'CONSUMIDOR DAX: [{c}]' for c in sorted(consumers[n])]
        if not direct[n]:
            chains = paths_to_report(n)
            assert chains, n
            # Uma cadeia completa por raiz; referências diretas de cada consumidor estão nas respectivas linhas.
            grouped = {}
            for chain in chains: grouped.setdefault(chain.split('; Report:')[0], chain)
            usage += ['INDIRETO: '+chain for chain in grouped.values()]
        wrapper = ('WRAPPER_SIMPLIFICAVEL' if n in {'Status Liberacao Final', 'Saldo MP Senior Pool'} else 'WRAPPER_NECESSARIO' if n in WRAPPERS else 'NAO_SE_APLICA')
        row.update(familia_funcional=family, usada_em=' | '.join(usage),
                   medida_relacionada=' | '.join(sorted(similar[n] | deps[n])),
                   tipo_semelhanca='DAX_SEMELHANTE: '+' | '.join(sorted(similar[n])) if similar[n] else 'SEM_DUPLICIDADE_IDENTIFICADA',
                   wrapper=wrapper, abc_aa_residual='NAO',
                   performance='REVISAR_PERFORMANCE' if n in EXPENSIVE else 'POTENCIAL_SIMPLIFICACAO' if n in SIMPLIFY else 'OK',
                   classificacao_final=classification, motivo=reason, recomendacao=recommendation)
        rows.append(row)
    fields = ['tabela','medida','dax','display_folder','familia_funcional','usada_em','medida_relacionada','tipo_semelhanca','wrapper','abc_aa_residual','performance','classificacao_final','motivo','recomendacao']
    OUT.mkdir(exist_ok=True)
    target = OUT/'revisao_final_38_medidas_bi_pcp.csv'
    with target.open('w', encoding='utf-8-sig', newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,delimiter=';'); w.writeheader(); w.writerows(rows)
    with target.open(encoding='utf-8-sig',newline='') as f:
        reread=list(csv.DictReader(f,delimiter=';'))
    assert len(reread)==38 and all(r['dax'] == measures[r['medida']]['dax'] for r in reread)
    categories=['MANTER_FUNCIONAL','MANTER_APRESENTACAO','SIMPLIFICAR','SUBSTITUIR_E_REMOVER','DUPLICATA_FUNCIONAL','RESIDUO_ABC_AA','REVISAR_MANUAL']
    counts=Counter(r['classificacao_final'] for r in rows)
    lines=['Total analisado: 38']+[f'{c}: {counts[c]}' for c in categories]
    lines += ['', 'Quantidade por família funcional:']+[f'{k}: {v}' for k,v in sorted(Counter(r['familia_funcional'] for r in rows).items())]
    for c in ['DUPLICATA_FUNCIONAL','SUBSTITUIR_E_REMOVER','RESIDUO_ABC_AA','SIMPLIFICAR','REVISAR_MANUAL']:
        lines += ['',c+':']
        selected=[r for r in rows if r['classificacao_final']==c]
        lines += [f'- {r["medida"]}: {r["motivo"]} {r["recomendacao"]}' for r in selected] or ['(nenhuma)']
    lines += ['',f'Comparação: 703 pares; DAX_IDÊNTICO: {len(identical)}; DAX_EQUIVALENTE confirmado: {len(equivalent)}.',
              'Equivalência geral não é decidida pela normalização; diferenças de contexto, unidade, BLANK, etapa e grão foram revisadas individualmente.',
              'Nenhum wrapper redundante confirmado; nenhuma substituição direta segura por coluna/medida existente.',
              'Final aparece em Qtd Prevista OP Final, Liberar OP Final e Status Liberacao Final; nenhuma versão atual equivalente existente foi identificada.',
              'Apresentação: Rank Prioridade Exibicao e Saldo MP Ok Exibicao mantidas; Status Liberacao Final simplificável, preservando apresentação.',
              'SELECTEDVALUE de Consumo Unitario MP, SWITCH de Faixa Cobertura Prioridade e status de suspensão/fora de linha são regras funcionais.',
              'ABC/AA: nenhuma expressão ou cadeia das 38 medidas usa classificação ABC ou período AA. Janela móvel 6M e rankings PCP não são curva ABC.',
              'Colunas calculadas ativas de OP/produto consultadas: concatenações de chaves e RELATED de cadastro, sem classificação ABC/AA; fontes M também inspecionadas.',
              'Conclusões limitadas ao código ativo do PBIP; não foram executadas consultas nem auditados os dados de arquivos/fontes externos.',
              'Performance: avaliação estática, sem benchmarks; OK não significa custo medido. CALCULATE sobre medida sem filtros é dispensável sintaticamente, mas não se promete ganho de execução.',
              '', 'Achado separado no Report (não torna as 38 medidas RESIDUO_ABC_AA):']
    for n, loc in sorted(missing): lines.append(f'- Referência a medida ausente [{n}]: {loc}')
    lines += ['', 'Nenhum arquivo de bi_pcp, bi_abc ou bi_fat foi alterado pela auditoria.']
    assert before == snapshot(), 'Arquivo protegido alterado durante a auditoria.'
    (OUT/'revisao_final_38_medidas_bi_pcp_resumo.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8-sig')
    print('\n'.join(lines))
    print(f'\nCSV: {target}')

if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
