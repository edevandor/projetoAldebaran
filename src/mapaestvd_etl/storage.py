from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq



def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def preserve_original(source: Path, project_root: Path, sha256: str) -> Path:
    landing = project_root / "data" / "landing" / "mapaestvd" / sha256 / "original.Xls"
    landing.parent.mkdir(parents=True, exist_ok=True)
    if landing.exists():
        existing_hash = sha256_file(landing)
        if existing_hash != sha256:
            raise RuntimeError("O original imutável no landing tem hash divergente; não será sobrescrito.")
        return landing

    temporary = landing.with_suffix(landing.suffix + ".tmp")
    shutil.copy2(source, temporary)
    copied_hash = sha256_file(temporary)
    if copied_hash != sha256:
        temporary.unlink(missing_ok=True)
        raise RuntimeError("Falha de verificação ao preservar o original no landing.")
    os.replace(temporary, landing)
    return landing


def relative_to_project(path: Path, project_root: Path) -> str:
    try:
        return path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def attempt_paths(project_root: Path, execucao_id: int, year: int, quarter: int) -> dict[str, Path]:
    return {
        "staging": project_root / "data" / "staging" / str(execucao_id) / "mapaestvd_linhas.parquet",
        "normalized": project_root
        / "data"
        / "normalized"
        / "mapaestvd"
        / f"ano={year}"
        / f"trimestre={quarter}"
        / f"release={execucao_id}"
        / "fato_item.parquet",
        "quarantine": project_root / "data" / "quarantine" / str(execucao_id) / "ocorrencias.parquet",
        "manifest": project_root / "data" / "manifests" / "mapaestvd" / str(execucao_id) / "manifest.json",
    }


def write_occurrences_parquet(occurrences: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema(
        [
            ("codigo", pa.string()),
            ("severidade", pa.string()),
            ("linhaOrigem", pa.int32()),
            ("mensagem", pa.string()),
            ("detalhes_json", pa.string()),
        ]
    )
    table = pa.Table.from_arrays(
        [pa.array([row.get(field.name) for row in occurrences], type=field.type) for field in schema],
        schema=schema,
    )
    temp = path.with_suffix(path.suffix + ".tmp")
    pq.write_table(table, temp, compression="zstd", version="1.0")
    os.replace(temp, path)


def write_manifest(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    os.replace(temporary, path)


def retention_candidates(
    connection,
    project_root: Path,
    *,
    now: datetime | None = None,
    retention_days: int = 30,
) -> list[dict[str, Any]]:
    from .db import BELEM

    current = now or datetime.now(BELEM)
    cutoff = (current - timedelta(days=retention_days)).isoformat(timespec="seconds")
    rows = connection.execute(
        """SELECT c.execucaoCargaId, c.falha_em, c.staging_path, c.normalized_path
           FROM ctl_carga c
           LEFT JOIN ctl_release r ON r.execucaoCargaId=c.execucaoCargaId
           WHERE c.estado='falha' AND c.falha_em IS NOT NULL AND c.falha_em <= ?
             AND r.release_id IS NULL
           ORDER BY c.execucaoCargaId""",
        (cutoff,),
    ).fetchall()
    candidates: list[dict[str, Any]] = []
    root = project_root.resolve()
    for row in rows:
        files: list[Path] = []
        for stored in (row["staging_path"], row["normalized_path"]):
            if not stored:
                continue
            candidate = Path(stored)
            if not candidate.is_absolute():
                candidate = root / candidate
            resolved = candidate.resolve()
            if root not in resolved.parents:
                raise RuntimeError("Caminho de retenção escapa do projeto; limpeza bloqueada.")
            if resolved.suffix.casefold() == ".parquet" and resolved.exists() and resolved.is_file():
                files.append(resolved)
        # Discover only quarantines beneath this attempt, not shared directories.
        quarantine_dir = root / "data" / "quarantine" / str(row["execucaoCargaId"])
        if quarantine_dir.is_dir():
            for candidate in quarantine_dir.glob("*.parquet"):
                resolved = candidate.resolve()
                if root not in resolved.parents:
                    raise RuntimeError("Caminho de quarentena escapa do projeto; limpeza bloqueada.")
                files.append(resolved)
        candidates.append(
            {
                "execucaoCargaId": row["execucaoCargaId"],
                "falha_em": row["falha_em"],
                "files": sorted(set(files)),
            }
        )
    return candidates
