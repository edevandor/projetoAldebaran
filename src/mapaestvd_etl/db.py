from __future__ import annotations

import json
import os
import socket
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import LAYOUT_VERSION, PARSER_VERSION, RULES_VERSION


ACTIVE_STATES = ("recebida", "processando", "validada")
BELEM = ZoneInfo("America/Belem")
SCHEMA_VERSION = 4
FACT_COLUMNS = (
    "ID",
    "Artigo",
    "Produto",
    "Unidade",
    "QtdTexto",
    "QtdX10000",
    "Emissao",
    "Protocolo",
    "NF",
    "ValorTexto",
    "ValorCentavos",
    "Responsavel",
    "releaseId",
    "execucaoCargaId",
    "arquivoSha256",
    "arquivoNome",
    "linhaOrigem",
)
FACT_V2_COLUMNS = (
    "ID",
    "Artigo",
    "Produto",
    "Unidade",
    "QtdTexto",
    "QtdX10000",
    "Emissao",
    "Protocolo",
    "NF",
    "ValorTexto",
    "ValorCentavos",
    "releaseId",
    "execucaoCargaId",
    "arquivoSha256",
    "arquivoNome",
    "linhaOrigem",
)
FACT_V1_COLUMNS = (
    "release_id",
    "execucaoCargaId",
    "arquivo_sha256",
    "arquivo_nome",
    "linhaOrigem",
    "ID",
    "Artigo",
    "Produto",
    "Unidade",
    "Qtd_texto",
    "Qtd_x10000",
    "Emissao",
    "Protocolo",
    "NF",
    "Valor_texto",
    "Valor_centavos",
)


def timestamp_now() -> str:
    return datetime.now(BELEM).isoformat(timespec="seconds")


def process_start_token(pid: int | None = None) -> str | None:
    process_id = pid or os.getpid()
    stat_path = Path(f"/proc/{process_id}/stat")
    try:
        raw = stat_path.read_text(encoding="utf-8")
        tail = raw[raw.rfind(")") + 2 :].split()
        return tail[19]  # field 22 in /proc/PID/stat; protects against PID reuse.
    except (OSError, IndexError, ValueError):
        return None


def connect_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30.0, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


def _execute_sql_script(connection: sqlite3.Connection, script: str) -> None:
    """Execute a SQL file statement-by-statement without implicit commits."""
    pending = ""
    for line in script.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            statement = pending.strip()
            if statement:
                connection.execute(statement)
            pending = ""
    if pending.strip():
        raise RuntimeError("Script SQL terminou com uma instrução incompleta.")


def _migrate_v1_to_latest(
    connection: sqlite3.Connection,
    schema: str,
    views: str,
) -> None:
    old_columns = tuple(row[1] for row in connection.execute("PRAGMA table_info(fato_item_documento)"))
    if old_columns != FACT_V1_COLUMNS:
        raise RuntimeError(
            "Schema v1 do warehouse não corresponde à construção rejeitada conhecida; "
            "migração automática bloqueada para evitar perda ou associação incorreta de dados."
        )

    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("BEGIN IMMEDIATE")
    try:
        for view in (
            "vw_itens_venda",
            "vw_itens_venda_certificada",
            "vw_reconciliacao_mapaestvd",
            "vw_cargas_mapaestvd",
        ):
            connection.execute(f"DROP VIEW IF EXISTS {view}")
        connection.execute("DROP INDEX IF EXISTS ix_fato_release_protocolo")
        connection.execute("DROP INDEX IF EXISTS ix_fato_release_produto_data")
        connection.execute(
            "CREATE TABLE fato_item_documento_v1 AS SELECT * FROM fato_item_documento"
        )
        connection.execute("DROP TABLE fato_item_documento")
        _execute_sql_script(connection, schema)
        connection.execute(
            """INSERT INTO fato_item_documento(
                   ID, Artigo, Produto, Unidade, QtdTexto, QtdX10000, Emissao,
                   Protocolo, NF, ValorTexto, ValorCentavos, Responsavel, releaseId,
                   execucaoCargaId, arquivoSha256, arquivoNome, linhaOrigem
               )
               SELECT ID, Artigo, Produto, Unidade, Qtd_texto, Qtd_x10000, Emissao,
                      Protocolo, NF, Valor_texto, Valor_centavos, NULL, release_id,
                      execucaoCargaId, arquivo_sha256, arquivo_nome, linhaOrigem
               FROM fato_item_documento_v1"""
        )
        connection.execute("DROP TABLE fato_item_documento_v1")
        _execute_sql_script(connection, views)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(
                f"Migração do warehouse deixou {len(violations)} violação(ões) de chave estrangeira."
            )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise
    finally:
        connection.execute("PRAGMA foreign_keys = ON")


def _migrate_v2_to_latest(
    connection: sqlite3.Connection,
    schema: str,
    views: str,
) -> None:
    old_columns = tuple(row[1] for row in connection.execute("PRAGMA table_info(fato_item_documento)"))
    if old_columns != FACT_V2_COLUMNS:
        raise RuntimeError(
            "Schema v2 do warehouse não corresponde ao contrato conhecido; "
            "migração automática bloqueada para evitar perda ou associação incorreta de dados."
        )

    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("BEGIN IMMEDIATE")
    try:
        for view in (
            "vw_itens_venda",
            "vw_itens_venda_certificada",
            "vw_reconciliacao_mapaestvd",
            "vw_cargas_mapaestvd",
        ):
            connection.execute(f"DROP VIEW IF EXISTS {view}")
        connection.execute("DROP INDEX IF EXISTS ix_fato_release_protocolo")
        connection.execute("DROP INDEX IF EXISTS ix_fato_release_produto_data")
        connection.execute(
            "CREATE TABLE fato_item_documento_v2 AS SELECT * FROM fato_item_documento"
        )
        connection.execute("DROP TABLE fato_item_documento")
        _execute_sql_script(connection, schema)
        connection.execute(
            """INSERT INTO fato_item_documento(
                   ID, Artigo, Produto, Unidade, QtdTexto, QtdX10000, Emissao,
                   Protocolo, NF, ValorTexto, ValorCentavos, Responsavel, releaseId,
                   execucaoCargaId, arquivoSha256, arquivoNome, linhaOrigem
               )
               SELECT ID, Artigo, Produto, Unidade, QtdTexto, QtdX10000, Emissao,
                      Protocolo, NF, ValorTexto, ValorCentavos, NULL, releaseId,
                      execucaoCargaId, arquivoSha256, arquivoNome, linhaOrigem
               FROM fato_item_documento_v2"""
        )
        connection.execute("DROP TABLE fato_item_documento_v2")
        _execute_sql_script(connection, views)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(
                f"Migração do warehouse deixou {len(violations)} violação(ões) de chave estrangeira."
            )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise
    finally:
        connection.execute("PRAGMA foreign_keys = ON")


def initialize_database(path: Path, project_root: Path) -> None:
    connection = connect_db(path)
    try:
        current_version = connection.execute("PRAGMA user_version").fetchone()[0]
        if current_version > SCHEMA_VERSION:
            raise RuntimeError(f"Banco usa schema mais novo ({current_version}); atualização do ETL é necessária.")
        schema = (project_root / "sql" / "schema.sql").read_text(encoding="utf-8")
        views = (project_root / "sql" / "views.sql").read_text(encoding="utf-8")
        if current_version == 1:
            _migrate_v1_to_latest(connection, schema, views)
        elif current_version == 2:
            _migrate_v2_to_latest(connection, schema, views)
        else:
            existing_fact = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fato_item_documento'"
            ).fetchone()
            if current_version == 0 and existing_fact:
                raise RuntimeError(
                    "Warehouse sem versão declarada contém uma fato; migração automática bloqueada."
                )
            _execute_sql_script(connection, schema)
            _execute_sql_script(connection, views)
        actual_columns = tuple(
            row[1] for row in connection.execute("PRAGMA table_info(fato_item_documento)")
        )
        if actual_columns != FACT_COLUMNS:
            raise RuntimeError(
                f"Ordem/nomes de fato_item_documento divergiram do contrato: {actual_columns!r}."
            )
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(
                f"Warehouse contém {len(violations)} violação(ões) de chave estrangeira; carga bloqueada."
            )
    finally:
        connection.close()


def register_source(
    connection: sqlite3.Connection,
    *,
    arquivo_sha256: str,
    tamanho_bytes: int,
    landing_path: str,
    arquivo_nome: str,
    caminho_origem: str,
    year: int,
    quarter: int,
    period_start: str,
    period_end: str,
    scope_json: str,
    scope_hash: str,
    empresa: str,
    report_title: str,
    generated_at: str | None,
) -> str:
    partition_id = f"mapaestvd:{year}Q{quarter}:{scope_hash}"
    now = timestamp_now()
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(
            """INSERT INTO ctl_arquivo(arquivo_sha256, tamanho_bytes, landing_path, registrado_em)
               VALUES (?, ?, ?, ?) ON CONFLICT(arquivo_sha256) DO NOTHING""",
            (arquivo_sha256, tamanho_bytes, landing_path, now),
        )
        stored_size = connection.execute(
            "SELECT tamanho_bytes FROM ctl_arquivo WHERE arquivo_sha256 = ?", (arquivo_sha256,)
        ).fetchone()[0]
        if stored_size != tamanho_bytes:
            raise RuntimeError("Mesmo SHA-256 foi associado a tamanhos diferentes.")

        connection.execute(
            """INSERT INTO ctl_arquivo_nome(
                   arquivo_sha256, arquivo_nome, caminho_origem, familia_relatorio,
                   ano, trimestre, periodo_inicio, periodo_fim, base_periodo,
                   escopo_json, empresa_cabecalho, relatorio_cabecalho, gerado_em, registrado_em
               ) VALUES (?, ?, ?, 'MapaEstVd', ?, ?, ?, ?,
                         'rotulo_do_nome_validado_contra_datas_dos_detalhes',
                         ?, ?, ?, ?, ?)
               ON CONFLICT(arquivo_sha256, arquivo_nome) DO UPDATE SET
                   caminho_origem=excluded.caminho_origem""",
            (
                arquivo_sha256,
                arquivo_nome,
                caminho_origem,
                year,
                quarter,
                period_start,
                period_end,
                scope_json,
                empresa,
                report_title,
                generated_at,
                now,
            ),
        )
        connection.execute(
            """INSERT INTO ctl_particao(
                   particao_id, familia_relatorio, ano, trimestre, escopo_hash, escopo_json,
                   periodo_inicio, periodo_fim, cobertura_completa, status_qualidade
               ) VALUES (?, 'MapaEstVd', ?, ?, ?, ?, ?, ?, 0, 'nao_certificada')
               ON CONFLICT(particao_id) DO NOTHING""",
            (partition_id, year, quarter, scope_hash, scope_json, period_start, period_end),
        )
        stored_scope = connection.execute(
            "SELECT escopo_json FROM ctl_particao WHERE particao_id = ?", (partition_id,)
        ).fetchone()[0]
        if stored_scope != scope_json:
            raise RuntimeError("Colisão de particao_id com escopo divergente.")
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise
    return partition_id


def _insert_occurrence(
    connection: sqlite3.Connection,
    execucao_id: int,
    code: str,
    severity: str,
    line: int | None,
    message: str,
    details_json: str = "{}",
) -> None:
    connection.execute(
        """INSERT INTO ctl_ocorrencia(
               execucaoCargaId, codigo, severidade, linhaOrigem, mensagem, detalhes_json, registrada_em
           ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (execucao_id, code, severity, line, message, details_json, timestamp_now()),
    )


def create_attempt(
    connection: sqlite3.Connection,
    *,
    arquivo_sha256: str,
    arquivo_nome: str,
    particao_id: str,
    reprocess: bool,
    replace_existing: bool,
) -> dict[str, Any]:
    """Open one attempt, enforcing idempotency and active-load uniqueness."""
    now = timestamp_now()
    connection.execute("BEGIN IMMEDIATE")
    try:
        active = connection.execute(
            """SELECT execucaoCargaId, estado FROM ctl_carga
               WHERE arquivo_sha256 = ? AND estado IN ('recebida','processando','validada')
               ORDER BY execucaoCargaId DESC LIMIT 1""",
            (arquivo_sha256,),
        ).fetchone()
        if active:
            connection.execute("COMMIT")
            return {"action": "active", "execucaoCargaId": active["execucaoCargaId"], "estado": active["estado"]}

        prior_success = connection.execute(
            """SELECT release_id, particao_id FROM ctl_release
               WHERE arquivo_sha256 = ? AND particao_id = ?
               ORDER BY release_id DESC LIMIT 1""",
            (arquivo_sha256, particao_id),
        ).fetchone()
        if prior_success and not reprocess:
            connection.execute("COMMIT")
            return {"action": "already_published", "release_id": prior_success["release_id"]}

        active_partition = connection.execute(
            """SELECT r.release_id, r.arquivo_sha256, r.arquivo_nome
               FROM ctl_particao_ativa a JOIN ctl_release r USING (release_id)
               WHERE a.particao_id = ?""",
            (particao_id,),
        ).fetchone()
        if active_partition and active_partition["arquivo_sha256"] != arquivo_sha256 and not replace_existing:
            cursor = connection.execute(
                """INSERT INTO ctl_carga(
                       arquivo_sha256, arquivo_nome, dataDeExecucao, estado,
                       parser_version, rules_version, layout_version, falha_em,
                       erro_resumo, particao_id, contagens_json
                   ) VALUES (?, ?, ?, 'falha', ?, ?, ?, ?, ?, ?, '{}')""",
                (
                    arquivo_sha256,
                    arquivo_nome,
                    now,
                    PARSER_VERSION,
                    RULES_VERSION,
                    LAYOUT_VERSION,
                    now,
                    "Partição já tem outra revisão ativa; repetir com --replace-existing-period após revisar o manifesto.",
                    particao_id,
                ),
            )
            run_id = cursor.lastrowid
            _insert_occurrence(
                connection,
                run_id,
                "REVISAO_ATIVA_CONFLITANTE",
                "error",
                None,
                "Uma versão diferente já está ativa para este período/escopo; nenhuma publicação foi feita.",
                json.dumps({"release_ativa": active_partition["release_id"]}, sort_keys=True),
            )
            connection.execute("COMMIT")
            return {"action": "conflict", "execucaoCargaId": run_id}

        cursor = connection.execute(
            """INSERT INTO ctl_carga(
                   arquivo_sha256, arquivo_nome, dataDeExecucao, estado,
                   parser_version, rules_version, layout_version, owner_pid,
                   owner_host, owner_process_start, heartbeat_at, particao_id
               ) VALUES (?, ?, ?, 'processando', ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                arquivo_sha256,
                arquivo_nome,
                now,
                PARSER_VERSION,
                RULES_VERSION,
                LAYOUT_VERSION,
                os.getpid(),
                socket.gethostname(),
                process_start_token(),
                now,
                particao_id,
            ),
        )
        run_id = cursor.lastrowid
        connection.execute("COMMIT")
        return {"action": "started", "execucaoCargaId": run_id, "dataDeExecucao": now}
    except Exception:
        connection.execute("ROLLBACK")
        raise


def update_attempt_paths(
    connection: sqlite3.Connection,
    execucao_id: int,
    *,
    staging_path: str,
    normalized_path: str | None = None,
    counts: dict[str, int] | None = None,
) -> None:
    connection.execute(
        """UPDATE ctl_carga SET staging_path=?, normalized_path=COALESCE(?, normalized_path),
               contagens_json=?, heartbeat_at=? WHERE execucaoCargaId=?""",
        (
            staging_path,
            normalized_path,
            json.dumps(counts or {}, ensure_ascii=False, sort_keys=True),
            timestamp_now(),
            execucao_id,
        ),
    )


def update_source_coverage(
    connection: sqlite3.Connection,
    *,
    arquivo_sha256: str,
    arquivo_nome: str,
    coverage_start: str,
    coverage_end: str,
) -> None:
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(
            """UPDATE ctl_arquivo_nome SET cobertura_inicio=?, cobertura_fim=?, cobertura_completa=0
               WHERE arquivo_sha256=? AND arquivo_nome=?""",
            (coverage_start, coverage_end, arquivo_sha256, arquivo_nome),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise


def save_attempt_analysis(
    connection: sqlite3.Connection,
    execucao_id: int,
    *,
    occurrences: list[dict[str, Any]],
    reconciliations: list[dict[str, Any]],
    counts: dict[str, int],
    staging_path: str,
) -> None:
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(
            """UPDATE ctl_carga SET staging_path=?, contagens_json=?, heartbeat_at=?
               WHERE execucaoCargaId=?""",
            (staging_path, json.dumps(counts, ensure_ascii=False, sort_keys=True), timestamp_now(), execucao_id),
        )
        for item in occurrences:
            _insert_occurrence(
                connection,
                execucao_id,
                item["codigo"],
                item["severidade"],
                item["linhaOrigem"],
                item["mensagem"],
                item["detalhes_json"],
            )
        for item in reconciliations:
            connection.execute(
                """INSERT INTO ctl_reconciliacao(
                       execucaoCargaId, tipo, linhaOrigem, artigo, quantidade_detalhes,
                       soma_valor_centavos, subtotal_valor_centavos, diferenca_centavos,
                       status, metricas_json, registrada_em
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    execucao_id,
                    item["tipo"],
                    item["linhaOrigem"],
                    item["artigo"],
                    item["quantidade_detalhes"],
                    item["soma_valor_centavos"],
                    item["subtotal_valor_centavos"],
                    item["diferenca_centavos"],
                    item["status"],
                    item["metricas_json"],
                    timestamp_now(),
                ),
            )
        connection.execute(
            """INSERT INTO ctl_reconciliacao(
                   execucaoCargaId, tipo, linhaOrigem, quantidade_detalhes, status,
                   metricas_json, registrada_em
               ) VALUES (?, 'resumo_execucao', NULL, ?, ?, ?, ?)""",
            (
                execucao_id,
                counts.get("detalhes_validos", 0),
                "divergente" if counts.get("divergencias_subtotal", 0) else "informativa",
                json.dumps(counts, ensure_ascii=False, sort_keys=True),
                timestamp_now(),
            ),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise


def set_attempt_state(
    connection: sqlite3.Connection,
    execucao_id: int,
    state: str,
    *,
    error: str | None = None,
    failure_time: str | None = None,
) -> None:
    if state not in {"recebida", "processando", "validada", "publicada", "falha"}:
        raise ValueError(f"Estado inválido: {state}")
    now = timestamp_now()
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(
            """UPDATE ctl_carga SET estado=?, erro_resumo=?, falha_em=?, heartbeat_at=?
               WHERE execucaoCargaId=?""",
            (state, error, failure_time or (now if state == "falha" else None), now, execucao_id),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise


def record_attempt_occurrence(
    connection: sqlite3.Connection,
    execucao_id: int,
    *,
    code: str,
    severity: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> None:
    connection.execute("BEGIN IMMEDIATE")
    try:
        _insert_occurrence(
            connection,
            execucao_id,
            code,
            severity,
            None,
            message,
            json.dumps(details or {}, ensure_ascii=False, sort_keys=True),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise


def publish_release(
    connection: sqlite3.Connection,
    *,
    execucao_id: int,
    particao_id: str,
    arquivo_sha256: str,
    arquivo_nome: str,
    coverage_start: str,
    coverage_end: str,
    coverage_complete: bool,
    facts: list[dict[str, Any]],
    normalized_path: str,
    divergences: int,
    replace_existing: bool,
    fault_hook: Any = None,
) -> None:
    """Atomically retain the immutable release and switch the active pointer."""
    now = timestamp_now()
    status_quality = "divergente" if divergences else "nao_certificada"
    connection.execute("BEGIN IMMEDIATE")
    try:
        state_row = connection.execute(
            "SELECT estado FROM ctl_carga WHERE execucaoCargaId=?", (execucao_id,)
        ).fetchone()
        if not state_row or state_row["estado"] != "validada":
            raise RuntimeError("Só uma execução validada pode ser publicada.")
        existing = connection.execute(
            """SELECT r.release_id, r.arquivo_sha256 FROM ctl_particao_ativa a
               JOIN ctl_release r USING (release_id) WHERE a.particao_id=?""",
            (particao_id,),
        ).fetchone()
        if existing and existing["arquivo_sha256"] != arquivo_sha256 and not replace_existing:
            raise RuntimeError("A partição recebeu outra revisão durante a preparação; publicação abortada.")
        if existing and existing["arquivo_sha256"] == arquivo_sha256 and not replace_existing:
            # Explicit reprocessing of an active source is itself the replacement authority.
            pass

        connection.execute(
            """INSERT INTO ctl_release(
                   release_id, execucaoCargaId, particao_id, arquivo_sha256, arquivo_nome,
                   publicada_em, cobertura_inicio, cobertura_fim, cobertura_completa,
                   quantidade_detalhes, divergencias_subtotal, status_qualidade, parquet_path
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                execucao_id,
                execucao_id,
                particao_id,
                arquivo_sha256,
                arquivo_nome,
                now,
                coverage_start,
                coverage_end,
                int(coverage_complete),
                len(facts),
                divergences,
                status_quality,
                normalized_path,
            ),
        )
        connection.executemany(
            """INSERT INTO fato_item_documento(
                   ID, Artigo, Produto, Unidade, QtdTexto, QtdX10000, Emissao,
                   Protocolo, NF, ValorTexto, ValorCentavos, Responsavel, releaseId,
                   execucaoCargaId, arquivoSha256, arquivoNome, linhaOrigem
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    item["ID"],
                    item["Artigo"],
                    item["Produto"],
                    item["Unidade"],
                    item["QtdTexto"],
                    item["QtdX10000"],
                    item["Emissao"],
                    item["Protocolo"],
                    item["NF"],
                    item["ValorTexto"],
                    item["ValorCentavos"],
                    item["Responsavel"],
                    item["releaseId"],
                    item["execucaoCargaId"],
                    item["arquivoSha256"],
                    item["arquivoNome"],
                    item["linhaOrigem"],
                )
                for item in facts
            ],
        )
        if fault_hook:
            fault_hook("after_facts_insert")
        connection.execute(
            """INSERT INTO ctl_particao_ativa(particao_id, release_id, ativada_em)
               VALUES (?, ?, ?)
               ON CONFLICT(particao_id) DO UPDATE SET
                   release_id=excluded.release_id, ativada_em=excluded.ativada_em""",
            (particao_id, execucao_id, now),
        )
        connection.execute(
            """UPDATE ctl_particao SET cobertura_inicio=?, cobertura_fim=?,
                   cobertura_completa=?, status_qualidade=? WHERE particao_id=?""",
            (coverage_start, coverage_end, int(coverage_complete), status_quality, particao_id),
        )
        connection.execute(
            "UPDATE ctl_carga SET estado='publicada', erro_resumo=NULL, heartbeat_at=? WHERE execucaoCargaId=?",
            (now, execucao_id),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise


def recover_interrupted_attempts(connection: sqlite3.Connection) -> list[int]:
    """Mark runs failed only when their local owner process is verifiably gone."""
    local_host = socket.gethostname()
    recovered: list[int] = []
    rows = connection.execute(
        """SELECT execucaoCargaId, owner_pid, owner_host, owner_process_start
           FROM ctl_carga WHERE estado IN ('recebida','processando','validada')"""
    ).fetchall()
    for row in rows:
        pid = row["owner_pid"]
        owner_host = row["owner_host"]
        stored_start = row["owner_process_start"]
        if not pid or owner_host != local_host or stored_start is None:
            continue
        current_start = process_start_token(pid)
        try:
            os.kill(pid, 0)
            if current_start is None:
                continue  # Cannot prove whether a reused or inaccessible PID owns the run.
            alive = current_start == stored_start
        except ProcessLookupError:
            alive = False
        except PermissionError:
            continue
        if alive:
            continue
        now = timestamp_now()
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute(
                """UPDATE ctl_carga SET estado='falha', falha_em=?, heartbeat_at=?,
                       erro_resumo='Execução interrompida; nova tentativa exigirá novo execucaoCargaId.'
                   WHERE execucaoCargaId=? AND estado IN ('recebida','processando','validada')""",
                (now, now, row["execucaoCargaId"]),
            )
            _insert_occurrence(
                connection,
                row["execucaoCargaId"],
                "EXECUCAO_INTERROMPIDA_RECUPERADA",
                "error",
                None,
                "O processo proprietário não está mais ativo; a revisão anterior permaneceu intacta.",
            )
            connection.execute("COMMIT")
            recovered.append(row["execucaoCargaId"])
        except Exception:
            connection.execute("ROLLBACK")
            raise
    return recovered


def integrity_report(connection: sqlite3.Connection) -> dict[str, Any]:
    integrity = [row[0] for row in connection.execute("PRAGMA integrity_check").fetchall()]
    foreign_keys = [tuple(row) for row in connection.execute("PRAGMA foreign_key_check").fetchall()]
    active = connection.execute(
        """SELECT a.particao_id, a.release_id, r.arquivo_sha256, r.arquivo_nome,
                  r.quantidade_detalhes, r.parquet_path, r.status_qualidade,
                  r.cobertura_inicio, r.cobertura_fim, r.cobertura_completa
           FROM ctl_particao_ativa a JOIN ctl_release r USING (release_id)
           ORDER BY a.particao_id"""
    ).fetchall()
    active_rows = []
    for row in active:
        fact_count = connection.execute(
            "SELECT COUNT(*) FROM fato_item_documento WHERE releaseId=?", (row["release_id"],)
        ).fetchone()[0]
        bad_lineage = connection.execute(
            """SELECT COUNT(*) FROM fato_item_documento
               WHERE releaseId=? AND (arquivoSha256 IS NULL OR linhaOrigem IS NULL OR execucaoCargaId IS NULL)""",
            (row["release_id"],),
        ).fetchone()[0]
        active_rows.append(
            {
                "release_id": row["release_id"],
                "arquivo_nome": row["arquivo_nome"],
                "arquivo_sha256": row["arquivo_sha256"],
                "expected_rows": row["quantidade_detalhes"],
                "fact_rows": fact_count,
                "bad_lineage": bad_lineage,
                "parquet_path": row["parquet_path"],
                "quality": row["status_qualidade"],
                "coverage_start": row["cobertura_inicio"],
                "coverage_end": row["cobertura_fim"],
                "coverage_complete": bool(row["cobertura_completa"]),
            }
        )
    return {"integrity": integrity, "foreign_keys": foreign_keys, "active_releases": active_rows}
