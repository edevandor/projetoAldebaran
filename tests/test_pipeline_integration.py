from __future__ import annotations

import shutil
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from mapaestvd_etl.db import FACT_COLUMNS, BELEM, connect_db, initialize_database
import mapaestvd_etl.pipeline as pipeline
from mapaestvd_etl.pipeline import load_all, verify_database
from mapaestvd_etl.storage import retention_candidates

from conftest import make_xls


PROJECT = Path(__file__).resolve().parents[1]


def make_project(tmp_path: Path, *, detail_value: float = 1.24) -> Path:
    root = tmp_path / "project"
    (root / "data" / "raw" / "MapaEstVd").mkdir(parents=True)
    shutil.copytree(PROJECT / "sql", root / "sql")
    make_xls(
        root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ1A2026.Xls",
        subtotal_value=detail_value,
        detail_value=detail_value,
    )
    return root


def _db(root: Path):
    return connect_db(root / "data" / "warehouse" / "analytics.sqlite")


def test_pipeline_publishes_then_idempotently_skips_same_hash(tmp_path):
    root = make_project(tmp_path)

    first = load_all(root)
    second = load_all(root)
    verified = verify_database(root)

    assert first["published"] == 1 and first["failed"] == 0
    assert first["results"][0]["rows"] == 1
    assert second["published"] == 0 and second["skipped"] == 1
    assert verified["ok"]
    assert verified["active_view_rows"] == 1
    assert verified["sources"][0]["active"]
    connection = _db(root)
    try:
        assert connection.execute("SELECT COUNT(*) FROM fato_item_documento").fetchone()[0] == 1
        fact_columns = tuple(row[1] for row in connection.execute("PRAGMA table_info(fato_item_documento)"))
        assert fact_columns == FACT_COLUMNS
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 4
        view_columns = tuple(row[1] for row in connection.execute("PRAGMA table_info(vw_itens_venda)"))
        assert view_columns[:17] == (
            "ID", "Artigo", "Produto", "Un.", "Qtd.", "QtdX10000", "Emissão", "Protocolo",
            "NF", "Valor", "ValorCentavos", "Responsavel", "releaseId", "execucaoCargaId",
            "arquivoSha256", "arquivoNome", "linhaOrigem",
        )
        row = connection.execute(
            """SELECT ID, Artigo, Produto, Unidade, QtdTexto, QtdX10000, Emissao,
                      Protocolo, NF, ValorTexto, ValorCentavos, Responsavel, releaseId,
                      execucaoCargaId, arquivoSha256, arquivoNome, linhaOrigem
               FROM fato_item_documento"""
        ).fetchone()
        assert tuple(row[:12]) == (
            "123", "TESTE", "PRODUTO TESTE", "UN", "1.2500", 12500,
            "2026-01-15", "P-1", "N-1", "1.24", 124, "TESTE",
        )
        assert tuple(row[12:]) == (1, 1, row[14], "MapaEstVdQ1A2026", 7)
        assert len(row[14]) == 64
        row = connection.execute('SELECT "Qtd.", "Valor", arquivoSha256, linhaOrigem FROM vw_itens_venda').fetchone()
        assert row[0] == "1.2500"
        assert row[1] == "1.24"
        assert len(row[2]) == 64 and row[3] == 7
        staging = connection.execute("SELECT staging_path FROM ctl_carga WHERE estado='publicada'").fetchone()[0]
        connection.close()
        import pyarrow.parquet as pq

        stage_table = pq.read_table(root / staging)
        assert "ProdutoTextoOriginal" in stage_table.column_names
        assert stage_table.num_rows == 10
    finally:
        try:
            connection.close()
        except Exception:
            pass


def test_schema_v1_migration_reorders_fact_and_preserves_loaded_data(tmp_path):
    root = make_project(tmp_path)
    assert load_all(root)["published"] == 1
    database = root / "data" / "warehouse" / "analytics.sqlite"
    connection = _db(root)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        # Drop the history view before its current-sales view dependency.
        for view in (
            "vw_historico_comercial",
            "vw_itens_venda",
            "vw_itens_venda_certificada",
            "vw_reconciliacao_mapaestvd",
            "vw_cargas_mapaestvd",
        ):
            connection.execute(f"DROP VIEW IF EXISTS {view}")
        connection.execute("DROP INDEX IF EXISTS ix_fato_release_protocolo")
        connection.execute("DROP INDEX IF EXISTS ix_fato_release_produto_data")
        connection.execute("ALTER TABLE fato_item_documento RENAME TO fato_item_documento_v2")
        connection.execute(
            """CREATE TABLE fato_item_documento (
                   release_id INTEGER NOT NULL,
                   execucaoCargaId INTEGER NOT NULL,
                   arquivo_sha256 TEXT NOT NULL,
                   arquivo_nome TEXT NOT NULL,
                   linhaOrigem INTEGER NOT NULL,
                   ID TEXT NOT NULL,
                   Artigo TEXT NOT NULL,
                   Produto TEXT NOT NULL,
                   Unidade TEXT NOT NULL,
                   Qtd_texto TEXT NOT NULL,
                   Qtd_x10000 INTEGER NOT NULL,
                   Emissao TEXT NOT NULL,
                   Protocolo TEXT NOT NULL,
                   NF TEXT NOT NULL,
                   Valor_texto TEXT NOT NULL,
                   Valor_centavos INTEGER NOT NULL,
                   PRIMARY KEY (release_id, arquivo_sha256, linhaOrigem),
                   FOREIGN KEY (release_id, execucaoCargaId)
                       REFERENCES ctl_release(release_id, execucaoCargaId),
                   FOREIGN KEY (arquivo_sha256, arquivo_nome)
                       REFERENCES ctl_arquivo_nome(arquivo_sha256, arquivo_nome),
                   FOREIGN KEY (execucaoCargaId) REFERENCES ctl_carga(execucaoCargaId)
               )"""
        )
        connection.execute(
            """INSERT INTO fato_item_documento(
                   release_id, execucaoCargaId, arquivo_sha256, arquivo_nome, linhaOrigem,
                   ID, Artigo, Produto, Unidade, Qtd_texto, Qtd_x10000, Emissao,
                   Protocolo, NF, Valor_texto, Valor_centavos
               )
               SELECT releaseId, execucaoCargaId, arquivoSha256, arquivoNome, linhaOrigem,
                      ID, Artigo, Produto, Unidade, QtdTexto, QtdX10000, Emissao,
                      Protocolo, NF, ValorTexto, ValorCentavos
               FROM fato_item_documento_v2"""
        )
        connection.execute("DROP TABLE fato_item_documento_v2")
        connection.execute("PRAGMA user_version = 1")
        connection.execute("COMMIT")
        connection.execute("PRAGMA foreign_keys = ON")
    finally:
        connection.close()

    initialize_database(database, root)
    connection = _db(root)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 4
        assert tuple(row[1] for row in connection.execute("PRAGMA table_info(fato_item_documento)")) == FACT_COLUMNS
        migrated = connection.execute(
            """SELECT ID, QtdTexto, QtdX10000, ValorTexto, ValorCentavos,
                      Responsavel, linhaOrigem
               FROM fato_item_documento"""
        ).fetchone()
        assert tuple(migrated) == ("123", "1.2500", 12500, "1.24", 124, None, 7)
        assert connection.execute("SELECT COUNT(*) FROM vw_itens_venda").fetchone()[0] == 1
    finally:
        connection.close()


def test_schema_v2_migration_adds_null_responsible_and_preserves_historical_facts(tmp_path):
    root = make_project(tmp_path)
    assert load_all(root)["published"] == 1
    database = root / "data" / "warehouse" / "analytics.sqlite"
    connection = _db(root)
    try:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("BEGIN IMMEDIATE")
        # Drop the history view before its current-sales view dependency.
        for view in (
            "vw_historico_comercial",
            "vw_itens_venda",
            "vw_itens_venda_certificada",
            "vw_reconciliacao_mapaestvd",
            "vw_cargas_mapaestvd",
        ):
            connection.execute(f"DROP VIEW IF EXISTS {view}")
        connection.execute("DROP INDEX IF EXISTS ix_fato_release_protocolo")
        connection.execute("DROP INDEX IF EXISTS ix_fato_release_produto_data")
        connection.execute("ALTER TABLE fato_item_documento RENAME TO fato_item_documento_v3")
        connection.execute(
            """CREATE TABLE fato_item_documento (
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
               )"""
        )
        connection.execute(
            """INSERT INTO fato_item_documento(
                   ID, Artigo, Produto, Unidade, QtdTexto, QtdX10000, Emissao,
                   Protocolo, NF, ValorTexto, ValorCentavos, releaseId,
                   execucaoCargaId, arquivoSha256, arquivoNome, linhaOrigem
               )
               SELECT ID, Artigo, Produto, Unidade, QtdTexto, QtdX10000, Emissao,
                      Protocolo, NF, ValorTexto, ValorCentavos, releaseId,
                      execucaoCargaId, arquivoSha256, arquivoNome, linhaOrigem
               FROM fato_item_documento_v3"""
        )
        connection.execute("DROP TABLE fato_item_documento_v3")
        connection.execute("PRAGMA user_version = 2")
        connection.execute("COMMIT")
        connection.execute("PRAGMA foreign_keys = ON")
    finally:
        connection.close()

    initialize_database(database, root)
    connection = _db(root)
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 4
        assert tuple(row[1] for row in connection.execute("PRAGMA table_info(fato_item_documento)")) == FACT_COLUMNS
        assert connection.execute("SELECT COUNT(*) FROM fato_item_documento").fetchone()[0] == 1
        migrated = connection.execute(
            """SELECT ID, QtdTexto, QtdX10000, ValorTexto, ValorCentavos,
                      Responsavel, releaseId, arquivoSha256, linhaOrigem
               FROM fato_item_documento"""
        ).fetchone()
        assert tuple(migrated[:7]) == ("123", "1.2500", 12500, "1.24", 124, None, 1)
        assert len(migrated[7]) == 64
        assert migrated[8] == 7
        view_columns = tuple(row[1] for row in connection.execute("PRAGMA table_info(vw_itens_venda)"))
        assert view_columns[:17] == (
            "ID", "Artigo", "Produto", "Un.", "Qtd.", "QtdX10000", "Emissão", "Protocolo",
            "NF", "Valor", "ValorCentavos", "Responsavel", "releaseId", "execucaoCargaId",
            "arquivoSha256", "arquivoNome", "linhaOrigem",
        )
        assert connection.execute("SELECT Responsavel FROM vw_itens_venda").fetchone()[0] is None
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_new_hash_for_same_period_requires_explicit_replacement(tmp_path):
    root = make_project(tmp_path)
    first = load_all(root)
    assert first["published"] == 1
    connection = _db(root)
    old_release = connection.execute("SELECT release_id FROM ctl_particao_ativa").fetchone()[0]
    connection.close()

    make_xls(
        root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ1A2026.Xls",
        subtotal_value=2.35,
        detail_value=2.35,
    )
    blocked = load_all(root)
    connection = _db(root)
    try:
        assert blocked["failed"] == 1
        assert connection.execute("SELECT release_id FROM ctl_particao_ativa").fetchone()[0] == old_release
        assert connection.execute("SELECT COUNT(*) FROM vw_itens_venda").fetchone()[0] == 1
    finally:
        connection.close()

    replaced = load_all(root, replace_existing=True)
    connection = _db(root)
    try:
        assert replaced["published"] == 1
        assert connection.execute("SELECT COUNT(*) FROM ctl_release").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM fato_item_documento").fetchone()[0] == 2
        assert connection.execute('SELECT "Valor" FROM vw_itens_venda').fetchone()[0] == "2.35"
        assert connection.execute("SELECT COUNT(*) FROM vw_itens_venda").fetchone()[0] == 1
    finally:
        connection.close()


def test_failed_publication_rolls_back_active_pointer_and_retains_previous_release(tmp_path):
    root = make_project(tmp_path)
    assert load_all(root)["published"] == 1
    connection = _db(root)
    old_release = connection.execute("SELECT release_id FROM ctl_particao_ativa").fetchone()[0]
    connection.close()

    make_xls(
        root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ1A2026.Xls",
        subtotal_value=3.45,
        detail_value=3.45,
    )

    def fail_after_fact_insert(point: str) -> None:
        if point == "after_facts_insert":
            raise RuntimeError("regression failpoint")

    failed = load_all(root, replace_existing=True, fault_hook=fail_after_fact_insert)
    assert failed["failed"] == 1
    connection = _db(root)
    try:
        assert connection.execute("SELECT release_id FROM ctl_particao_ativa").fetchone()[0] == old_release
        assert connection.execute("SELECT COUNT(*) FROM ctl_release").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM fato_item_documento").fetchone()[0] == 1
        failed_run = connection.execute(
            "SELECT execucaoCargaId FROM ctl_carga WHERE estado='falha' ORDER BY execucaoCargaId DESC LIMIT 1"
        ).fetchone()[0]
        connection.execute(
            "UPDATE ctl_carga SET falha_em='2026-09-01T12:00:00-03:00' WHERE execucaoCargaId=?",
            (failed_run,),
        )
        candidates = retention_candidates(
            connection,
            root,
            now=datetime(2026, 11, 2, 12, 0, tzinfo=BELEM),
            retention_days=30,
        )
        candidate_ids = {item["execucaoCargaId"] for item in candidates}
        assert failed_run in candidate_ids
        candidate_paths = [path for item in candidates for path in item["files"]]
        assert candidate_paths
        assert all(path.suffix == ".parquet" for path in candidate_paths)
        assert (root / "data" / "landing" / "mapaestvd").exists()
    finally:
        connection.close()


def test_all_discovered_quarters_load_to_separate_active_partitions(tmp_path):
    root = make_project(tmp_path)
    make_xls(
        root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ2A2026.Xls",
        subtotal_value=2.35,
        detail_value=2.35,
        emission_date=date(2026, 4, 15),
    )

    loaded = load_all(root)
    repeated = load_all(root)
    verified = verify_database(root)
    connection = _db(root)
    try:
        assert loaded["discovered"] == 2
        assert loaded["published"] == 2 and loaded["failed"] == 0
        assert repeated["published"] == 0 and repeated["skipped"] == 2
        assert connection.execute("SELECT COUNT(*) FROM ctl_particao_ativa").fetchone()[0] == 2
        assert connection.execute("SELECT COUNT(*) FROM vw_itens_venda").fetchone()[0] == 2
        assert connection.execute(
            "SELECT COUNT(*) FROM vw_itens_venda WHERE statusQualidade='nao_certificada'"
        ).fetchone()[0] == 2
        assert verified["ok"]
    finally:
        connection.close()


def test_byte_identical_file_with_conflicting_quarter_label_is_parsed_not_skipped(tmp_path):
    root = make_project(tmp_path)
    q1_path = root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ1A2026.Xls"
    q2_path = root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ2A2026.Xls"
    shutil.copy2(q1_path, q2_path)

    result = load_all(root)
    connection = _db(root)
    try:
        by_name = {item["file"]: item for item in result["results"]}
        assert result["discovered"] == 2
        assert by_name[q1_path.name]["action"] == "published"
        assert by_name[q2_path.name]["action"] == "failed"
        assert "fora do trimestre" in by_name[q2_path.name]["error"]
        assert connection.execute("SELECT COUNT(*) FROM vw_itens_venda").fetchone()[0] == 1
        failed_stage = connection.execute(
            "SELECT staging_path FROM ctl_carga WHERE arquivo_nome='MapaEstVdQ2A2026'"
        ).fetchone()[0]
        assert (root / failed_stage).is_file()
    finally:
        connection.close()


def test_invalid_source_preflight_does_not_abort_other_files_in_batch(tmp_path):
    root = make_project(tmp_path)
    q1_path = root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ1A2026.Xls"
    q1_path.write_bytes(b"not an XLS workbook")
    make_xls(
        root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ2A2026.Xls",
        subtotal_value=2.35,
        detail_value=2.35,
        emission_date=date(2026, 4, 15),
    )

    result = load_all(root)
    connection = _db(root)
    try:
        by_name = {item["file"]: item for item in result["results"]}
        assert result["discovered"] == 2
        assert by_name[q1_path.name]["action"] == "failed"
        assert by_name[q1_path.name]["stage"] == "preflight"
        assert by_name["MapaEstVdQ2A2026.Xls"]["action"] == "published"
        assert connection.execute("SELECT COUNT(*) FROM vw_itens_venda").fetchone()[0] == 1
    finally:
        connection.close()


def test_failed_replacement_does_not_change_coverage_of_active_release(tmp_path):
    root = make_project(tmp_path)
    assert load_all(root)["published"] == 1
    connection = _db(root)
    old_release = connection.execute("SELECT release_id FROM ctl_particao_ativa").fetchone()[0]
    old_coverage = connection.execute("SELECT coberturaInicio, coberturaFim FROM vw_itens_venda").fetchone()
    connection.close()

    make_xls(
        root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ1A2026.Xls",
        subtotal_value=2.35,
        detail_value=2.35,
        emission_date=date(2026, 2, 15),
    )

    def fail_after_fact_insert(point: str) -> None:
        if point == "after_facts_insert":
            raise RuntimeError("coverage rollback regression")

    failed = load_all(root, replace_existing=True, fault_hook=fail_after_fact_insert)
    connection = _db(root)
    try:
        current = connection.execute("SELECT coberturaInicio, coberturaFim FROM vw_itens_venda").fetchone()
        assert failed["failed"] == 1
        assert connection.execute("SELECT release_id FROM ctl_particao_ativa").fetchone()[0] == old_release
        assert tuple(current) == tuple(old_coverage)
    finally:
        connection.close()


def test_reprocessing_historical_hash_requires_explicit_period_replacement(tmp_path):
    root = make_project(tmp_path)
    raw_path = root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ1A2026.Xls"
    old_bytes = raw_path.read_bytes()
    assert load_all(root)["published"] == 1

    make_xls(raw_path, subtotal_value=2.35, detail_value=2.35)
    assert load_all(root, replace_existing=True)["published"] == 1
    newer_release = _db(root)
    new_id = newer_release.execute("SELECT release_id FROM ctl_particao_ativa").fetchone()[0]
    newer_release.close()
    raw_path.write_bytes(old_bytes)

    blocked = load_all(root, reprocess=True)
    connection = _db(root)
    try:
        assert blocked["results"][0]["action"] == "conflict"
        assert connection.execute("SELECT release_id FROM ctl_particao_ativa").fetchone()[0] == new_id
    finally:
        connection.close()

    explicit = load_all(root, reprocess=True, replace_existing=True)
    connection = _db(root)
    try:
        assert explicit["published"] == 1
        assert connection.execute("SELECT COUNT(*) FROM ctl_release").fetchone()[0] == 3
        assert connection.execute('SELECT "Valor" FROM vw_itens_venda').fetchone()[0] == "1.24"
    finally:
        connection.close()


def test_parser_reads_verified_landing_copy_if_raw_source_changes_mid_load(tmp_path, monkeypatch):
    root = make_project(tmp_path)
    raw_path = root / "data" / "raw" / "MapaEstVd" / "MapaEstVdQ1A2026.Xls"
    original_bytes = raw_path.read_bytes()
    alternate_path = tmp_path / "alternate.Xls"
    make_xls(alternate_path, subtotal_value=9.99, detail_value=9.99)
    alternate_bytes = alternate_path.read_bytes()
    parse_original = pipeline.parse_workbook

    def mutate_raw_then_parse(verified_source, *args, **kwargs):
        assert verified_source.path.name == "original.Xls"
        assert "landing" in verified_source.path.parts
        raw_path.write_bytes(alternate_bytes)
        return parse_original(verified_source, *args, **kwargs)

    monkeypatch.setattr(pipeline, "parse_workbook", mutate_raw_then_parse)
    try:
        loaded = load_all(root)
    finally:
        raw_path.write_bytes(original_bytes)

    connection = _db(root)
    try:
        assert loaded["published"] == 1
        assert connection.execute('SELECT "Valor" FROM vw_itens_venda').fetchone()[0] == "1.24"
        assert verify_database(root)["ok"]
    finally:
        connection.close()


def test_post_commit_manifest_error_does_not_report_published_load_as_failure(tmp_path, monkeypatch):
    root = make_project(tmp_path)
    write_manifest = pipeline.write_manifest

    def fail_only_final_manifest(path, payload):
        if payload["state"] == "publicada":
            raise OSError("simulated manifest filesystem error")
        return write_manifest(path, payload)

    monkeypatch.setattr(pipeline, "write_manifest", fail_only_final_manifest)
    result = load_all(root)
    connection = _db(root)
    try:
        assert result["published"] == 1 and result["failed"] == 0
        assert result["results"][0]["manifest_warning"]
        assert connection.execute("SELECT estado FROM ctl_carga").fetchone()[0] == "publicada"
        assert connection.execute(
            "SELECT COUNT(*) FROM ctl_ocorrencia WHERE codigo='MANIFESTO_POS_PUBLICACAO_FALHOU'"
        ).fetchone()[0] == 1
    finally:
        connection.close()


def test_verify_detects_parquet_content_drift_from_sqlite(tmp_path):
    root = make_project(tmp_path)
    assert load_all(root)["published"] == 1
    connection = _db(root)
    parquet_path = root / connection.execute("SELECT parquet_path FROM ctl_release").fetchone()[0]
    connection.close()

    table = pq.read_table(parquet_path)
    index = table.schema.get_field_index("Valor")
    table = table.set_column(index, "Valor", pa.array([Decimal("9.99")], type=pa.decimal128(18, 2)))
    pq.write_table(table, parquet_path, compression="zstd")

    report = verify_database(root)
    assert not report["ok"]
    assert not report["sources"][0]["parquet_matches_database"]
