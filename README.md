# Power BI Model Optimization | Auditoria e Otimização de Modelos Power BI

Ferramenta em Python para inventariar, comparar e auditar medidas DAX em projetos Power BI no formato PBIP/TMDL. A proposta é reduzir a complexidade de modelos semânticos por meio de uma análise de dependências, evidências de uso e revisão humana, com alterações controladas e possibilidade de recuperação.

**Tecnologias:** Power BI · DAX · PBIP · TMDL · PBIR · Python · GitHub Actions (demonstração sintética).

## Resultados históricos

Dois modelos reais passaram por um processo de limpeza controlada. Os resultados agregados abaixo já estavam documentados na versão anterior deste README; os modelos e relatórios de auditoria não acompanham o repositório.

![Comparativo histórico de quantidade de medidas antes e depois](docs/images/resultados-historicos.svg)

| Modelo | Antes | Depois | Removidas | Redução |
|---|---:|---:|---:|---:|
| A | 597 | 331 | 266 | 44,6% |
| B | 577 | 225 | 352 | 61,0% |
| **Total** | **1.174** | **556** | **618** | **52,6%** |

O registro histórico informa que os lotes N1, N2 e N3 foram esgotados, restando medidas N4 explicitamente protegidas, e que os projetos originais foram validados no Power BI Desktop. Esses resultados representam redução da quantidade de medidas, não um benchmark de tempo de atualização, memória ou velocidade de consultas. A documentação atual não constitui uma revalidação dos modelos reais.

## Problema

Modelos analíticos em evolução podem acumular medidas duplicadas, versões antigas e cadeias de cálculos que perderam seus consumidores. A ausência de uma medida em um visual não significa que ela possa ser excluída: outra medida, uma expressão do modelo, um filtro, uma formatação ou um relatório externo pode depender dela.

O trabalho distingue três questões: quais objetos existem, quais possuem evidências de uso e quais são alcançáveis a partir dos consumidores funcionais. Uma candidata à limpeza não é uma autorização automática para removê-la.

## Arquitetura de referência

```mermaid
flowchart TD
    A[PBIP: relatório e modelo semântico] --> B[Inventário TMDL e referências]
    B --> C[Comparação de medidas e dependências]
    C --> D[Raízes funcionais e proteções]
    D --> E[Grafo de alcançabilidade]
    E --> F[Classificação e revisão humana]
    F --> G[Cópias de teste]
    G --> H{Validação aprovada?}
    H -->|Não| I[Preservar originais]
    H -->|Sim| J[Backup e manifesto]
    J --> K[Aplicação controlada]
    K --> L[Validação e nova auditoria]
    L --> E
```

O diagrama sintetiza as etapas de trabalho documentadas, não implica que todos os scripts operacionais implementem exatamente o mesmo fluxo.

## Competências demonstradas

- Inventário e comparação de bibliotecas de medidas: nome, expressão DAX e metadados.
- Mapeamento de referências no relatório e no modelo semântico.
- Análise de dependências diretas, indiretas e componentes desconectados de raízes funcionais.
- Classificação de candidatos por nível de risco e proteção manual.
- Auditoria individual de modelos e análise estática de qualidade.
- Seleção de lotes, cópias de teste, backups, manifestos e reauditoria.
- Validação estrutural e avaliação de simplificações sem presumir equivalência semântica.

## Demonstração reproduzível — grafo funcional

A pasta `portfolio_demo/` contém um exemplo independente, inteiramente fictício e somente de leitura. Seu contrato JSON representa dependências já extraídas; não é um parser DAX e não utiliza arquivos corporativos. Ele demonstra por que uma cadeia sem raiz funcional pode ser candidata mesmo que seus membros referenciem uns aos outros.

```mermaid
flowchart LR
    A[Receita Dashboard] --> B[Receita Líquida]
    B --> C[Receita Bruta]
    B --> D[Desconto]
    E[Planejado: protegido] --> F[Meta Base]
    G[Legado A] <--> H[Legado B]
    I[Indicador Antigo]
    J[Revisão Externa]
    classDef live fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef dead fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d
    classDef hold fill:#fef3c7,stroke:#b45309,color:#78350f
    class A,B,C,D,E,F live
    class G,H,I dead
    class J hold
```

As setas apontam da medida consumidora para a sua dependência. O algoritmo percorre as referências a partir das raízes conhecidas e protege também as dependências de itens em revisão. Grupos mortos são candidatos analíticos, não lotes de exclusão autorizados.

| Classificação | Quantidade | Interpretação |
|---|---:|---|
| RAIZ_FUNCIONAL | 2 | Uso declarado ou proteção explícita |
| DEPENDENCIA_FUNCIONAL | 4 | Dependência direta ou transitiva de uma raiz |
| REVISAR | 1 | Uso externo incerto; preservar para análise |
| GRAFO_MORTO | 3 | Sem caminho a partir das raízes informadas |
| **Total** | **10** | Nenhum objeto excluído |

A demonstração identifica dois grupos candidatos, uma cadeia cíclica de duas medidas e uma medida isolada. Se uma referência não puder ser resolvida no contrato, o exemplo interrompe a classificação em vez de assumir que a medida está sem uso.

### Executar a demonstração

Python 3.11 ou 3.12; sem bibliotecas adicionais. No Windows, na raiz do repositório:

```powershell
py -3.11 -m portfolio_demo
py -3.11 -m unittest discover -s tests -v
```

Em outros ambientes, utilize `python` ou `python3` conforme a instalação. Os 14 testes cobrem alcance transitivo, proteção manual, revisão, ciclos, referências desconhecidas, ambiguidades e determinismo. O workflow executa somente a demonstração sintética e seus testes; não executa os scripts que alteram modelos reais.

## Fluxos operacionais existentes

A pasta `scripts/` preserva as ferramentas históricas e scripts específicos de auditoria, migração e limpeza. O fluxo de comparação N1–N4 e o fluxo de auditoria individual são distintos.

| Nível | Escopo histórico |
|---|---|
| N1 | Medidas equivalentes nos dois modelos, sem utilização identificada |
| N2 | Medidas comuns que requerem revisão adicional de DAX ou metadados |
| N3 | Candidata em um modelo, potencialmente necessária no outro |
| N4 | Medida exclusiva sem uso identificado; requer avaliação específica |

O arquivo de exemplo `config/medidas_protegidas.example.csv` ilustra a proteção manual. A lista efetiva é local e deve ser definida pelo responsável pelo modelo. A classificação por alcançabilidade complementa, mas não substitui, a avaliação de risco N1–N4.

Para consultar os comandos e condições de execução, veja [Guia de auditoria](docs/guia-auditoria.md). Os scripts históricos dependem de modelos e configurações locais que não são distribuídos. Não execute operações de aplicação em um modelo original sem revisar o código, usar uma cópia, validar no Power BI e aprovar o lote.

## Organização

```text
config/              exemplo de proteção manual
scripts/             ferramentas operacionais existentes
portfolio_demo/      exemplo independente com grafo sintético
tests/               testes da demonstração
.github/workflows/   CI da demonstração
docs/               guia e gráfico de resultados
```

## Limitações e confidencialidade

A detecção estática por padrões não equivale a um interpretador DAX completo nem comprova ausência de consumidores externos, equivalência de fórmulas ou desempenho. Referências dinâmicas, relatórios externos, RLS, grupos de cálculo, formatação condicional, filtros e configurações de modelo precisam ser avaliados conforme o caso. Validação de sintaxe e integridade estrutural não substitui a abertura e validação funcional no Power BI Desktop.

O exemplo novo utiliza somente dados fictícios. Os modelos reais, bases, credenciais, backups, saídas de auditoria e configurações locais não integram a demonstração. O acervo histórico inclui scripts especializados em modelos específicos, com nomes de objetos e decisões de negócio que exigem revisão de autorização para publicação. O `.gitignore` não remove arquivos já rastreados nem o conteúdo do histórico Git. A auditoria de confidencialidade do acervo existente não é concluída por esta atualização documental.
