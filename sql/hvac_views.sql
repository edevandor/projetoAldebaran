DROP VIEW IF EXISTS vw_hvac_catalogo;
CREATE VIEW vw_hvac_catalogo AS
SELECT d.*, c.arquivo_sha256, c.ano_conhecimento, c.cobertura_historica,
 (SELECT group_concat(b.produto_id, ' / ') FROM bridge_hvac_componente b WHERE b.catalogo_id=d.catalogo_id AND b.composicao_id=d.composicao_id AND b.papel='condensadora') AS ids_condensadora,
 (SELECT group_concat(b.produto_id, ' / ') FROM bridge_hvac_componente b WHERE b.catalogo_id=d.catalogo_id AND b.composicao_id=d.composicao_id AND b.papel='evaporadora') AS ids_evaporadora,
 (SELECT group_concat(b.produto_id, ' / ') FROM bridge_hvac_componente b WHERE b.catalogo_id=d.catalogo_id AND b.composicao_id=d.composicao_id AND b.papel='painel') AS ids_painel,
 (SELECT group_concat(b.produto_id, ' / ') FROM bridge_hvac_componente b WHERE b.catalogo_id=d.catalogo_id AND b.composicao_id=d.composicao_id AND b.papel LIKE 'conjunto%') AS ids_conjunto,
 (SELECT group_concat(b.produto_id, ' / ') FROM bridge_hvac_componente b WHERE b.catalogo_id=d.catalogo_id AND b.composicao_id=d.composicao_id AND b.papel='aparelho_completo') AS ids_aparelho_completo,
 (SELECT group_concat(b.produto_id, ' / ') FROM bridge_hvac_componente b WHERE b.catalogo_id=d.catalogo_id AND b.composicao_id=d.composicao_id AND b.papel='controle') AS ids_controle,
 (SELECT COUNT(*) FROM bridge_hvac_componente b WHERE b.catalogo_id=d.catalogo_id AND b.composicao_id=d.composicao_id) AS componentes_distintos,
 (SELECT SUM(b.quantidade_requerida) FROM bridge_hvac_componente b WHERE b.catalogo_id=d.catalogo_id AND b.composicao_id=d.composicao_id) AS unidades_por_conjunto,
 (SELECT json_group_array(json_object('id',b.produto_id,'papel',b.papel,'papeis_inclusos',json(b.papeis_inclusos_json),'sku',b.sku_original,'quantidade',b.quantidade_requerida,'quantidade_base',b.quantidade_base,'btu_componente',b.btu_componente,'linha_fonte',b.linha_fonte)) FROM bridge_hvac_componente b WHERE b.catalogo_id=d.catalogo_id AND b.composicao_id=d.composicao_id) AS componentes_json
FROM dim_hvac_composicao d
JOIN ctl_hvac_catalogo_ativo a USING(catalogo_id)
JOIN ctl_hvac_catalogo c USING(catalogo_id);

DROP VIEW IF EXISTS vw_hvac_componentes;
CREATE VIEW vw_hvac_componentes AS
SELECT b.catalogo_id,b.composicao_id,b.componente_ordem,b.produto_id,b.papel,b.papeis_inclusos_json,
 b.sku_original,b.sku_status,b.quantidade_requerida,b.quantidade_base,b.btu_componente,b.linha_fonte,
 d.nome,d.marca,d.tipo,d.btu AS btu_conjunto,d.observacoes
FROM bridge_hvac_componente b JOIN dim_hvac_composicao d USING(catalogo_id,composicao_id)
JOIN ctl_hvac_catalogo_ativo a USING(catalogo_id);

DROP VIEW IF EXISTS vw_hvac_regras_variaveis;
CREATE VIEW vw_hvac_regras_variaveis AS
SELECT r.*,d.nome,
 (SELECT json_group_array(i.produto_id) FROM hvac_componente_individual i
  WHERE i.catalogo_id=r.catalogo_id AND i.marca=r.marca AND i.tipo=r.tipo
    AND i.papel=r.papel_ancora) AS ids_ancora_json,
 (SELECT json_group_array(i.produto_id) FROM hvac_componente_individual i
  WHERE i.catalogo_id=r.catalogo_id AND i.marca=r.marca AND i.tipo=r.tipo
    AND i.papel=r.papel_dependente) AS ids_dependentes_json
FROM hvac_regra_composicao_variavel r
JOIN dim_hvac_composicao d USING(catalogo_id,composicao_id)
JOIN ctl_hvac_catalogo_ativo a USING(catalogo_id);

DROP VIEW IF EXISTS vw_hvac_pendencias;
CREATE VIEW vw_hvac_pendencias AS
SELECT f.* FROM hvac_fonte_registro f JOIN ctl_hvac_catalogo_ativo a USING(catalogo_id)
WHERE f.status='pendente_id';

DROP VIEW IF EXISTS vw_hvac_status;
CREATE VIEW vw_hvac_status AS
SELECT c.catalogo_id,c.arquivo_sha256,c.ano_conhecimento,c.cobertura_historica,
 p.processamento_id,p.processado_em,p.regras_version,p.releases_json,
 CASE WHEN p.catalogo_id=c.catalogo_id AND p.releases_json=(
 SELECT json_group_array(release_id) FROM (SELECT release_id FROM ctl_particao_ativa ORDER BY release_id)
 ) THEN 1 ELSE 0 END AS atualizado
FROM ctl_hvac_catalogo_ativo a JOIN ctl_hvac_catalogo c USING(catalogo_id)
LEFT JOIN ctl_hvac_processamento_ativo pa ON pa.singleton=1
LEFT JOIN ctl_hvac_processamento p USING(processamento_id);

DROP VIEW IF EXISTS vw_hvac_processamento_atual;
CREATE VIEW vw_hvac_processamento_atual AS
SELECT processamento_id FROM vw_hvac_status WHERE atualizado=1;

DROP VIEW IF EXISTS vw_hvac_conjuntos_documento;
CREATE VIEW vw_hvac_conjuntos_documento AS
SELECT f.*,d.nome,d.marca,d.tipo,d.btu,d.btu_status,d.forma_comercializacao,
 CASE WHEN substr(f.emissao,1,4) < CAST(c.ano_conhecimento AS TEXT)
 THEN 'historica_defasada' ELSE 'parcial_sem_garantia_exaustividade' END AS cobertura_catalogo,
 CASE WHEN f.movimento='venda' THEN f.quantidade_reconhecida ELSE 0 END AS conjuntos_vendidos,
 CASE WHEN f.movimento='devolucao' THEN f.quantidade_reconhecida ELSE 0 END AS conjuntos_devolvidos,
 CASE WHEN f.movimento='venda' THEN f.quantidade_reconhecida
      WHEN f.movimento='devolucao' THEN -f.quantidade_reconhecida ELSE 0 END AS conjuntos_liquidos
FROM fato_hvac_composicao_documento f JOIN vw_hvac_processamento_atual p USING(processamento_id)
JOIN dim_hvac_composicao d USING(catalogo_id,composicao_id)
JOIN ctl_hvac_catalogo c USING(catalogo_id);

DROP VIEW IF EXISTS vw_hvac_itens;
CREATE VIEW vw_hvac_itens AS
SELECT f.*,v.NF AS nf,v.Protocolo AS protocolo,v."Emissão" AS emissao,
 v.Produto AS descricao_erp,v."Un." AS unidade,v.QtdX10000 AS quantidade_original_x10000,
 v.coberturaCompleta,v.statusQualidade,
 d.marca,d.papel,d.btu_componente,d.marcas_json,d.papeis_json,d.skus_json,
 d.btus_composicoes_json,d.composicoes_count,d.conflito_atributos,
 CASE WHEN f.movimento='venda' THEN f.quantidade_x10000 ELSE 0 END AS quantidade_vendida_x10000,
 CASE WHEN f.movimento='devolucao' THEN f.quantidade_x10000 ELSE 0 END AS quantidade_devolvida_x10000,
 v.Responsavel AS responsavel
FROM fato_hvac_item_classificado f JOIN vw_hvac_processamento_atual p USING(processamento_id)
JOIN vw_itens_venda v ON v.releaseId=f.release_id AND v.arquivoSha256=f.arquivo_sha256 AND v.linhaOrigem=f.linha_origem
LEFT JOIN dim_hvac_produto d ON d.catalogo_id=f.catalogo_id AND d.produto_id=f.produto_id;

DROP VIEW IF EXISTS vw_hvac_ranking_marca_btu;
CREATE VIEW vw_hvac_ranking_marca_btu AS
SELECT marca,btu,btu_status,tipo,SUM(conjuntos_vendidos) conjuntos_vendidos,
 SUM(conjuntos_devolvidos) conjuntos_devolvidos,SUM(conjuntos_liquidos) conjuntos_liquidos,
 COUNT(DISTINCT CASE WHEN conjuntos_vendidos>0 THEN nf END) nfs_venda,
 COUNT(DISTINCT CASE WHEN conjuntos_devolvidos>0 THEN nf END) nfs_devolucao
FROM vw_hvac_conjuntos_documento GROUP BY marca,btu,btu_status,tipo;

DROP VIEW IF EXISTS vw_hvac_cobertura;
CREATE VIEW vw_hvac_cobertura AS
SELECT substr(emissao,1,4) ano,movimento,status,COUNT(*) linhas,
 SUM(valor_centavos) valor_centavos,
 SUM(CASE WHEN valor_centavos>0 THEN valor_centavos ELSE 0 END) vendas_centavos,
 SUM(CASE WHEN valor_centavos<0 THEN -valor_centavos ELSE 0 END) devolucoes_centavos
FROM vw_hvac_itens GROUP BY substr(emissao,1,4),movimento,status;

DROP VIEW IF EXISTS vw_hvac_produtos_cadastro;
CREATE VIEW vw_hvac_produtos_cadastro AS
SELECT d.*,
 (SELECT json_group_array(Produto) FROM (SELECT DISTINCT v.Produto FROM vw_itens_venda v WHERE v.ID=d.produto_id ORDER BY v.Produto)) AS descricoes_erp_observadas_json,
 (SELECT json_group_array(unidade) FROM (SELECT DISTINCT v."Un." AS unidade FROM vw_itens_venda v WHERE v.ID=d.produto_id ORDER BY unidade)) AS unidades_observadas_json,
 (SELECT MIN(v."Emissão") FROM vw_itens_venda v WHERE v.ID=d.produto_id) AS primeira_emissao_observada,
 (SELECT MAX(v."Emissão") FROM vw_itens_venda v WHERE v.ID=d.produto_id) AS ultima_emissao_observada
FROM dim_hvac_produto d JOIN ctl_hvac_catalogo_ativo a USING(catalogo_id);

DROP VIEW IF EXISTS vw_hvac_partes;
CREATE VIEW vw_hvac_partes AS
SELECT * FROM vw_hvac_itens WHERE papel IN ('condensadora','evaporadora','painel','controle');

DROP VIEW IF EXISTS vw_hvac_devolucoes_produto;
CREATE VIEW vw_hvac_devolucoes_produto AS
SELECT produto_id,marca,papel,unidade,
 SUM(quantidade_devolvida_x10000) quantidade_devolvida_x10000,
 SUM(quantidade_vendida_x10000) quantidade_vendida_x10000,
 COUNT(DISTINCT CASE WHEN movimento='devolucao' THEN nf END) nfs_devolucao,
 SUM(CASE WHEN movimento='devolucao' THEN -valor_centavos ELSE 0 END) valor_devolvido_centavos
FROM vw_hvac_itens WHERE composicoes_count IS NOT NULL AND status!='quantidade_invalida'
GROUP BY produto_id,marca,papel,unidade;
