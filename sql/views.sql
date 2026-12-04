DROP VIEW IF EXISTS vw_itens_venda;
CREATE VIEW vw_itens_venda AS
SELECT
    f.ID AS "ID",
    f.Artigo AS "Artigo",
    f.Produto AS "Produto",
    f.Unidade AS "Un.",
    f.QtdTexto AS "Qtd.",
    f.QtdX10000 AS QtdX10000,
    f.Emissao AS "Emissão",
    f.Protocolo AS "Protocolo",
    f.NF AS "NF",
    f.ValorTexto AS "Valor",
    f.ValorCentavos AS ValorCentavos,
    f.Responsavel AS Responsavel,
    f.releaseId AS releaseId,
    f.execucaoCargaId AS execucaoCargaId,
    f.arquivoSha256 AS arquivoSha256,
    f.arquivoNome AS arquivoNome,
    f.linhaOrigem AS linhaOrigem,
    c.dataDeExecucao AS dataDeExecucao,
    p.ano AS anoReferencia,
    p.trimestre AS trimestreReferencia,
    r.cobertura_inicio AS coberturaInicio,
    r.cobertura_fim AS coberturaFim,
    r.cobertura_completa AS coberturaCompleta,
    r.status_qualidade AS statusQualidade
FROM fato_item_documento AS f
JOIN ctl_particao_ativa AS a
  ON a.release_id = f.releaseId
JOIN ctl_release AS r
  ON r.release_id = a.release_id
JOIN ctl_particao AS p
  ON p.particao_id = r.particao_id
JOIN ctl_carga AS c
  ON c.execucaoCargaId = f.execucaoCargaId;

DROP VIEW IF EXISTS vw_itens_venda_certificada;
CREATE VIEW vw_itens_venda_certificada AS
SELECT * FROM vw_itens_venda
WHERE statusQualidade = 'conciliada' AND coberturaCompleta = 1;

DROP VIEW IF EXISTS vw_reconciliacao_mapaestvd;
CREATE VIEW vw_reconciliacao_mapaestvd AS
SELECT
    r.release_id,
    r.arquivo_nome AS arquivoNome,
    x.tipo,
    x.linhaOrigem,
    x.artigo,
    x.quantidade_detalhes,
    x.soma_valor_centavos,
    x.subtotal_valor_centavos,
    x.diferenca_centavos,
    x.status,
    x.metricas_json
FROM ctl_reconciliacao AS x
JOIN ctl_release AS r
  ON r.execucaoCargaId = x.execucaoCargaId;

DROP VIEW IF EXISTS vw_cargas_mapaestvd;
CREATE VIEW vw_cargas_mapaestvd AS
SELECT
    c.execucaoCargaId,
    c.arquivo_nome AS arquivoNome,
    c.arquivo_sha256 AS arquivoSha256,
    c.dataDeExecucao,
    c.estado,
    c.falha_em,
    c.erro_resumo,
    c.contagens_json,
    c.particao_id,
    CASE WHEN a.release_id IS NULL THEN 0 ELSE 1 END AS revisao_ativa
FROM ctl_carga AS c
LEFT JOIN ctl_particao_ativa AS a
  ON a.release_id = c.execucaoCargaId;

DROP VIEW IF EXISTS vw_itens_legado;
CREATE VIEW vw_itens_legado AS
SELECT
    f.codigo_produto AS ID,
    f.descricao_produto AS Produto,
    f.unidade AS "Un.",
    f.quantidade_x10000 AS QtdX10000,
    printf('%.4f', f.quantidade_x10000 / 10000.0) AS "Qtd.",
    f.data_emissao AS "Emissão",
    CAST(f.ci AS TEXT) AS NF,
    f.valor_centavos AS ValorCentavos,
    printf('%.2f', f.valor_centavos / 100.0) AS Valor,
    NULL AS Responsavel,
    f.confianca_data AS confiancaData,
    f.data_impressa AS dataImpressa,
    f.arquivo_sha256 AS arquivoSha256,
    c.arquivo_nome AS arquivoNome,
    f.linha_origem AS linhaOrigem,
    'LEGADO' AS sistemaOrigem
FROM fato_item_legado AS f
JOIN ctl_legado_carga AS c USING(load_id)
WHERE c.estado = 'publicada' AND c.classificacao = 'vendas_analitico';

-- Camada comum de exploração; a view HVAC e os dashboards operacionais seguem
-- consumindo exclusivamente vw_itens_venda (sistema atual).
DROP VIEW IF EXISTS vw_historico_comercial;
CREATE VIEW vw_historico_comercial AS
SELECT
    'ATUAL' AS sistemaOrigem,
    v.ID AS codigoProduto,
    v.Produto AS descricaoProduto,
    v."Un." AS unidade,
    v.QtdX10000 AS quantidadeX10000,
    v."Emissão" AS dataEmissao,
    v.NF AS documento,
    v.ValorCentavos AS valorCentavos,
    v.Responsavel AS responsavel,
    'observada' AS confiancaData,
    v.arquivoSha256 AS arquivoSha256,
    v.arquivoNome AS arquivoNome,
    v.linhaOrigem AS linhaOrigem
FROM vw_itens_venda AS v
UNION ALL
SELECT
    'LEGADO', ID, Produto, "Un.", QtdX10000, "Emissão", NF, ValorCentavos,
    Responsavel, confiancaData, arquivoSha256, arquivoNome, linhaOrigem
FROM vw_itens_legado;
