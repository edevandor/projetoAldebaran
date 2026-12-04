-- Execute hvac-verify antes de analisar. Views ativas ficam vazias se o catálogo
-- ou conjunto de releases mudar. Ajuste o período ANTES do GROUP BY.

-- 1. Cadastro largo, em formato de planilha: uma composição por linha.
SELECT * FROM vw_hvac_catalogo ORDER BY marca,tipo,btu,nome;

-- 2. Componentes e quantidades requeridas: não somar dinheiro após este join.
SELECT composicao_id,nome,marca,tipo,btu_conjunto,papel,produto_id,sku_original,
       quantidade_requerida,quantidade_base,btu_componente,linha_fonte
FROM vw_hvac_componentes ORDER BY marca,composicao_id,componente_ordem;

-- 3. Quantos produtos inteiros vendidos, devolvidos e líquidos no período?
-- A medida conta unidades comerciais completas, inclusive aparelhos de ID único;
-- não soma BTUs, painéis ou evaporadoras como se fossem aparelhos adicionais.
SELECT SUM(conjuntos_vendidos) vendidos,SUM(conjuntos_devolvidos) devolvidos,
       SUM(conjuntos_liquidos) liquidos
FROM vw_hvac_conjuntos_documento
WHERE emissao BETWEEN '2031-01-01' AND '2031-12-31';

-- 4. Marca mais vendida em número de conjuntos completos.
SELECT marca,SUM(conjuntos_vendidos) vendidos,SUM(conjuntos_devolvidos) devolvidos,
       SUM(conjuntos_liquidos) liquidos
FROM vw_hvac_conjuntos_documento
WHERE emissao BETWEEN '2031-01-01' AND '2031-12-31'
GROUP BY marca HAVING SUM(conjuntos_vendidos)>0 ORDER BY vendidos DESC,marca;

-- 5. BTU mais vendido. Não inclui purificadores nem capacidades desconhecidas.
SELECT btu,SUM(conjuntos_vendidos) vendidos,SUM(conjuntos_devolvidos) devolvidos
FROM vw_hvac_conjuntos_documento
WHERE btu_status='informado' AND emissao BETWEEN '2031-01-01' AND '2031-12-31'
GROUP BY btu HAVING SUM(conjuntos_vendidos)>0 ORDER BY vendidos DESC,btu;

-- 6. BTU campeão de cada marca, preservando empates.
WITH total AS (
 SELECT marca,btu,SUM(conjuntos_vendidos) vendidos FROM vw_hvac_conjuntos_documento
 WHERE btu_status='informado' AND emissao BETWEEN '2031-01-01' AND '2031-12-31'
 GROUP BY marca,btu HAVING SUM(conjuntos_vendidos)>0
), ranking AS (
 SELECT *,DENSE_RANK() OVER(PARTITION BY marca ORDER BY vendidos DESC) posicao FROM total
)
SELECT marca,btu,vendidos FROM ranking WHERE posicao=1 ORDER BY marca,btu;

-- 7. Partes que saíram: total físico de peças e quantidade fora dos conjuntos
-- reconhecidos. Nunca somar unidades diferentes nem componentes ambíguos como
-- uma categoria específica. Fora do conjunto NÃO significa venda avulsa provada.
SELECT marca,papel,unidade,
       SUM(quantidade_vendida_x10000) unidades_vendidas_x10000,
       SUM(CASE WHEN movimento='venda' THEN quantidade_fora_conjuntos_x10000 ELSE 0 END) fora_conjuntos_x10000,
       SUM(quantidade_devolvida_x10000) unidades_devolvidas_x10000
FROM vw_hvac_partes
WHERE emissao BETWEEN '2031-01-01' AND '2031-12-31' AND status!='quantidade_invalida'
GROUP BY marca,papel,unidade ORDER BY marca,papel,unidade;

-- 8. Produto ERP com maior número de unidades devolvidas, dentro da mesma unidade.
-- Esta visão inclui devoluções PARCIAIS (somente condensadora, por exemplo).
SELECT produto_id,marca,papel,unidade,
       SUM(quantidade_devolvida_x10000) unidades_devolvidas_x10000,
       COUNT(DISTINCT CASE WHEN movimento='devolucao' THEN nf END) nfs_devolucao,
       SUM(CASE WHEN movimento='devolucao' THEN -valor_centavos ELSE 0 END) valor_devolvido_centavos
FROM vw_hvac_itens
WHERE composicoes_count IS NOT NULL AND status!='quantidade_invalida' AND emissao BETWEEN '2031-01-01' AND '2031-12-31'
GROUP BY produto_id,marca,papel,unidade
HAVING SUM(quantidade_devolvida_x10000)>0
ORDER BY unidades_devolvidas_x10000 DESC,produto_id;

-- 9. Modelo/conjunto com mais devoluções COMPLETAS.
SELECT composicao_id,nome,marca,tipo,btu,SUM(conjuntos_devolvidos) devolvidos
FROM vw_hvac_conjuntos_documento
WHERE emissao BETWEEN '2031-01-01' AND '2031-12-31'
GROUP BY composicao_id,nome,marca,tipo,btu
HAVING SUM(conjuntos_devolvidos)>0 ORDER BY devolvidos DESC,composicao_id;

-- 10. Casos para explorar: composição incompleta, disputa e quantidade inválida.
SELECT nf,emissao,movimento,nome,marca,btu,status,quantidade_candidata,
       quantidade_reconhecida,motivo,faltantes_json,cobertura_catalogo
FROM vw_hvac_conjuntos_documento WHERE status!='reconhecido'
ORDER BY emissao,nf,composicao_id;

-- 11. Cobertura e valores: sem multiplicação pelo bridge.
-- 'nao_mapeado_catalogo' não prova que um produto não é HVAC.
SELECT * FROM vw_hvac_cobertura ORDER BY ano,movimento,status;

-- 12. Venda, devolução e saldo comercial em centavos de TODAS as linhas.
-- Não atribui o valor integral de uma linha parcialmente usada a um conjunto.
SELECT SUM(CASE WHEN valor_centavos>0 THEN valor_centavos ELSE 0 END) vendas_centavos,
       SUM(CASE WHEN valor_centavos<0 THEN -valor_centavos ELSE 0 END) devolucoes_centavos,
       SUM(valor_centavos) saldo_comercial_centavos FROM vw_hvac_itens;
