# Power BI Measure Cleanup

Ferramenta em Python para **auditoria, comparação e limpeza segura de medidas DAX** em projetos Power BI no formato **PBIP/TMDL**.

O projeto analisa dependências entre medidas, utilização em visuais e referências no modelo semântico antes de classificar possíveis remoções em diferentes níveis de risco.

As alterações são realizadas de forma controlada, utilizando **cópias de teste, backups, manifestos de recuperação, validações automáticas e reauditoria após cada etapa**.

---

## Resultados do projeto

A ferramenta foi utilizada em dois modelos Power BI reais durante um processo controlado de auditoria e limpeza.

| Modelo | Medidas antes | Medidas depois | Removidas | Redução |
|---|---:|---:|---:|---:|
| Modelo A | 597 | 331 | 266 | 44,6% |
| Modelo B | 577 | 225 | 352 | 61,0% |
| **Total** | **1.174** | **556** | **618** | **52,6%** |

O processo terminou com:

- N1 esgotado;
- N2 esgotado;
- N3 esgotado;
- apenas medidas N4 explicitamente protegidas permanecendo;
- validação final dos projetos originais no Power BI Desktop.

Nenhum modelo, dado empresarial ou regra de negócio interna utilizada durante o desenvolvimento é publicado neste repositório.

---

## Fluxo da solução

```mermaid
flowchart TD
    A[Projetos Power BI PBIP / TMDL] --> B[Comparar bibliotecas de medidas]
    B --> C[Mapear dependências]
    C --> D[Analisar uso nos relatórios]
    D --> E[Analisar referências no modelo semântico]
    E --> F[Consolidar auditoria]
    F --> G[Classificar N1 / N2 / N3 / N4]

    G --> H{Medida protegida?}

    H -->|Sim| I[Preservar]
    H -->|Não| J[Selecionar lote]

    J --> K[Criar cópias de teste]
    K --> L[Validar no Power BI Desktop]

    L --> M{Teste aprovado?}

    M -->|Não| N[Manter modelos originais]
    M -->|Sim| O[Criar backup e manifesto]

    O --> P[Aplicar remoção]
    P --> Q[Validar TMDL]
    Q --> R[Reauditar modelos]
    R --> G
```

---

## Principais funcionalidades

O projeto automatiza diversas etapas que normalmente exigiriam inspeção manual do modelo Power BI.

### Comparação de medidas

Compara duas bibliotecas de medidas e identifica:

- medidas idênticas;
- medidas com mesmo DAX e metadados diferentes;
- medidas com mesmo nome e DAX diferente;
- medidas existentes apenas em um dos modelos.

---

### Mapeamento de dependências

Analisa referências entre medidas DAX para identificar relações como:

```text
Medida A
    ↓
Medida B
    ↓
Medida C
```

Isso evita remover uma medida que ainda é necessária para outra medida ativa.

---

### Análise de uso no relatório

Os arquivos do projeto PBIP são analisados para identificar medidas utilizadas diretamente em:

- páginas;
- visuais;
- filtros;
- demais objetos do relatório.

---

### Análise do modelo semântico

Além dos visuais, o projeto verifica referências adicionais dentro do modelo semântico.

Uma medida só se torna uma candidata forte à remoção depois de passar pelas diferentes etapas da auditoria.

---

## Classificação de limpeza

As candidatas são separadas em níveis.

### N1 — menor risco

Medidas presentes nos dois modelos, sem utilização identificada e com implementação equivalente.

São as primeiras candidatas à limpeza.

---

### N2 — revisão entre modelos

Medidas presentes nos dois modelos que exigem uma análise adicional, por exemplo:

- DAX diferente;
- metadados diferentes;
- comportamento que precisa ser revisado antes da exclusão.

---

### N3 — remoção somente em um modelo

Medidas que podem continuar necessárias em um modelo, mas que ficaram sem utilização identificada no outro.

A remoção é realizada **somente no modelo classificado como candidato**.

---

### N4 — medida exclusiva

Medidas existentes em apenas um dos modelos e sem utilização identificada.

Essa categoria exige revisão antes da exclusão porque uma medida pode estar reservada para:

- desenvolvimento futuro;
- nova página do relatório;
- relatório externo;
- regra de negócio ainda não publicada.

---

## Proteção manual de medidas

Nem toda medida sem uso atual deve ser removida.

Para esses casos existe uma lista manual de proteção.

Arquivo local:

```text
config/medidas_protegidas.csv
```

Exemplo disponível no repositório:

```text
config/medidas_protegidas.example.csv
```

Exemplo:

```csv
medida;motivo
Medida Exemplo 1;Medida preservada para uso futuro
Medida Exemplo 2;Medida utilizada por relatório externo
Medida Exemplo 3;Medida mantida por decisão de negócio
```

Uma medida protegida é preservada mesmo que a auditoria a classifique como candidata à remoção.

---

## Segurança da alteração

O projeto não executa uma exclusão direta sem etapas intermediárias.

O fluxo implementado inclui:

1. auditoria completa;
2. análise de dependências;
3. identificação de uso;
4. classificação de risco;
5. seleção controlada do lote;
6. criação de cópias dos projetos;
7. remoção somente nas cópias;
8. validação manual no Power BI Desktop;
9. backup completo dos originais;
10. geração de manifesto de recuperação;
11. aplicação da remoção;
12. validação da quantidade de medidas;
13. validação dos arquivos TMDL;
14. rollback em caso de falha;
15. nova auditoria após a remoção.

---

## Estrutura do repositório

```text
.
├── config/
│   └── medidas_protegidas.example.csv
│
├── scripts/
│   ├── aplicar_limpeza_n1.py
│   ├── classificar_limpeza.py
│   ├── comparar_medidas.py
│   ├── consolidar_auditoria.py
│   ├── executar_pipeline.py
│   ├── mapear_dependencias.py
│   ├── mapear_uso_modelo_semantico.py
│   ├── mapear_uso_relatorio.py
│   ├── processar_n2_aprovado.py
│   ├── processar_n3_completo.py
│   ├── processar_n4_aprovado.py
│   ├── remover_n1_completo.py
│   ├── selecionar_n1_completo.py
│   ├── selecionar_n2_aprovado.py
│   ├── selecionar_n3_completo.py
│   └── selecionar_n4_aprovado.py
│
├── .gitignore
└── README.md
```

---

## Estrutura local esperada

Os modelos reais não fazem parte do repositório público.

Durante a utilização, a estrutura local pode conter:

```text
.
├── bi_abc/
├── bi_fat/
├── backups/
├── config/
├── saidas/
├── scripts/
├── teste_limpeza_n1_completo/
├── teste_limpeza_n2_aprovado/
├── teste_limpeza_n3_completo/
└── teste_limpeza_n4_aprovado/
```

Essas pastas operacionais são ignoradas pelo Git quando contêm informações internas.

---

## Formato Power BI utilizado

O projeto trabalha com modelos Power BI salvos como **PBIP**.

As definições das tabelas e medidas ficam disponíveis em arquivos TMDL, normalmente em:

```text
<Projeto>.SemanticModel/
└── definition/
    └── tables/
        ├── tabela_1.tmdl
        ├── tabela_2.tmdl
        └── ...
```

As medidas são extraídas diretamente desses arquivos.

---

## Executando a auditoria

Na raiz do projeto:

```powershell
python .\scripts\executar_pipeline.py --auditar
```

O pipeline executa etapas como:

```text
Comparar medidas
        ↓
Mapear dependências
        ↓
Mapear uso no relatório
        ↓
Mapear uso no modelo semântico
        ↓
Consolidar auditoria
        ↓
Classificar limpeza
```

Os resultados são gravados localmente na pasta:

```text
saidas/
```

---

## Testando uma limpeza

Antes de modificar os modelos originais, o pipeline pode gerar cópias específicas para teste.

### N1

```powershell
python .\scripts\executar_pipeline.py --teste-n1
```

### N2

```powershell
python .\scripts\executar_pipeline.py --teste-n2
```

### N3

```powershell
python .\scripts\executar_pipeline.py --teste-n3
```

### N4

```powershell
python .\scripts\executar_pipeline.py --teste-n4
```

Os modelos originais permanecem intactos durante essa etapa.

---

## Aplicando uma limpeza

Após validar as cópias no Power BI Desktop, a alteração pode ser aplicada.

### N1

```powershell
python .\scripts\executar_pipeline.py --aplicar-n1
```

### N2

```powershell
python .\scripts\executar_pipeline.py --aplicar-n2
```

### N3

```powershell
python .\scripts\executar_pipeline.py --aplicar-n3
```

### N4

```powershell
python .\scripts\executar_pipeline.py --aplicar-n4
```

Antes da alteração definitiva é criado um backup local.

---

## Backup e recuperação

As aplicações definitivas geram backups no formato:

```text
backups/
└── antes_limpeza_<nivel>_<timestamp>/
```

Também é criado um manifesto contendo informações sobre as medidas removidas e seus blocos TMDL originais.

Exemplo:

```text
manifesto_recuperacao_n4.json
```

Em caso de erro durante a aplicação, o processo possui mecanismo de restauração dos modelos originais.

---

## Escrita segura dos arquivos TMDL

As alterações são realizadas por meio de arquivo temporário e substituição controlada.

Fluxo simplificado:

```text
arquivo.tmdl
     ↓
arquivo.tmdl.tmp
     ↓
validação
     ↓
os.replace(...)
     ↓
arquivo.tmdl
```

Depois da alteração também é validado que os arquivos TMDL permaneçam em:

```text
UTF-8 sem BOM
```

Esse cuidado é importante para preservar a compatibilidade com o Power BI Desktop.

---

## Auditoria em cascata

Uma característica importante do processo é que a limpeza é iterativa.

Por exemplo:

```text
Medida A depende de B
Medida B depende de C
```

Inicialmente apenas `A` pode aparecer como não utilizada.

Depois da remoção de `A`, a medida `B` pode deixar de possuir dependentes e tornar-se uma nova candidata.

Após remover `B`, o mesmo pode ocorrer com `C`.

Por isso o fluxo é:

```text
Auditar
   ↓
Remover lote
   ↓
Reauditar
   ↓
Descobrir nova camada
   ↓
Repetir
```

Isso evita excluir toda uma cadeia de medidas apenas com base em uma análise inicial.

---

## Privacidade

Este repositório foi preparado para publicação sem os modelos utilizados durante o desenvolvimento.

O `.gitignore` exclui itens como:

```text
bi_abc/
bi_fat/
backups/
saidas/
teste_limpeza_*/
*.pbix
*.pbit
*.pbip
config/medidas_protegidas.csv
```

Portanto, o repositório contém somente a ferramenta e arquivos de exemplo.

Não são publicados:

- dados de negócio;
- modelos Power BI reais;
- arquivos PBIX;
- conexões;
- backups;
- resultados internos de auditoria;
- configurações reais de medidas protegidas.

---

## Objetivo

O projeto surgiu da necessidade de reduzir a complexidade de modelos Power BI que acumularam um grande número de medidas ao longo do tempo.

A proposta não é simplesmente localizar medidas aparentemente sem uso, mas criar um processo **auditável, iterativo e reversível** para realizar a limpeza com menor risco.

O resultado é um modelo mais enxuto e uma base mais organizada para evolução futura.