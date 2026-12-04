PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS ctl_arquivo (
    arquivo_sha256 TEXT PRIMARY KEY CHECK (length(arquivo_sha256) = 64),
    tamanho_bytes INTEGER NOT NULL CHECK (tamanho_bytes > 0),
    landing_path TEXT NOT NULL,
    registrado_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ctl_arquivo_nome (
    arquivo_sha256 TEXT NOT NULL,
    arquivo_nome TEXT NOT NULL,
    caminho_origem TEXT NOT NULL,
    familia_relatorio TEXT NOT NULL CHECK (familia_relatorio = 'MapaEstVd'),
    ano INTEGER NOT NULL CHECK (ano BETWEEN 2000 AND 2099),
    trimestre INTEGER NOT NULL CHECK (trimestre BETWEEN 1 AND 4),
    periodo_inicio TEXT NOT NULL,
    periodo_fim TEXT NOT NULL,
    base_periodo TEXT NOT NULL,
    escopo_json TEXT NOT NULL,
    empresa_cabecalho TEXT NOT NULL,
    relatorio_cabecalho TEXT NOT NULL,
    gerado_em TEXT,
    cobertura_inicio TEXT,
    cobertura_fim TEXT,
    cobertura_completa INTEGER NOT NULL DEFAULT 0 CHECK (cobertura_completa IN (0, 1)),
    registrado_em TEXT NOT NULL,
    PRIMARY KEY (arquivo_sha256, arquivo_nome),
    FOREIGN KEY (arquivo_sha256) REFERENCES ctl_arquivo(arquivo_sha256),
    CHECK (periodo_inicio <= periodo_fim),
    CHECK (cobertura_inicio IS NULL OR cobertura_fim IS NULL OR cobertura_inicio <= cobertura_fim)
);

CREATE TABLE IF NOT EXISTS ctl_particao (
    particao_id TEXT PRIMARY KEY,
    familia_relatorio TEXT NOT NULL,
    ano INTEGER NOT NULL,
    trimestre INTEGER NOT NULL CHECK (trimestre BETWEEN 1 AND 4),
    escopo_hash TEXT NOT NULL,
    escopo_json TEXT NOT NULL,
    periodo_inicio TEXT NOT NULL,
    periodo_fim TEXT NOT NULL,
    cobertura_inicio TEXT,
    cobertura_fim TEXT,
    cobertura_completa INTEGER NOT NULL DEFAULT 0 CHECK (cobertura_completa IN (0, 1)),
    status_qualidade TEXT NOT NULL DEFAULT 'nao_certificada'
        CHECK (status_qualidade IN ('nao_certificada', 'conciliada', 'divergente')),
    UNIQUE (familia_relatorio, ano, trimestre, escopo_hash)
);

CREATE TABLE IF NOT EXISTS ctl_carga (
    execucaoCargaId INTEGER PRIMARY KEY AUTOINCREMENT,
    arquivo_sha256 TEXT NOT NULL,
    arquivo_nome TEXT NOT NULL,
    dataDeExecucao TEXT NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('recebida', 'processando', 'validada', 'publicada', 'falha')),
    parser_version TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    layout_version TEXT NOT NULL,
    owner_pid INTEGER,
    owner_host TEXT,
    owner_process_start TEXT,
    heartbeat_at TEXT,
    falha_em TEXT,
    erro_resumo TEXT,
    staging_path TEXT,
    normalized_path TEXT,
    particao_id TEXT NOT NULL,
    contagens_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (arquivo_sha256, arquivo_nome)
        REFERENCES ctl_arquivo_nome(arquivo_sha256, arquivo_nome),
    FOREIGN KEY (particao_id) REFERENCES ctl_particao(particao_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_ctl_carga_ativa_por_hash
    ON ctl_carga(arquivo_sha256)
    WHERE estado IN ('recebida', 'processando', 'validada');
CREATE INDEX IF NOT EXISTS ix_ctl_carga_arquivo_estado
    ON ctl_carga(arquivo_sha256, estado, execucaoCargaId);

CREATE TABLE IF NOT EXISTS ctl_release (
    release_id INTEGER PRIMARY KEY,
    execucaoCargaId INTEGER NOT NULL UNIQUE,
    particao_id TEXT NOT NULL,
    arquivo_sha256 TEXT NOT NULL,
    arquivo_nome TEXT NOT NULL,
    publicada_em TEXT NOT NULL,
    cobertura_inicio TEXT NOT NULL,
    cobertura_fim TEXT NOT NULL,
    cobertura_completa INTEGER NOT NULL CHECK (cobertura_completa IN (0, 1)),
    quantidade_detalhes INTEGER NOT NULL CHECK (quantidade_detalhes >= 0),
    divergencias_subtotal INTEGER NOT NULL CHECK (divergencias_subtotal >= 0),
    status_qualidade TEXT NOT NULL CHECK (status_qualidade IN ('nao_certificada', 'conciliada', 'divergente')),
    parquet_path TEXT NOT NULL,
    UNIQUE (release_id, particao_id),
    UNIQUE (release_id, execucaoCargaId),
    FOREIGN KEY (execucaoCargaId) REFERENCES ctl_carga(execucaoCargaId),
    FOREIGN KEY (arquivo_sha256, arquivo_nome)
        REFERENCES ctl_arquivo_nome(arquivo_sha256, arquivo_nome),
    FOREIGN KEY (particao_id) REFERENCES ctl_particao(particao_id),
    CHECK (release_id = execucaoCargaId)
);

CREATE TABLE IF NOT EXISTS ctl_particao_ativa (
    particao_id TEXT PRIMARY KEY,
    release_id INTEGER NOT NULL UNIQUE,
    ativada_em TEXT NOT NULL,
    FOREIGN KEY (release_id, particao_id)
        REFERENCES ctl_release(release_id, particao_id)
);

CREATE TABLE IF NOT EXISTS ctl_ocorrencia (
    ocorrencia_id INTEGER PRIMARY KEY AUTOINCREMENT,
    execucaoCargaId INTEGER NOT NULL,
    codigo TEXT NOT NULL,
    severidade TEXT NOT NULL CHECK (severidade IN ('info', 'warning', 'error')),
    linhaOrigem INTEGER,
    mensagem TEXT NOT NULL,
    detalhes_json TEXT NOT NULL DEFAULT '{}',
    registrada_em TEXT NOT NULL,
    FOREIGN KEY (execucaoCargaId) REFERENCES ctl_carga(execucaoCargaId)
);
CREATE INDEX IF NOT EXISTS ix_ctl_ocorrencia_execucao
    ON ctl_ocorrencia(execucaoCargaId, severidade, codigo);

CREATE TABLE IF NOT EXISTS ctl_reconciliacao (
    reconciliacao_id INTEGER PRIMARY KEY AUTOINCREMENT,
    execucaoCargaId INTEGER NOT NULL,
    tipo TEXT NOT NULL,
    linhaOrigem INTEGER,
    artigo TEXT,
    quantidade_detalhes INTEGER,
    soma_valor_centavos INTEGER,
    subtotal_valor_centavos INTEGER,
    diferenca_centavos INTEGER,
    status TEXT NOT NULL CHECK (status IN ('conciliada', 'divergente', 'informativa', 'bloqueada')),
    metricas_json TEXT NOT NULL DEFAULT '{}',
    registrada_em TEXT NOT NULL,
    FOREIGN KEY (execucaoCargaId) REFERENCES ctl_carga(execucaoCargaId),
    UNIQUE (execucaoCargaId, tipo, linhaOrigem)
);
CREATE INDEX IF NOT EXISTS ix_ctl_reconciliacao_execucao
    ON ctl_reconciliacao(execucaoCargaId, status, tipo);

CREATE TABLE IF NOT EXISTS fato_item_documento (
    ID TEXT NOT NULL,
    Artigo TEXT NOT NULL,
    Produto TEXT NOT NULL,
    Unidade TEXT NOT NULL,
    QtdTexto TEXT NOT NULL,
    QtdX10000 INTEGER NOT NULL,
    Emissao TEXT NOT NULL,
    Protocolo TEXT NOT NULL,
    NF TEXT NOT NULL,
    ValorTexto TEXT NOT NULL,
    ValorCentavos INTEGER NOT NULL,
    Responsavel TEXT,
    releaseId INTEGER NOT NULL,
    execucaoCargaId INTEGER NOT NULL,
    arquivoSha256 TEXT NOT NULL,
    arquivoNome TEXT NOT NULL,
    linhaOrigem INTEGER NOT NULL CHECK (linhaOrigem > 0),
    PRIMARY KEY (releaseId, arquivoSha256, linhaOrigem),
    FOREIGN KEY (releaseId, execucaoCargaId)
        REFERENCES ctl_release(release_id, execucaoCargaId),
    FOREIGN KEY (arquivoSha256, arquivoNome)
        REFERENCES ctl_arquivo_nome(arquivo_sha256, arquivo_nome),
    FOREIGN KEY (execucaoCargaId) REFERENCES ctl_carga(execucaoCargaId)
);
CREATE INDEX IF NOT EXISTS ix_fato_release_protocolo
    ON fato_item_documento(releaseId, Protocolo, NF);
CREATE INDEX IF NOT EXISTS ix_fato_release_produto_data
    ON fato_item_documento(releaseId, ID, Emissao);

-- O legado tem granularidade, identidade e confiança de data diferentes do XLS atual.
-- Mantê-lo em fatos próprios evita inventar release/partição trimestral para .rel.
CREATE TABLE IF NOT EXISTS ctl_legado_carga (
    load_id INTEGER PRIMARY KEY AUTOINCREMENT,
    arquivo_nome TEXT NOT NULL,
    arquivo_sha256 TEXT NOT NULL UNIQUE,
    classificacao TEXT NOT NULL CHECK (classificacao IN ('vendas_analitico', 'agregado_excluido', 'compras_excluidas')),
    estado TEXT NOT NULL CHECK (estado IN ('processando', 'publicada')),
    linhas INTEGER NOT NULL CHECK (linhas >= 0),
    itens INTEGER NOT NULL CHECK (itens >= 0),
    criada_em TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fato_item_legado (
    arquivo_sha256 TEXT NOT NULL,
    linha_origem INTEGER NOT NULL CHECK (linha_origem > 0),
    load_id INTEGER NOT NULL,
    ci INTEGER NOT NULL CHECK (ci > 0),
    codigo_produto TEXT NOT NULL,
    descricao_produto TEXT NOT NULL,
    unidade TEXT NOT NULL,
    quantidade_x10000 INTEGER NOT NULL,
    data_impressa TEXT NOT NULL,
    data_emissao TEXT NOT NULL,
    confianca_data TEXT NOT NULL CHECK (confianca_data IN ('inferida_por_periodo', 'inferida_suspeita')),
    valor_centavos INTEGER NOT NULL,
    PRIMARY KEY (arquivo_sha256, linha_origem),
    FOREIGN KEY (load_id) REFERENCES ctl_legado_carga(load_id)
);
CREATE INDEX IF NOT EXISTS ix_legado_ci ON fato_item_legado(ci);
CREATE INDEX IF NOT EXISTS ix_legado_data_produto ON fato_item_legado(data_emissao, codigo_produto);

PRAGMA user_version = 4;
