# Guia de auditoria e limites de execução

## 1. Separar a demonstração da operação

O módulo `portfolio_demo` é independente: lê apenas seu cenário JSON fictício e imprime uma classificação. Não modifica modelos. Os testes da demonstração não certificam o conjunto de scripts operacionais, a sintaxe de DAX ou a compatibilidade com uma versão específica do Power BI.

## 2. Fluxos existentes

A estrutura histórica utiliza projetos PBIP em pastas locais com diretórios `.SemanticModel` e `.Report`. A definição de tabelas e medidas costuma estar em `.SemanticModel/definition/tables/`. Os modelos reais, suas configurações, saídas e backups não devem entrar no Git.

O orquestrador `scripts/executar_pipeline.py` oferece as opções históricas de auditoria em dois modelos e auditoria individual. Antes de executar, confira os caminhos, os requisitos do script e o destino das saídas. Use um ambiente separado e cópias autorizadas. Não coloque modelos corporativos no repositório público.

```powershell
# Consultar argumentos, sem rodar a auditoria
py -3.11 .\scripts\executar_pipeline.py --help

# Auditoria individual: substitua NOME_DA_PASTA por uma cópia local autorizada
py -3.11 .\scripts\executar_pipeline.py --auditar --bi NOME_DA_PASTA

# Grafo funcional: confira previamente o contrato e a proteção manual
py -3.11 .\scripts\analisar_grafo_funcional.py --bi NOME_DA_PASTA
```

A auditoria comparativa legada usa `--auditar` sem `--bi` e depende da organização local dos dois modelos esperados. Os argumentos `--teste-n1` a `--teste-n4` e `--aplicar-n1` a `--aplicar-n4` pertencem ao fluxo comparativo original; não são comandos genéricos para qualquer PBIP. Operações `--aplicar-*` podem modificar arquivos e não são usadas nesta demonstração. Os scripts especializados em PCP contêm premissas específicas e não constituem uma biblioteca genérica pronta para uso.

## 3. Controles recomendados

1. Inventariar medidas, tabelas, referências e consumidores internos/externos.
2. Definir raízes e medidas protegidas; tratar evidência incompleta como revisão.
3. Mapear cadeias e grupos de candidatos, sem remover automaticamente.
4. Selecionar um lote de baixo risco com aprovação explícita.
5. Criar cópias de teste e verificar referências, visuais e resultados no Power BI.
6. Registrar backup e manifesto antes de qualquer alteração do original.
7. Aplicar somente o lote aprovado, verificar integridade e reauditar.
8. Se necessário, restaurar a versão anterior e validar novamente.

A classificação histórica de limpeza em cascata deve ser reavaliada após cada lote. Resultados agregados de redução de quantidade de medidas não medem desempenho. Testes de consulta, refresh e consumo de recursos precisam ser conduzidos separadamente para comprovar ganhos.

## 4. Segurança e revisão de publicação

A nova demonstração não depende de sistemas reais. O acervo anterior inclui código especializado em objetos e regras de negócio. Revise os arquivos e o histórico antes de ampliar a divulgação. Não presuma que o `.gitignore` sanitiza arquivos já rastreados. Se algum conteúdo não puder ser divulgado, retire o repositório da exposição pública conforme autorização e prepare uma versão genérica separada ou uma estratégia de saneamento do histórico; excluir arquivos em um commit posterior não apaga versões anteriores, clones ou cópias. Nenhum script operacional existente precisa ser executado para validar a demonstração.
