# Aldebaran

[![CI](https://github.com/edevandor/projetoAldebaran/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/edevandor/projetoAldebaran/actions/workflows/ci.yml)

O Aldebaran nasceu para transformar relatórios comerciais de um ERP em uma base consultável, mesmo sem acesso direto ao banco de origem. O projeto combina leitura de relatórios hierárquicos, validação, rastreabilidade e análise local para transformar arquivos feitos para impressão em dados utilizáveis.

Este repositório apresenta uma **demonstração independente com dados fictícios**, gerados pelo próprio projeto. A história e os desafios descritos abaixo se referem ao desenvolvimento original; as instruções de execução e as capacidades reproduzíveis correspondem à edição de demonstração atual.

## De onde surgiu

O histórico comercial existia, mas estava disperso em dois sistemas e em relatórios que não eram tabelas prontas para análise. O sistema mais recente exportava um mapa de vendas em planilha com cabeçalhos, responsáveis, artigos, linhas de venda e subtotais misturados. O sistema anterior, que cobria de 2002 a 2022, fornecia relatórios textuais de largura fixa. Ao todo, o caso original envolvia aproximadamente 25 anos de histórico e mais de um milhão de linhas no legado.

Sem uma réplica ou acesso direto ao banco, a alternativa era trabalhar com os relatórios disponíveis. A cada semana, a equipe de TI extraía e preparava manualmente um recorte de vendas. Consolidar períodos longos exigia trabalho repetitivo e dificultava perguntas sobre sazonalidade, produtos e evolução comercial.

O objetivo passou a ser preservar as fontes, recuperar o contexto das linhas e criar uma base cuja origem pudesse ser acompanhada. A demonstração atual inclui uma trilha sintética de relatórios legados `.rel`, além do mapa XLS: ela exercita a leitura de largura fixa e a distinção entre vendas analíticas, vendas agregadas e compras sem usar arquivos reais.

## Escolhas e evolução

A primeira abordagem utilizou uma máquina de estados para percorrer o relatório hierárquico. Em vez de tratar toda linha como registro, ela reconhecia cabeçalhos e herdava o responsável e a categoria até encontrar o próximo contexto. O grão da análise passou a ser o **item do documento**, não a nota inteira: uma venda com três produtos pode produzir três linhas.

O projeto original também explorou relatórios legados `.rel` e a reconstrução de datas a partir da sequência de controle interno quando a data impressa era ambígua. Essa reconstrução era apresentada como inferência, não como leitura direta. Em outro caso, datas ausentes associadas a uma migração de servidor foram preservadas e sinalizadas, evitando que registros fossem descartados silenciosamente.

Na evolução representada por esta demonstração, o mapa trimestral **XLS** alimenta o warehouse operacional e os painéis; vendas analíticas legadas `.rel` são armazenadas em fatos isolados e aparecem na view histórica para consulta. Vendas agregadas e compras são reconhecidas e auditadas, mas não entram na receita de vendas. Todos esses arquivos são gerados localmente com conteúdo fictício.

As decisões que orientam a versão atual são:

- **Fonte preservada e linhagem:** cada arquivo é identificado por SHA-256; a carga registra sua execução, a versão publicada e a linha de origem.
- **Contexto antes de agregação:** responsável e artigo são associados aos itens a partir da estrutura do relatório. Linhas desconhecidas e datas fora do trimestre previsto impedem a publicação daquela carga.
- **Precisão numérica:** valores monetários são armazenados em centavos e quantidades têm escala de 10.000; valores negativos são preservados para representar devoluções.
- **Revisão de períodos:** a carga mantém registros de execução e releases por partição. Uma revisão de período tem tratamento explícito, evitando uma substituição silenciosa.
- **Verificação antes de apresentar:** o warehouse e os Parquet são verificados, e o exportador compara os dados analíticos do banco local com uma referência sintética reconstruída.
- **Equipamentos e componentes:** um catálogo fictício permite reconhecer conjuntos por documento e movimento, com verificação das quantidades e valores tratados no domínio HVAC.

## Arquitetura da demonstração

```text
Geradores sintéticos ──► quatro XLS + três relatórios .rel + catálogo fictício
                              │
                              ▼
                   leitura e validação por contrato
                              │
                              ▼
       originais preservados + Parquet/warehouse atual + fatos legados isolados
                              │
                              ▼
         catálogo e reconhecimento de equipamentos e componentes
                              │
                              ▼
       validação da extração ──► snapshot JSON ──► cinco painéis HTML
```

O gerador define um cenário determinístico para 2031, com quatro modelos fictícios, três marcas de exemplo, um responsável fictício, vendas em dias variados e devoluções de aparelhos completos. As quantidades, os valores e o número de documentos por dia variam com uma semente fixa; domingos e alguns fechamentos simulados não têm movimento. Ele não usa amostras ou transformações de dados empresariais. Os identificadores de nota distribuídos nos painéis são sorteados novamente em cada exportação e mantêm a contagem de notas distintas dentro da entrega.

O banco de demonstração é criado em `data/warehouse/analytics.sqlite` a partir das planilhas geradas pela própria cópia. O exportador lê esse banco interno e o compara com uma referência sintética reconstruída. A comparação cobre os dados extraídos para os painéis, não todas as tabelas e colunas do SQLite; ela não constitui auditoria integral de um banco distribuído separadamente.

Nos painéis, dias sem linhas de venda na extração são apresentados como zero, conforme a convenção do relatório, inclusive em domingos e feriados. Essa leitura depende de a extração conter todas as operações do período; a conciliação não certifica essa completude. As datas de processamento da origem exibidas na exportação são fixadas em 03/12/2026 como metadados sintéticos, não representam a hora real da carga. A data de geração da entrega continua indicando a exportação efetiva.

## Executar

Requisitos: Python 3.11 ou superior e [uv](https://docs.astral.sh/uv/). Na raiz do projeto:

```bash
uv sync --locked
uv run --locked aldebaran demo
```

O comando gera as entradas XLS e `.rel`, carrega e verifica os fatos atuais e legados, processa o catálogo e cria cinco painéis. Se `data/` já existir sem o marcador da demonstração, a execução é interrompida. Fontes e catálogo já existentes são conferidos antes de serem reutilizados. Este fluxo foi preparado para dados fictícios.

Abra `dashboard/entregas/atual/dashboards/01-executivo.html` no navegador. Os outros HTMLs da mesma pasta apresentam perspectivas de controle, finanças, movimentação de equipamentos e tempo. Cada painel inclui os dados necessários e funciona sem rede.

Para examinar o estado e as verificações após a demonstração:

```bash
uv run --locked mapaestvd-etl status
uv run --locked mapaestvd-etl verify
uv run --locked mapaestvd-etl hvac-verify
uv run --locked mapaestvd-etl legacy-verify
```

Para recarregar ou consultar a validação do conjunto sintético legado:

```bash
uv run --locked mapaestvd-etl legacy-load
uv run --locked mapaestvd-etl legacy-verify
```

Os detalhes analíticos de vendas ficam em `fato_item_legado` e `vw_itens_legado`. A view `vw_historico_comercial` reúne vendas atuais e legadas com sistema de origem e confiança da data; por exemplo, `SELECT sistemaOrigem, MIN(dataEmissao), MAX(dataEmissao), COUNT(*) FROM vw_historico_comercial GROUP BY 1`. A camada HVAC e os cinco painéis operacionais permanecem ligados apenas à view atual, evitando aplicar o catálogo de equipamentos de 2031 ao histórico legado.

A entrega também contém um ZIP com os cinco painéis em `dashboard/entregas/atual/cinco-dashboards.zip`. O arquivo `dashboard/build/current.json` aponta para a release atual com caminho relativo.

## Estrutura

| Caminho | Papel |
| --- | --- |
| `src/mapaestvd_etl/` | Geradores, leitura XLS/REL, cargas atuais e legadas, verificações e catálogo HVAC |
| `contracts/mapaestvd.json` | Contrato da entrada e políticas de qualidade |
| `sql/` | Schema e views do warehouse, histórico comercial e domínio HVAC |
| `dashboard/` | Exportação, interface e testes dos painéis |
| `tests/` | Testes do parser, pipeline, domínio e exportação |
| `scripts/package_demo.py` | Empacotamento de fontes por lista explícita |

## Testes

```bash
uv sync --locked --group dev
uv run --locked pytest tests
uv run --locked python -m unittest discover -s dashboard/tests -p 'test_*.py'
uv run --locked ruff check src tests dashboard/pipelines scripts
```

Os testes incluem leitura e validação das fontes XLS e REL sintéticas, exclusão explícita de compras e agregados, carga e reconciliação, reconhecimento HVAC, restrição da exportação ao cenário sintético e empacotamento. Os testes de navegador presentes em `dashboard/tests/` têm dependências próprias de ambiente e não são executados pelos dois comandos acima.

### Painéis e verificação no navegador

Os cinco HTMLs usam o mesmo snapshot e oferecem as áreas Visão Geral, Máquinas e Cobertura & origem; a área Vendedores está disponível no painel Executivo. Eles diferem na apresentação inicial e em suas ênfases:

| Painel | Ênfase | O que conferir |
| --- | --- | --- |
| Executivo | Visão geral de valores e máquinas | Valores líquidos, marcas por quantidade e valor vendido atribuído por modelo |
| Sala de controle | Movimentação comercial | Séries de vendas e devoluções, filtros e tabelas por período |
| Perspectiva financeira | Valores comerciais | Vendido, devolvido e líquido; não são caixa, margem ou faturamento fiscal certificado |
| Movimentação de maquinário | Equipamentos e componentes | Conjuntos completos reconhecidos, filtros e quantidades separadas por unidade |
| Observatório temporal | Distribuição no tempo | Calendário diário, séries e períodos sem linhas apresentados como zero |

A suíte `dashboard/tests/browser.cjs` abre os cinco painéis offline e verifica recortes, agrupamentos, totais, filtros, tabelas, exportação CSV e a convenção de zero. `dashboard/tests/hvac-logistics.cjs` cobre adicionalmente a consulta de maquinário, componentes e casos específicos de unidades e devoluções. Playwright está fixado em `dashboard/package-lock.json`; Chromium é instalado à parte. A partir da raiz, gere primeiro a demonstração e então execute:

```bash
npm --prefix dashboard ci
npm --prefix dashboard exec -- playwright install chromium
BROWSER_ARTIFACTS_DIR="$PWD/dashboard/build/browser-artifacts" npm --prefix dashboard run test:browser
BROWSER_ARTIFACTS_DIR="$PWD/dashboard/build/browser-artifacts" npm --prefix dashboard run test:hvac
```

Imagens e o relatório de navegador são gravados em `dashboard/build/browser-artifacts/`, fora das releases imutáveis. A CI direciona esses arquivos ao diretório temporário do runner e não os publica como artefatos.

### Integração contínua

O workflow `.github/workflows/ci.yml` roda nos pull requests e nos pushes para `main`. Ele verifica Python 3.11 e 3.12, executa os testes pytest e unittest e, após essa matriz, gera a demonstração sintética, valida o warehouse e o domínio HVAC, testa os cinco dashboards offline e valida o ZIP de fontes. Dependências Python e Playwright são instaladas a partir dos respectivos arquivos de lock. A CI não usa dados externos nem publica dashboards ou bases.

## Compartilhar as fontes

```bash
python3 scripts/package_demo.py
```

O comando cria `dist/aldebaran-demo.zip`, incluindo apenas os arquivos enumerados no script, e verifica o conteúdo antes de substituir o pacote anterior. É possível informar outro caminho como argumento. O ZIP de fontes inclui o workflow de CI e os manifests travados dos testes de navegador, mas não inclui warehouse, planilhas geradas, painéis, ambiente virtual ou builds anteriores. Após extraí-lo, execute os passos da demonstração para reconstruir as saídas.

A lista controla quais arquivos entram no pacote, mas não verifica se o conteúdo de cada arquivo permitido é confidencial. A revisão de conteúdo e de procedência continua necessária antes da publicação.

## Componentes de terceiros

Os painéis incorporam Apache ECharts 5.6.0. Os avisos e licenças correspondentes, inclusive do subcomponente d3.js, estão em `dashboard/vendor/` e acompanham o ZIP de fontes; também são incorporados a cada HTML gerado. Essas licenças se aplicam aos respectivos componentes, não estabelecendo uma licença para todo o projeto.

As dependências Python e suas versões estão em `uv.lock`; elas são instaladas separadamente e não integram o ZIP de fontes. Os testes de navegador usam Playwright, instalado separadamente. O inventário e os limites da conferência estão em [TERCEIROS.md](TERCEIROS.md). Consulte as licenças distribuídas com cada dependência ao redistribuí-la.

## Limites e próximos passos

- A demonstração atual cobre um ano fictício e um conjunto pequeno de cenários; não reproduz o volume do caso original.
- A ingestão `.rel` desta edição é uma demonstração sintética, isolada por fatos próprios. A data legada é reconstruída usando o período declarado e a ordenação de CI; ocorrências em que o ano impresso retrocede ficam marcadas como suspeitas. Isso não prova a data real e não substitui validação contra arquivos de origem autorizados.
- A carga `.rel` é deliberadamente limitada ao conjunto local marcado como demonstração sintética; não é um importador genérico para arquivos comerciais reais.
- Os painéis contêm o snapshot completo de dados da entrega. Eles foram preparados para o cenário fictício e devem ser tratados como arquivos de dados.
- Cenários adicionais de ambiguidade, falhas e períodos, a revisão das regras herdadas e a documentação da evolução ainda podem ser aprofundados.
- Esta cópia permanece em preparação para publicação; a revisão final precisa abranger o conteúdo que será efetivamente publicado.

**Aldebaran** é o nome da estrela mais brilhante da constelação de Touro (α Tauri).
