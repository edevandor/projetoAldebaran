from __future__ import annotations

import json
import sqlite3
from datetime import date
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import duckdb
import pyarrow.parquet as pq

from . import LAYOUT_VERSION, PARSER_VERSION, RULES_VERSION
from .db import (
    connect_db,
    create_attempt,
    initialize_database,
    integrity_report,
    publish_release,
    record_attempt_occurrence,
    recover_interrupted_attempts,
    register_source,
    save_attempt_analysis,
    set_attempt_state,
    timestamp_now,
    update_attempt_paths,
    update_source_coverage,
)
from .discovery import SourceFile, discover_sources
from .parser import ParseError, ParsedWorkbook, inspect_source_header, parse_workbook, write_staging_parquet
from .storage import (
    attempt_paths,
    preserve_original,
    relative_to_project,
    sha256_file,
    write_manifest,
    write_occurrences_parquet,
)


class PipelineError(RuntimeError):
    pass


def _manifest_payload(
    *,
    parsed: ParsedWorkbook | None,
    source: SourceFile,
    sha256: str,
    execucao_id: int,
    data_execucao: str,
    state: str,
    paths: dict[str, Path],
    project_root: Path,
    error: str | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "manifest_version": 1,
        "report_family": "MapaEstVd",
        "arquivoNome": Path(source.filename).stem,
        "arquivoSha256": sha256,
        "source_path": relative_to_project(source.path, project_root),
        "execucaoCargaId": execucao_id,
        "dataDeExecucao": data_execucao,
        "state": state,
        "period_label": {
            "year": source.year,
            "quarter": source.quarter,
            "start": source.period_start.isoformat(),
            "end": source.period_end.isoformat(),
            "basis": "label do nome validado contra as datas de emissão dos detalhes",
            "coverage_completeness": "unknown; interval is observed detail min/max only",
        },
        "parser_version": PARSER_VERSION,
        "rules_version": RULES_VERSION,
        "layout_version": LAYOUT_VERSION,
        "artifacts": {
            "staging_parquet": relative_to_project(paths["staging"], project_root),
            "normalized_parquet": relative_to_project(paths["normalized"], project_root)
            if paths["normalized"].exists()
            else None,
            "quarantine_parquet": relative_to_project(paths["quarantine"], project_root)
            if paths["quarantine"].exists()
            else None,
        },
        "error": error,
    }
    if parsed:
        payload.update(
            {
                "source_header": {
                    "company": parsed.company,
                    "report_title": parsed.report_title,
                    "generated_at_local_unzoned": parsed.generated_at,
                    "scope_json": json.loads(parsed.scope_json),
                },
                "observed_emission_coverage": {
                    "start": parsed.coverage_start.isoformat(),
                    "end": parsed.coverage_end.isoformat(),
                    "complete": parsed.coverage_complete,
                },
                "counts": parsed.counts,
                "reconciliation": {
                    "article_subtotals": len(parsed.reconciliations),
                    "divergent_subtotals": parsed.counts.get("divergencias_subtotal", 0),
                },
            }
        )
    return payload


def _write_normalized_with_duckdb(staging: Path, normalized: Path) -> list[dict[str, Any]]:
    """Conform the typed staging Parquet through DuckDB and read candidate rows back."""
    normalized.parent.mkdir(parents=True, exist_ok=True)
    temp = normalized.with_suffix(normalized.suffix + ".tmp")
    if temp.exists():
        temp.unlink()
    connection = duckdb.connect(database=":memory:")
    try:
        staging_literal = "'" + str(staging).replace("'", "''") + "'"
        connection.execute(f"CREATE VIEW stage_rows AS SELECT * FROM read_parquet({staging_literal})")
        query = """SELECT
                       linhaOrigem,
                       arquivo_sha256,
                       execucaoCargaId,
                       ID,
                       Artigo,
                       Produto,
                       Responsavel,
                       Unidade,
                       CAST(Qtd AS DECIMAL(18,4)) AS Qtd,
                       Emissao,
                       Protocolo,
                       NF,
                       CAST(Valor AS DECIMAL(18,2)) AS Valor
                   FROM stage_rows
                   WHERE classificacao = 'detail'
                   ORDER BY linhaOrigem"""
        connection.execute(
            f"COPY ({query}) TO '{str(temp).replace(chr(39), chr(39) * 2)}' "
            "(FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)"
        )
        if not temp.is_file():
            raise PipelineError("DuckDB não produziu o Parquet normalizado.")
        table = pq.read_table(temp)
        records = table.to_pylist()
        temp.replace(normalized)
        if table.schema.field("Qtd").type.scale != 4 or table.schema.field("Valor").type.scale != 2:
            raise PipelineError("Escalas DECIMAL do Parquet normalizado divergiram do contrato.")
        return records
    finally:
        connection.close()
        temp.unlink(missing_ok=True)


def _candidate_facts(records: list[dict[str, Any]], filename: str) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for row in records:
        identity = (row["arquivo_sha256"], int(row["linhaOrigem"]))
        if identity in seen:
            raise PipelineError("DuckDB encontrou identidade técnica de linha duplicada.")
        seen.add(identity)
        quantity = row["Qtd"]
        amount = row["Valor"]
        if not isinstance(quantity, Decimal) or not isinstance(amount, Decimal):
            raise PipelineError("DuckDB não retornou Qtd/Valor como DECIMAL exato.")
        facts.append(
            {
                "ID": row["ID"],
                "Artigo": row["Artigo"],
                "Responsavel": row["Responsavel"],
                "Produto": row["Produto"],
                "Unidade": row["Unidade"],
                "QtdTexto": f"{quantity:.4f}",
                "QtdX10000": int(quantity * 10_000),
                "Emissao": row["Emissao"].isoformat(),
                "Protocolo": row["Protocolo"],
                "NF": row["NF"],
                "ValorTexto": f"{amount:.2f}",
                "ValorCentavos": int(amount * 100),
                "releaseId": int(row["execucaoCargaId"]),
                "execucaoCargaId": int(row["execucaoCargaId"]),
                "arquivoSha256": row["arquivo_sha256"],
                "arquivoNome": filename,
                "linhaOrigem": int(row["linhaOrigem"]),
            }
        )
    return facts


def _fail_attempt(
    connection: sqlite3.Connection,
    execucao_id: int,
    error: str,
    *,
    code: str = "FALHA_PIPELINE",
    details: dict[str, Any] | None = None,
) -> None:
    now = timestamp_now()
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(
            """UPDATE ctl_carga SET estado='falha', falha_em=?, erro_resumo=?, heartbeat_at=?
               WHERE execucaoCargaId=?""",
            (now, error[:1000], now, execucao_id),
        )
        connection.execute(
            """INSERT INTO ctl_ocorrencia(
                   execucaoCargaId, codigo, severidade, linhaOrigem, mensagem, detalhes_json, registrada_em
               ) VALUES (?, ?, 'error', NULL, ?, ?, ?)""",
            (
                execucao_id,
                code,
                error[:1000],
                json.dumps(details or {}, ensure_ascii=False, sort_keys=True),
                now,
            ),
        )
        connection.execute("COMMIT")
    except Exception:
        connection.execute("ROLLBACK")
        raise


def _process_source(
    connection: sqlite3.Connection,
    *,
    source: SourceFile,
    project_root: Path,
    reprocess: bool,
    replace_existing: bool,
    fault_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    try:
        sha256 = sha256_file(source.path)
        landing = preserve_original(source.path, project_root, sha256)
        # Parse only the immutable copy whose bytes were verified against this digest.
        verified_source = replace(source, path=landing)
        metadata = inspect_source_header(verified_source)
    except (OSError, RuntimeError, ParseError) as exc:
        # A malformed or unreadable workbook must not prevent independent files in
        # the same discovery batch from reaching the normal pipeline.
        return {
            "file": source.filename,
            "action": "failed",
            "stage": "preflight",
            "error": f"{type(exc).__name__}: {exc}",
        }
    path_alias = relative_to_project(source.path, project_root)
    landing_relative = relative_to_project(landing, project_root)
    particao_id = register_source(
        connection,
        arquivo_sha256=sha256,
        tamanho_bytes=landing.stat().st_size,
        landing_path=landing_relative,
        arquivo_nome=Path(source.filename).stem,
        caminho_origem=path_alias,
        year=source.year,
        quarter=source.quarter,
        period_start=source.period_start.isoformat(),
        period_end=source.period_end.isoformat(),
        scope_json=metadata["escopo_json"],
        scope_hash=metadata["escopo_hash"],
        empresa=metadata["empresa"],
        report_title=metadata["relatorio"],
        generated_at=metadata["gerado_em"],
    )
    attempt = create_attempt(
        connection,
        arquivo_sha256=sha256,
        arquivo_nome=Path(source.filename).stem,
        particao_id=particao_id,
        reprocess=reprocess,
        replace_existing=replace_existing,
    )
    if attempt["action"] != "started":
        return {
            "file": source.filename,
            "sha256": sha256,
            **attempt,
        }

    execucao_id = int(attempt["execucaoCargaId"])
    data_execucao = attempt["dataDeExecucao"]
    paths = attempt_paths(project_root, execucao_id, source.year, source.quarter)
    parsed: ParsedWorkbook | None = None
    try:
        # Record intended artifact paths before writing so 30-day failure cleanup can
        # still associate Parquets left by an exception or process interruption.
        update_attempt_paths(
            connection,
            execucao_id,
            staging_path=relative_to_project(paths["staging"], project_root),
            normalized_path=relative_to_project(paths["normalized"], project_root),
        )
        parsed = parse_workbook(verified_source, sha256, execucao_id, data_execucao)
        write_staging_parquet(parsed, paths["staging"])
        write_manifest(
            paths["manifest"],
            _manifest_payload(
                parsed=parsed,
                source=source,
                sha256=sha256,
                execucao_id=execucao_id,
                data_execucao=data_execucao,
                state="processando",
                paths=paths,
                project_root=project_root,
            ),
        )
        update_attempt_paths(
            connection,
            execucao_id,
            staging_path=relative_to_project(paths["staging"], project_root),
            counts=parsed.counts,
        )
        update_source_coverage(
            connection,
            arquivo_sha256=sha256,
            arquivo_nome=Path(source.filename).stem,
            coverage_start=parsed.coverage_start.isoformat(),
            coverage_end=parsed.coverage_end.isoformat(),
        )
        save_attempt_analysis(
            connection,
            execucao_id,
            occurrences=parsed.occurrences,
            reconciliations=parsed.reconciliations,
            counts=parsed.counts,
            staging_path=relative_to_project(paths["staging"], project_root),
        )
        if parsed.blocking:
            write_occurrences_parquet(parsed.occurrences, paths["quarantine"])
            errors = [item for item in parsed.occurrences if item["severidade"] == "error"]
            examples = "; ".join(
                f"{item['codigo']} (linha {item['linhaOrigem']}): {item['mensagem']}"
                if item["linhaOrigem"] is not None
                else f"{item['codigo']}: {item['mensagem']}"
                for item in errors[:3]
            )
            error = f"Validação estrutural bloqueou publicação: {len(errors)} ocorrência(s) crítica(s)."
            if examples:
                error += f" {examples}"
            _fail_attempt(connection, execucao_id, error, code="VALIDACAO_BLOQUEADA")
            write_manifest(
                paths["manifest"],
                _manifest_payload(
                    parsed=parsed,
                    source=source,
                    sha256=sha256,
                    execucao_id=execucao_id,
                    data_execucao=data_execucao,
                    state="falha",
                    paths=paths,
                    project_root=project_root,
                    error=error,
                ),
            )
            return {
                "file": source.filename,
                "sha256": sha256,
                "action": "failed",
                "execucaoCargaId": execucao_id,
                "error": error,
                "counts": parsed.counts,
            }

        set_attempt_state(connection, execucao_id, "validada")
        normalized_records = _write_normalized_with_duckdb(paths["staging"], paths["normalized"])
        facts = _candidate_facts(normalized_records, Path(source.filename).stem)
        if len(facts) != len(parsed.facts):
            raise PipelineError(
                f"Contagem divergiu entre parser ({len(parsed.facts)}) e DuckDB ({len(facts)})."
            )
        if len(facts) != parsed.counts.get("detalhes_validos", 0):
            raise PipelineError("A quantidade de fatos não coincide com o resumo de validação.")
        update_attempt_paths(
            connection,
            execucao_id,
            staging_path=relative_to_project(paths["staging"], project_root),
            normalized_path=relative_to_project(paths["normalized"], project_root),
            counts=parsed.counts,
        )
        publish_release(
            connection,
            execucao_id=execucao_id,
            particao_id=particao_id,
            arquivo_sha256=sha256,
            arquivo_nome=Path(source.filename).stem,
            coverage_start=parsed.coverage_start.isoformat(),
            coverage_end=parsed.coverage_end.isoformat(),
            coverage_complete=parsed.coverage_complete,
            facts=facts,
            normalized_path=relative_to_project(paths["normalized"], project_root),
            divergences=parsed.counts.get("divergencias_subtotal", 0),
            replace_existing=replace_existing,
            fault_hook=fault_hook,
        )
        result = {
            "file": source.filename,
            "sha256": sha256,
            "action": "published",
            "execucaoCargaId": execucao_id,
            "rows": len(facts),
            "coverage_start": parsed.coverage_start.isoformat(),
            "coverage_end": parsed.coverage_end.isoformat(),
            "coverage_complete": parsed.coverage_complete,
            "divergences": parsed.counts.get("divergencias_subtotal", 0),
        }
        try:
            write_manifest(
                paths["manifest"],
                _manifest_payload(
                    parsed=parsed,
                    source=source,
                    sha256=sha256,
                    execucao_id=execucao_id,
                    data_execucao=data_execucao,
                    state="publicada",
                    paths=paths,
                    project_root=project_root,
                ),
            )
        except Exception as manifest_exc:
            # The SQLite commit is authoritative. A post-commit manifest is repairable
            # and must not turn a successfully published release into a false failure.
            warning = f"{type(manifest_exc).__name__}: {manifest_exc}"
            result["manifest_warning"] = warning
            try:
                record_attempt_occurrence(
                    connection,
                    execucao_id,
                    code="MANIFESTO_POS_PUBLICACAO_FALHOU",
                    severity="warning",
                    message="Release publicada; gravação do manifesto final deve ser reparada.",
                    details={"erro": warning[:1000]},
                )
            except Exception:
                pass
        return result
    except Exception as exc:
        error = f"{type(exc).__name__}: {str(exc)}"
        try:
            row = connection.execute(
                "SELECT estado FROM ctl_carga WHERE execucaoCargaId=?", (execucao_id,)
            ).fetchone()
            if row and row["estado"] != "publicada":
                _fail_attempt(connection, execucao_id, error)
        except Exception:
            # Preserve the original exception; the SQLite state can be diagnosed separately.
            pass
        if parsed is not None:
            if parsed.occurrences:
                try:
                    write_occurrences_parquet(parsed.occurrences, paths["quarantine"])
                except Exception:
                    pass
            try:
                write_manifest(
                    paths["manifest"],
                    _manifest_payload(
                        parsed=parsed,
                        source=source,
                        sha256=sha256,
                        execucao_id=execucao_id,
                        data_execucao=data_execucao,
                        state="falha",
                        paths=paths,
                        project_root=project_root,
                        error=error,
                    ),
                )
            except Exception:
                pass
        return {
            "file": source.filename,
            "sha256": sha256,
            "action": "failed",
            "execucaoCargaId": execucao_id,
            "error": error,
        }


def load_all(
    project_root: Path,
    *,
    reprocess: bool = False,
    replace_existing: bool = False,
    fault_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    root = project_root.resolve()
    raw_dir = root / "data" / "raw" / "MapaEstVd"
    database_path = root / "data" / "warehouse" / "analytics.sqlite"
    initialize_database(database_path, root)
    sources = discover_sources(raw_dir)
    connection = connect_db(database_path)
    try:
        recovered = recover_interrupted_attempts(connection)
        results = [
            _process_source(
                connection,
                source=source,
                project_root=root,
                reprocess=reprocess,
                replace_existing=replace_existing,
                fault_hook=fault_hook,
            )
            for source in sources
        ]
    finally:
        connection.close()
    return {
        "input_directory": str(raw_dir),
        "discovered": len(sources),
        "recovered_interrupted_attempts": recovered,
        "results": results,
        "published": sum(result["action"] == "published" for result in results),
        "skipped": sum(result["action"] in {"active", "already_published"} for result in results),
        "failed": sum(result["action"] in {"failed", "conflict"} for result in results),
    }


def _release_parquet_matches_database(
    project_root: Path, connection: sqlite3.Connection, release: dict[str, Any]
) -> bool:
    stored_path = Path(release["parquet_path"])
    if not stored_path.is_absolute():
        stored_path = project_root / stored_path
    parquet_path = stored_path.resolve()
    if project_root.resolve() not in parquet_path.parents or not parquet_path.is_file():
        return False
    try:
        parquet_rows = pq.read_table(parquet_path).to_pylist()
    except Exception:
        return False
    expected_rows = release.get("expected_rows", release.get("quantidade_detalhes"))
    if expected_rows is None or len(parquet_rows) != expected_rows:
        return False
    db_rows = connection.execute(
        """SELECT linhaOrigem, arquivoSha256, execucaoCargaId, ID, Artigo, Responsavel, Produto, Unidade,
                  QtdTexto, Emissao, Protocolo, NF, ValorTexto
           FROM fato_item_documento WHERE releaseId=? ORDER BY linhaOrigem""",
        (release["release_id"],),
    ).fetchall()
    if len(db_rows) != len(parquet_rows):
        return False
    try:
        ordered_parquet = sorted(parquet_rows, key=lambda row: int(row["linhaOrigem"]))
        for parquet_row, db_row in zip(ordered_parquet, db_rows, strict=True):
            if (
                int(parquet_row["linhaOrigem"]) != db_row["linhaOrigem"]
                or parquet_row["arquivo_sha256"] != db_row["arquivoSha256"]
                or int(parquet_row["execucaoCargaId"]) != db_row["execucaoCargaId"]
                or parquet_row["ID"] != db_row["ID"]
                or parquet_row["Artigo"] != db_row["Artigo"]
                or parquet_row["Responsavel"] != db_row["Responsavel"]
                or parquet_row["Produto"] != db_row["Produto"]
                or parquet_row["Unidade"] != db_row["Unidade"]
                or parquet_row["Qtd"] != Decimal(db_row["QtdTexto"])
                or parquet_row["Emissao"] != date.fromisoformat(db_row["Emissao"])
                or parquet_row["Protocolo"] != db_row["Protocolo"]
                or parquet_row["NF"] != db_row["NF"]
                or parquet_row["Valor"] != Decimal(db_row["ValorTexto"])
            ):
                return False
    except (KeyError, TypeError, ValueError, ArithmeticError):
        return False
    return True


def verify_database(project_root: Path) -> dict[str, Any]:
    root = project_root.resolve()
    database_path = root / "data" / "warehouse" / "analytics.sqlite"
    if not database_path.is_file():
        raise PipelineError("Warehouse analytics.sqlite ainda não existe.")
    sources = discover_sources(root / "data" / "raw" / "MapaEstVd")
    connection = connect_db(database_path)
    try:
        report = integrity_report(connection)
        all_sources_registered = []
        for source in sources:
            digest = sha256_file(source.path)
            registration = connection.execute(
                """SELECT 1 FROM ctl_arquivo_nome
                   WHERE arquivo_sha256=? AND arquivo_nome=?""",
                (digest, source.path.stem),
            ).fetchone()
            published = connection.execute(
                """SELECT r.release_id, r.quantidade_detalhes, r.parquet_path,
                          r.particao_id, a.release_id AS active_release_id
                   FROM ctl_release r LEFT JOIN ctl_particao_ativa a USING (particao_id)
                   WHERE r.arquivo_sha256=? AND r.arquivo_nome=?
                   ORDER BY r.release_id DESC LIMIT 1""",
                (digest, source.path.stem),
            ).fetchone()
            artifact = connection.execute(
                "SELECT landing_path FROM ctl_arquivo WHERE arquivo_sha256=?", (digest,)
            ).fetchone()
            landing_matches = False
            if artifact:
                landing_path = Path(artifact["landing_path"])
                if not landing_path.is_absolute():
                    landing_path = root / landing_path
                landing_path = landing_path.resolve()
                if root not in landing_path.parents:
                    landing_matches = False
                elif landing_path.is_file():
                    try:
                        landing_matches = sha256_file(landing_path) == digest
                    except OSError:
                        landing_matches = False
            source_release = dict(published) if published else None
            parquet_matches = bool(source_release and _release_parquet_matches_database(root, connection, source_release))
            all_sources_registered.append(
                {
                    "file": source.filename,
                    "registered": registration is not None,
                    "ever_published": published is not None,
                    "active": bool(published and published["active_release_id"] == published["release_id"]),
                    "release_id": published["release_id"] if published else None,
                    "rows": published["quantidade_detalhes"] if published else 0,
                    "parquet_exists": bool(
                        published and (root / published["parquet_path"]).is_file()
                    ),
                    "parquet_matches_database": parquet_matches,
                    "landing_hash_matches": landing_matches,
                }
            )
        active_artifacts = [
            {
                "release_id": item["release_id"],
                "parquet_matches_database": _release_parquet_matches_database(root, connection, item),
            }
            for item in report["active_releases"]
        ]
        view_rows = connection.execute("SELECT COUNT(*) FROM vw_itens_venda").fetchone()[0]
        active_fact_rows = sum(item["fact_rows"] for item in report["active_releases"])
        ok = (
            report["integrity"] == ["ok"]
            and not report["foreign_keys"]
            and all(
                item["registered"]
                and item["ever_published"]
                and item["parquet_exists"]
                and item["parquet_matches_database"]
                and item["landing_hash_matches"]
                for item in all_sources_registered
            )
            and all(item["parquet_matches_database"] for item in active_artifacts)
            and all(item["expected_rows"] == item["fact_rows"] and item["bad_lineage"] == 0 for item in report["active_releases"])
            and view_rows == active_fact_rows
        )
        report.update(
            {
                "sources": all_sources_registered,
                "active_release_artifacts": active_artifacts,
                "active_view_rows": view_rows,
                "ok": ok,
            }
        )
        return report
    finally:
        connection.close()


def status_report(project_root: Path) -> list[dict[str, Any]]:
    database_path = project_root.resolve() / "data" / "warehouse" / "analytics.sqlite"
    if not database_path.is_file():
        return []
    connection = connect_db(database_path)
    try:
        rows = connection.execute("SELECT * FROM vw_cargas_mapaestvd ORDER BY execucaoCargaId").fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()
