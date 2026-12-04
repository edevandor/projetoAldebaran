# Componentes de terceiros

Este inventário descreve o ZIP de fontes e os painéis gerados. As versões Python são as resolvidas em `uv.lock`; novas resoluções exigem nova conferência. As licenças dos componentes não atribuem licença ao código do Aldebaran.

## Distribuído com o projeto

| Componente | Versão | Licença e avisos | Origem |
| --- | --- | --- | --- |
| Apache ECharts | 5.6.0, versão declarada pelo arquivo JavaScript | Apache-2.0: `dashboard/vendor/LICENSE-echarts.txt` e `dashboard/vendor/NOTICE-echarts.txt` | [Apache ECharts, versão 5.6.0](https://github.com/apache/echarts/tree/5.6.0) |
| d3.js, subcomponente do ECharts | conforme distribuição do ECharts | BSD-3-Clause: `dashboard/vendor/LICENSE-d3.txt` | [Licença na versão 5.6.0 do ECharts](https://github.com/apache/echarts/blob/5.6.0/licenses/LICENSE-d3) |

O arquivo JavaScript incorporado foi comparado byte a byte em 03/12/2026 com o [arquivo da versão 5.6.0 do pacote npm servido pelo jsDelivr](https://cdn.jsdelivr.net/npm/echarts@5.6.0/dist/echarts.min.js). Os dois são idênticos e têm SHA-256 `bf4a223524e40b77c304bec67e1222cf551f14880cf42c69dc046558e11c07b1`. Esta comparação confirma a correspondência com essa cópia do pacote, sem constituir verificação independente de assinatura da distribuição. Os três textos de licença e aviso são incluídos no ZIP de fontes e em cada painel HTML gerado. O JavaScript também contém avisos preservados de seus próprios componentes.

## Dependências Python instaladas separadamente

O ZIP de fontes não contém essas bibliotecas nem o ambiente virtual. As licenças indicadas são informações dos metadados ou arquivos das distribuições instaladas; consulte os avisos completos ao redistribuir as próprias bibliotecas.

| Pacote | Versão em uv.lock | Licença indicada |
| --- | --- | --- |
| duckdb | 2.0.0 | MIT |
| pyarrow | 26.0.0 | Apache-2.0, com NOTICE |
| xlrd | 2.0.2 | BSD; o arquivo de licença descreve duas partes |
| xlwt | 1.3.0 | BSD nos metadados; [texto completo e histórico de licenças](https://github.com/python-excel/xlwt/blob/master/LICENSE) |
| pytest | 9.2.0 | MIT; desenvolvimento |
| Ruff | 0.17.6 | MIT; desenvolvimento |
| iniconfig | 2.3.1 | MIT; transitiva de testes |
| packaging | 26.3 | Apache-2.0 ou BSD-2-Clause; transitiva de testes |
| pluggy | 1.7.0 | MIT; transitiva de testes |
| pygments | 2.21.0 | BSD-2-Clause; transitiva de testes |
| colorama | 0.4.6 | dependência condicional de testes; conferir licença na distribuição para a plataforma utilizada |

## Dependências JavaScript de desenvolvimento

| Pacote | Versão | Licença | Uso |
| --- | --- | --- | --- |
| Playwright | 1.65.2 em `dashboard/package-lock.json` | Apache-2.0 | Testes offline dos dashboards |

Chromium é instalado separadamente por Playwright e não acompanha o ZIP de fontes. O `uv`, Node.js e npm são ferramentas externas e também não acompanham o pacote.
