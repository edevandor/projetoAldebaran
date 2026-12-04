from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path


_FILENAME = re.compile(r"^MapaEstVdQ([1-4])A(20\d{2})\.xls$", re.IGNORECASE)
_PREFIX = "mapaestvd"


class DiscoveryError(ValueError):
    pass


@dataclass(frozen=True)
class SourceFile:
    path: Path
    filename: str
    year: int
    quarter: int
    period_start: date
    period_end: date


def discover_sources(raw_dir: Path) -> list[SourceFile]:
    """Find top-level XLS exports and reject malformed MapaEstVd filenames."""
    if not raw_dir.is_dir():
        raise DiscoveryError(f"Diretório de entrada inexistente: {raw_dir}")

    sources: list[SourceFile] = []
    malformed: list[str] = []
    for path in sorted(raw_dir.iterdir(), key=lambda p: p.name.casefold()):
        if not path.is_file() or not path.name.casefold().startswith(_PREFIX):
            continue
        match = _FILENAME.fullmatch(path.name)
        if not match:
            malformed.append(path.name)
            continue
        quarter = int(match.group(1))
        year = int(match.group(2))
        first_month = 1 + (quarter - 1) * 3
        last_month = first_month + 2
        period_start = date(year, first_month, 1)
        if last_month == 12:
            period_end = date(year, 12, 31)
        else:
            period_end = date(year, last_month + 1, 1).fromordinal(
                date(year, last_month + 1, 1).toordinal() - 1
            )
        sources.append(
            SourceFile(
                path=path,
                filename=path.name,
                year=year,
                quarter=quarter,
                period_start=period_start,
                period_end=period_end,
            )
        )

    if malformed:
        raise DiscoveryError(
            "Arquivos com prefixo MapaEstVd não seguem "
            "MapaEstVdQ[1-4]A[ano].Xls: " + ", ".join(malformed)
        )
    return sources
