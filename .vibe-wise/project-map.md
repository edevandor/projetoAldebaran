# Project Map

## Purpose
Demonstração independente e local de um ETL para transformar relatórios comerciais hierárquicos em fatos consultáveis, com linhagem, verificações e painéis offline. A demonstração gera dados fictícios; ela não ingere dados empresariais reais.

## Requirements
- Preservar fonte, identificar arquivos e cargas, validar contexto e reconciliação antes de publicar fatos.
- Manter dados numéricos exatos (centavos e quantidade em escala de 10.000) e a linha de origem.
- Separar o histórico legado `.rel` do warehouse atual XLS por causa de diferenças de grão e confiança das datas.
- Reconhecer composições HVAC sem multiplicar linhas ou valores nas consultas.
- Produzir cinco painéis HTML offline a partir de uma extração validada.

## Components
- `src/mapaestvd_etl/demo.py`: gera as entradas sintéticas e orquestra a demonstração.
- `discovery.py`, `parser.py`, `pipeline.py`: localizam, interpretam, validam e carregam planilhas XLS atuais.
- `legacy.py`: gera, lê e verifica fontes sintéticas `.rel` em trilha separada.
- `db.py` e `sql/schema.sql`, `sql/views.sql`: inicializam/migram SQLite, controlam cargas/releases, armazenam fatos e definem consultas.
- `storage.py`: preserva originais e escreve Parquet e manifestos de execução.
- `hvac.py` e `sql/hvac_schema.sql`, `sql/hvac_views.sql`: catalogam composições e classificam itens e conjuntos HVAC.
- `contracts/mapaestvd.json`: descreve o layout, grão, precisão, qualidade e ciclo de vida da entrada XLS.
- `dashboard/pipelines/build.py`, `dashboard/src/`: extraem o snapshot, validam os dados do painel e produzem cinco HTMLs.
- `tests/`, `dashboard/tests/`: testes de Python e navegador.
- `.github/workflows/ci.yml`: CI no GitHub Actions para lint, testes, demonstração e validação de artefatos.

## Main Flow
```text
aldebaran demo [implementado]
  -> gera XLS + .rel + catálogo fictícios em data/ [implementado]
  -> parser atual -> staging Parquet -> normalização DuckDB -> SQLite [implementado]
  -> releases atuais -> fatos; carga .rel -> fato legado separado [implementado]
  -> catálogo HVAC + reconhecimento -> tabelas/views HVAC [implementado]
  -> extração SQLite somente leitura -> snapshot JSON -> cinco painéis HTML offline [implementado]
```

## Data and Trust Boundaries
- Entradas da demonstração em `data/` são sintéticas e protegidas por marcador; não são fontes empresariais.
- Warehouse em `data/warehouse/analytics.sqlite`, criado/modificado por `src/mapaestvd_etl/`; o exportador de dashboards abre-o somente para leitura.
- Originais, staging, normalizados, quarentena, manifestos e releases ficam sob `data/`; caminhos detalhados são definidos em `storage.py`.
- SQLite é o banco persistente. DuckDB transforma e consulta arquivos Parquet no pipeline; PyArrow escreve os Parquet.
- A aplicação de demonstração não requer serviço ou rede em execução; GitHub Actions é a integração externa de CI. Os painéis são descritos como offline.

## Build and Deployment
- Python >=3.11 e `uv`; dependências Python declaradas em `pyproject.toml` e travadas em `uv.lock`.
- `uv sync --locked`; `uv run --locked aldebaran demo` gera warehouse e painéis.
- Comandos CLI `mapaestvd-etl` para `load`, `verify`, `status`, `legacy-*` e `hvac-*` definidos em `src/mapaestvd_etl/cli.py`.
- Testes locais e dependências de navegador são documentados em `README.md`; CI usa Python 3.11/3.12 e Node 22.
- Sem deploy de aplicação identificado. A saída é uma release local em `dashboard/entregas/atual/`.

## Unknowns
- Razões históricas por trás de cada escolha ainda precisam ser reconstruídas pelo código, histórico Git e evidências dos testes; o README resume decisões, mas não explica cada linha.
- Relações completas entre tabelas, chaves, restrições, estados de carga e estratégia de publicação precisam ser estudadas em sequência.
- Parser, normalização, migrações, reconhecimento HVAC e validação do snapshot ainda não foram explicados ao aprendiz.
