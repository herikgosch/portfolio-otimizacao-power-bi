# Power BI Measure Cleanup

Projeto em Python para auditoria, comparação e limpeza segura de medidas DAX em projetos Power BI no formato PBIP/TMDL.

O objetivo é identificar medidas duplicadas, não utilizadas, exclusivas entre modelos e dependências entre medidas antes de realizar qualquer remoção.

## Funcionalidades

- comparação de bibliotecas de medidas entre dois modelos Power BI;
- identificação de DAX iguais e diferentes;
- análise de dependências entre medidas;
- identificação de uso nos relatórios;
- análise de referências adicionais no modelo semântico;
- classificação automática de candidatas à remoção;
- criação de lotes controlados de limpeza;
- geração de cópias de teste antes da alteração dos modelos originais;
- backup automático antes das remoções definitivas;
- geração de manifesto de recuperação;
- rollback em caso de falha;
- validação de arquivos TMDL após alteração.

## Estratégia de limpeza

As medidas são classificadas em níveis de risco.

### N1

Medidas existentes nos dois modelos, sem utilização identificada e com DAX equivalente.

São as candidatas de menor risco.

### N2

Medidas existentes nos dois modelos, mas que exigem revisão adicional por diferenças de DAX ou metadados.

### N3

Medidas existentes nos dois modelos, porém utilizadas apenas em um deles.

A remoção ocorre somente no modelo onde a medida não possui utilização identificada.

### N4

Medidas exclusivas de apenas um modelo e sem utilização identificada.

Essas medidas passam por revisão manual antes da remoção.

## Proteção manual

Medidas que não são utilizadas atualmente, mas precisam ser preservadas por decisão de negócio, podem ser adicionadas ao arquivo:

```text
config/medidas_protegidas.csv
```

Um exemplo está disponível em:

```text
config/medidas_protegidas.example.csv
```

O arquivo real de proteção não é versionado.

## Estrutura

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
│   └── ...
│
└── .gitignore
```

Os modelos reais, backups, arquivos PBIX/PBIP e resultados das auditorias são mantidos apenas localmente e não fazem parte do repositório público.

## Execução

A auditoria completa pode ser executada com:

```powershell
python .\scripts\executar_pipeline.py --auditar
```

O pipeline gera arquivos CSV de apoio para comparação, dependências, uso das medidas e plano de limpeza.

### Teste antes da remoção

Antes de qualquer alteração definitiva, o projeto permite criar cópias independentes dos modelos para validação no Power BI Desktop.

Exemplo:

```powershell
python .\scripts\executar_pipeline.py --teste-n3
```

Após validar os modelos de teste, a limpeza pode ser aplicada aos modelos originais:

```powershell
python .\scripts\executar_pipeline.py --aplicar-n3
```

O processo definitivo cria backup e manifesto de recuperação antes de alterar qualquer arquivo.

## Segurança

O projeto foi desenvolvido com foco em alterações controladas.

Entre as proteções implementadas estão:

- auditoria antes da remoção;
- lotes previamente selecionados;
- cópias de teste;
- backup completo;
- manifesto de recuperação;
- escrita transacional dos arquivos;
- rollback em caso de erro;
- validação da quantidade de medidas removidas;
- validação de arquivos TMDL em UTF-8 sem BOM;
- lista manual de medidas protegidas.

## Formato suportado

O projeto trabalha diretamente com arquivos TMDL presentes em projetos Power BI salvos no formato PBIP.

As medidas são identificadas em:

```text
.SemanticModel/definition/tables/*.tmdl
```

## Observação

Este repositório contém somente a ferramenta de auditoria e limpeza.

Modelos Power BI, dados, regras de negócio internas, backups e demais arquivos utilizados durante o desenvolvimento não são publicados.
