-- Extensão aditiva; não modifica o contrato MapaEstVd (schema principal v3).
CREATE TABLE IF NOT EXISTS ctl_hvac_catalogo (
    catalogo_id TEXT PRIMARY KEY,
    arquivo_sha256 TEXT NOT NULL CHECK(length(arquivo_sha256)=64),
    parser_version TEXT NOT NULL,
    fonte_nome TEXT NOT NULL,
    fonte_markdown TEXT NOT NULL,
    carregado_em TEXT NOT NULL,
    ano_conhecimento INTEGER NOT NULL,
    cobertura_historica TEXT NOT NULL,
    UNIQUE(arquivo_sha256, parser_version, ano_conhecimento)
);
CREATE TABLE IF NOT EXISTS ctl_hvac_catalogo_ativo (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    catalogo_id TEXT NOT NULL REFERENCES ctl_hvac_catalogo(catalogo_id)
);
CREATE TABLE IF NOT EXISTS dim_hvac_composicao (
    catalogo_id TEXT NOT NULL REFERENCES ctl_hvac_catalogo(catalogo_id),
    composicao_id TEXT NOT NULL,
    nome TEXT NOT NULL,
    marca TEXT NOT NULL,
    marca_original TEXT NOT NULL,
    tipo TEXT NOT NULL,
    btu INTEGER CHECK(btu>0),
    btu_status TEXT NOT NULL CHECK(btu_status IN ('informado','nao_aplicavel','nao_informado')),
    forma_comercializacao TEXT NOT NULL,
    tecnologia TEXT,
    ciclo TEXT,
    tensao_literal TEXT,
    refrigerante_literal TEXT,
    painel_status TEXT NOT NULL,
    vigencia_inicio TEXT,
    vigencia_fim TEXT,
    vigencia_status TEXT NOT NULL DEFAULT 'nao_informada',
    observacoes TEXT NOT NULL,
    PRIMARY KEY(catalogo_id, composicao_id)
);
CREATE TABLE IF NOT EXISTS bridge_hvac_componente (
    catalogo_id TEXT NOT NULL,
    composicao_id TEXT NOT NULL,
    componente_ordem INTEGER NOT NULL,
    produto_id TEXT NOT NULL,
    papel TEXT NOT NULL,
    papeis_inclusos_json TEXT NOT NULL,
    sku_original TEXT,
    sku_status TEXT NOT NULL,
    quantidade_requerida INTEGER NOT NULL CHECK(quantidade_requerida>0),
    quantidade_base TEXT NOT NULL CHECK(quantidade_base IN ('explicita','convencao_unitaria_revisavel')),
    btu_componente INTEGER CHECK(btu_componente>0),
    linha_fonte INTEGER NOT NULL,
    modelo_original TEXT,
    PRIMARY KEY(catalogo_id,composicao_id,componente_ordem),
    FOREIGN KEY(catalogo_id,composicao_id) REFERENCES dim_hvac_composicao(catalogo_id,composicao_id)
);
CREATE INDEX IF NOT EXISTS ix_hvac_bridge_produto ON bridge_hvac_componente(catalogo_id,produto_id);
CREATE TABLE IF NOT EXISTS hvac_fonte_registro (
    catalogo_id TEXT NOT NULL,
    linha_fonte INTEGER NOT NULL,
    composicao_id TEXT,
    secao TEXT NOT NULL,
    titulo_original TEXT NOT NULL,
    texto_original TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('composicao','pendente_id','componente_individual')),
    PRIMARY KEY(catalogo_id,linha_fonte),
    FOREIGN KEY(catalogo_id,composicao_id) REFERENCES dim_hvac_composicao(catalogo_id,composicao_id)
);
CREATE TABLE IF NOT EXISTS hvac_componente_individual (
    catalogo_id TEXT NOT NULL REFERENCES ctl_hvac_catalogo(catalogo_id),
    produto_id TEXT NOT NULL,
    papel TEXT NOT NULL,
    descricao TEXT NOT NULL,
    marca TEXT NOT NULL,
    tipo TEXT NOT NULL,
    btu_componente INTEGER,
    sku_original TEXT,
    linha_fonte INTEGER NOT NULL,
    PRIMARY KEY(catalogo_id,produto_id,papel)
);
CREATE TABLE IF NOT EXISTS hvac_regra_composicao_variavel (
    catalogo_id TEXT NOT NULL,
    composicao_id TEXT NOT NULL,
    marca TEXT NOT NULL,
    tipo TEXT NOT NULL,
    papel_ancora TEXT NOT NULL CHECK(papel_ancora='condensadora'),
    papel_dependente TEXT NOT NULL CHECK(papel_dependente='evaporadora'),
    minimo_dependentes INTEGER NOT NULL CHECK(minimo_dependentes>0),
    escopo_associacao TEXT NOT NULL CHECK(escopo_associacao='mesmo_documento_e_movimento'),
    estrategia_rateio TEXT NOT NULL CHECK(estrategia_rateio='uma_por_condensadora_depois_distribuir'),
    PRIMARY KEY(catalogo_id,composicao_id),
    FOREIGN KEY(catalogo_id,composicao_id) REFERENCES dim_hvac_composicao(catalogo_id,composicao_id)
);
CREATE TABLE IF NOT EXISTS dim_hvac_produto (
    catalogo_id TEXT NOT NULL REFERENCES ctl_hvac_catalogo(catalogo_id),
    produto_id TEXT NOT NULL,
    marca TEXT,
    papel TEXT,
    btu_componente INTEGER,
    marcas_json TEXT NOT NULL,
    papeis_json TEXT NOT NULL,
    skus_json TEXT NOT NULL,
    btus_composicoes_json TEXT NOT NULL,
    composicoes_count INTEGER NOT NULL,
    conflito_atributos INTEGER NOT NULL CHECK(conflito_atributos IN (0,1)),
    PRIMARY KEY(catalogo_id,produto_id)
);
CREATE TABLE IF NOT EXISTS ctl_hvac_processamento (
    processamento_id INTEGER PRIMARY KEY,
    catalogo_id TEXT NOT NULL REFERENCES ctl_hvac_catalogo(catalogo_id),
    regras_version TEXT NOT NULL,
    releases_json TEXT NOT NULL,
    entrada_sha256 TEXT NOT NULL,
    processado_em TEXT NOT NULL,
    linhas_entrada INTEGER NOT NULL,
    valor_entrada_centavos INTEGER NOT NULL,
    UNIQUE(catalogo_id,regras_version,entrada_sha256)
);
CREATE TABLE IF NOT EXISTS ctl_hvac_processamento_ativo (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    processamento_id INTEGER NOT NULL REFERENCES ctl_hvac_processamento(processamento_id)
);
-- NF é dimensão degenerada; demais campos evitam associar documentos homônimos.
CREATE TABLE IF NOT EXISTS fato_hvac_composicao_documento (
    processamento_id INTEGER NOT NULL REFERENCES ctl_hvac_processamento(processamento_id),
    catalogo_id TEXT NOT NULL,
    documento_id TEXT NOT NULL,
    nf TEXT NOT NULL,
    protocolo TEXT NOT NULL,
    emissao TEXT NOT NULL,
    escopo_hash TEXT NOT NULL,
    movimento TEXT NOT NULL CHECK(movimento IN ('venda','devolucao','indeterminado')),
    composicao_id TEXT NOT NULL,
    quantidade_candidata INTEGER NOT NULL CHECK(quantidade_candidata>=0),
    quantidade_reconhecida INTEGER NOT NULL CHECK(quantidade_reconhecida>=0),
    status TEXT NOT NULL CHECK(status IN ('reconhecido','incompleto','ambiguo','quantidade_invalida')),
    motivo TEXT NOT NULL,
    faltantes_json TEXT NOT NULL,
    PRIMARY KEY(processamento_id,documento_id,movimento,composicao_id),
    FOREIGN KEY(catalogo_id,composicao_id) REFERENCES dim_hvac_composicao(catalogo_id,composicao_id),
    CHECK(quantidade_reconhecida<=quantidade_candidata)
);
-- Uma linha por identidade da fato original: join não multiplica dinheiro/peças.
CREATE TABLE IF NOT EXISTS fato_hvac_item_classificado (
    processamento_id INTEGER NOT NULL REFERENCES ctl_hvac_processamento(processamento_id),
    catalogo_id TEXT NOT NULL,
    release_id INTEGER NOT NULL,
    arquivo_sha256 TEXT NOT NULL,
    linha_origem INTEGER NOT NULL,
    documento_id TEXT NOT NULL,
    produto_id TEXT NOT NULL,
    movimento TEXT NOT NULL,
    quantidade_x10000 INTEGER NOT NULL,
    quantidade_em_conjuntos_x10000 INTEGER NOT NULL,
    quantidade_fora_conjuntos_x10000 INTEGER NOT NULL,
    valor_centavos INTEGER NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY(processamento_id,release_id,arquivo_sha256,linha_origem),
    FOREIGN KEY(release_id,arquivo_sha256,linha_origem)
        REFERENCES fato_item_documento(releaseId,arquivoSha256,linhaOrigem),
    CHECK(quantidade_x10000>=0),
    CHECK(quantidade_em_conjuntos_x10000>=0),
    CHECK(quantidade_fora_conjuntos_x10000>=0),
    CHECK(quantidade_x10000=quantidade_em_conjuntos_x10000+quantidade_fora_conjuntos_x10000)
);
CREATE TABLE IF NOT EXISTS bridge_hvac_alocacao (
    processamento_id INTEGER NOT NULL,
    release_id INTEGER NOT NULL,
    arquivo_sha256 TEXT NOT NULL,
    linha_origem INTEGER NOT NULL,
    catalogo_id TEXT NOT NULL,
    composicao_id TEXT NOT NULL,
    quantidade_x10000 INTEGER NOT NULL CHECK(quantidade_x10000>0),
    PRIMARY KEY(processamento_id,release_id,arquivo_sha256,linha_origem,composicao_id),
    FOREIGN KEY(processamento_id,release_id,arquivo_sha256,linha_origem)
        REFERENCES fato_hvac_item_classificado(processamento_id,release_id,arquivo_sha256,linha_origem),
    FOREIGN KEY(catalogo_id,composicao_id) REFERENCES dim_hvac_composicao(catalogo_id,composicao_id)
);
