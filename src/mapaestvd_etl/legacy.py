"""Geração e ingestão isolada de relatórios sintéticos do sistema legado."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
from pathlib import Path
import random
import re
import tempfile

from .db import connect_db, initialize_database

WIDTH = 132
PERIOD_START = 2002
PERIOD_END = 2022
_PERIOD = re.compile(r"Periodo:\s*(\d{2}/\d{2}/\d{4})\s+a\s+(\d{2}/\d{2}/\d{4})", re.I)
SYNTHETIC_CREATED_AT = "2026-12-03T00:00:00-03:00"


class LegacyFormatError(ValueError):
    """Relatório não corresponde a um dos formatos legados reconhecidos."""


def _br(value: Decimal, places: int = 2) -> str:
    quantum = Decimal(1).scaleb(-places)
    text = f"{value.quantize(quantum):,.{places}f}"
    return text.replace(",", "\0").replace(".", ",").replace("\0", ".")


def _header(title: str, page: int, start: int, end: int) -> list[str]:
    period = f"01/01/{start} a 31/12/{end}"
    return [
        "=" * WIDTH,
        f"01-EMPRESA DEMONSTRACAO{'':>40}Pagina: {page:>4}".ljust(WIDTH),
        f"SISTEMA DE DEMONSTRACAO - {title}".ljust(WIDTH),
        f"Mapa Estatistico   Periodo: {period}".ljust(WIDTH),
        "Almox..: 01 - CATALOGO FICTICIO".ljust(WIDTH),
        "-" * WIDTH,
    ]


def _write(path: Path, lines: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="latin-1")
    return path


def generate_legacy_sales(path: Path, *, seed: int = 20311203, sales_per_year: int = 12) -> Path:
    """Generate deterministic 132-column analytic sales across 2002–2022."""
    rng = random.Random(seed)
    lines = _header("VENDAS ANALITICO", 1, PERIOD_START, PERIOD_END)
    lines.append("Item  Artigo".ljust(WIDTH))
    ci = 10_000
    page = 1
    row_count = 0
    for year in range(PERIOD_START, PERIOD_END + 1):
        for sale_index in range(sales_per_year):
            ci += rng.randint(1, 9)
            month = 1 + (sale_index % 12)
            day = min(28, 1 + ((sale_index * 7 + year) % 28))
            printed_year = year
            # A small, deterministic set exercises backward-year correction.
            if sale_index == sales_per_year - 1 and year > PERIOD_START + 1:
                printed_year = year - 1
            for item_index in range(1 + rng.randrange(3)):
                if row_count and row_count % 40 == 0:
                    page += 1
                    lines += _header("VENDAS ANALITICO", page, PERIOD_START, PERIOD_END)
                    lines.append("Item  Artigo".ljust(WIDTH))
                row_count += 1
                code = f"{100 + rng.randrange(24):06d}"
                desc = f"PRODUTO SINTETICO {int(code)}"
                quantity = Decimal(rng.randint(1, 30)) / 10
                cents = rng.randint(1_500, 125_000)
                date_text = f"{day:02d}/{month:02d}/{printed_year % 100:02d}".rjust(10)
                row = (
                    f"{code:>6}{desc[:60]:<60}{rng.randint(0, 99):>5}"
                    f"{'UN':<3}{'':6}{_br(quantity):>12}{date_text}"
                    f"{ci:>14}{_br(Decimal(cents) / 100):>16}"
                )
                if len(row) != WIDTH:
                    raise RuntimeError("Gerador legado produziu linha fora do layout de 132 colunas")
                lines.append(row)
    lines.append("    Total Geral".ljust(WIDTH))
    return _write(path, lines)


def generate_legacy_excluded_reports(directory: Path, *, seed: int = 20311203) -> dict[str, Path]:
    """Generate aggregate sales and purchase reports to exercise explicit exclusions."""
    rng = random.Random(seed + 1)
    summary = _header("VENDAS SINTETICO", 1, PERIOD_START, PERIOD_END)
    summary.append("Item  Artigo".ljust(WIDTH))
    for i in range(24):
        code = f"{100 + i:06d}"
        desc = f"PRODUTO SINTETICO {100 + i}"
        summary.append(
            f"{code:>6}{desc[:48]:<48}{_br(Decimal(rng.randint(0, 99)), 0):>9}"
            f"{'UN':<4}{_br(Decimal(rng.randint(10, 900))):>17}"
            f"{_br(Decimal(rng.randint(1000, 90000))):>13}"
            f"{_br(Decimal(rng.randint(1000, 120000))):>13}"
            f"{_br(Decimal(rng.randint(1000, 120000))):>12}{'10,00%':>10}"
        )
    summary.append("    Total Geral".ljust(WIDTH))
    purchases = _header("COMPRAS ANALITICO", 1, 2005, PERIOD_END)
    purchases.append("Item   Artigo".ljust(WIDTH))
    for i in range(12):
        code = f"{100 + i:06d}"
        desc = f"PRODUTO SINTETICO {100 + i}"
        purchases.append(
            f"{code:>6}{desc[:60]:<60}{rng.randint(0, 99):>5}{'UN':<3}{'':6}"
            f"{_br(Decimal(rng.randint(1, 200))):>12}{'01/01/19':>10}"
            f"{10_000 + i:>14}{_br(Decimal(rng.randint(1000, 120000))):>16}"
        )
    return {
        "sales_summary": _write(directory / "vendas_sintetico.rel", summary),
        "purchases": _write(directory / "compras_analitico.rel", purchases),
    }


def validate_legacy_demo_sources(directory: Path) -> None:
    """Reject altered, external, or additional files before synthetic ingestion."""
    if directory.is_symlink() or not directory.is_dir():
        raise LegacyFormatError("Diretório de fontes legadas sintéticas inválido")
    names = {"compras_analitico.rel", "vendas_analitico.rel", "vendas_sintetico.rel"}
    entries = list(directory.iterdir())
    if {entry.name for entry in entries} != names or any(entry.is_symlink() or not entry.is_file() for entry in entries):
        raise LegacyFormatError("Conjunto de fontes legadas não corresponde ao cenário sintético")
    with tempfile.TemporaryDirectory() as temporary:
        expected_dir = Path(temporary)
        generate_legacy_sales(expected_dir / "vendas_analitico.rel")
        generate_legacy_excluded_reports(expected_dir)
        for name in names:
            if (directory / name).read_bytes() != (expected_dir / name).read_bytes():
                raise LegacyFormatError(f"Fonte legada não corresponde aos dados sintéticos: {name}")


def _number(raw: str) -> Decimal:
    value = raw.strip().replace(".", "").replace(",", ".")
    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise LegacyFormatError("Campo numérico inválido") from exc
    if not result.is_finite():
        raise LegacyFormatError("Campo numérico não finito")
    return result


def parse_legacy_sales(path: Path) -> tuple[list[dict], dict[str, int]]:
    """Parse analytic legacy sales; classify other recognized reports as excluded."""
    try:
        lines = path.read_text(encoding="latin-1").splitlines()
    except OSError as exc:
        raise LegacyFormatError("Não foi possível ler o relatório legado") from exc
    title = next(
        (line.upper() for line in lines[:5]
         if "SISTEMA" in line.upper() and ("VENDAS" in line.upper() or "COMPRAS" in line.upper())),
        "",
    )
    if not title:
        raise LegacyFormatError("Cabeçalho do relatório legado não reconhecido")
    period_match = next((_PERIOD.search(line) for line in lines[:8] if _PERIOD.search(line)), None)
    if period_match is None:
        raise LegacyFormatError("Período não declarado no cabeçalho")
    try:
        start = date.fromisoformat("-".join(reversed(period_match.group(1).split("/"))))
        end = date.fromisoformat("-".join(reversed(period_match.group(2).split("/"))))
    except ValueError as exc:
        raise LegacyFormatError("Período inválido no cabeçalho") from exc
    if start > end:
        raise LegacyFormatError("Período invertido no cabeçalho")
    if "COMPRAS" in title:
        return [], {"linhas": len(lines), "itens": 0, "excluidas_compras": 1, "tipo": "compras_excluidas"}
    if "SINTETICO" in title:
        return [], {"linhas": len(lines), "itens": 0, "excluidas_agregadas": 1, "tipo": "agregado_excluido"}
    if "VENDAS ANALITICO" not in title:
        raise LegacyFormatError("Tipo de relatório legado sem regra de ingestão")

    records: list[dict] = []
    ignored = 0
    for line_number, line in enumerate(lines, 1):
        if len(line) < WIDTH:
            ignored += 1
            continue
        code = line[0:6].strip()
        if len(line) != WIDTH or not code.isdigit():
            ignored += 1
            continue
        description = line[6:66].strip()
        unit = line[71:74].strip()
        try:
            quantity = _number(line[80:92])
            raw_date = line[92:102].strip()
            ci = int(line[102:116].strip())
            amount = _number(line[116:132])
            parsed_date = datetime.strptime(raw_date, "%d/%m/%y").date()
        except (ValueError, IndexError, LegacyFormatError):
            ignored += 1
            continue
        if not description or not unit or ci <= 0 or not start <= parsed_date <= end:
            ignored += 1
            continue
        if (amount * 100) != (amount * 100).to_integral_value() or quantity.as_tuple().exponent < -4:
            ignored += 1
            continue
        records.append({
            "codigo": code,
            "descricao": description,
            "unidade": unit,
            "quantidade_x10000": int((quantity * 10_000).quantize(Decimal("1"), rounding=ROUND_HALF_UP)),
            "data_impressa": parsed_date,
            "ci": ci,
            "valor_centavos": int(amount * 100),
            "linha_origem": line_number,
        })
    records.sort(key=lambda row: (row["ci"], row["linha_origem"]))
    previous_year: int | None = None
    for row in records:
        printed = row["data_impressa"]
        inferred_year = printed.year
        suspect = False
        if previous_year is not None and inferred_year < previous_year:
            inferred_year = previous_year
            suspect = True
        inferred = date(inferred_year, printed.month, printed.day)
        row["data_emissao"] = inferred
        row["confianca_data"] = "inferida_suspeita" if suspect else "inferida_por_periodo"
        row["data_impressa"] = printed.isoformat()
        previous_year = inferred_year
    if not records:
        raise LegacyFormatError("Relatório analítico não contém linhas de venda válidas")
    return records, {"linhas": len(lines), "itens": len(records), "ignoradas": ignored, "tipo": "vendas_analitico"}


def load_legacy(project_root: Path) -> dict:
    """Load generated analytic legacy sales into isolated fact/audit tables."""
    root = project_root.resolve()
    if not (root / "data" / ".aldebaran-synthetic").is_file():
        raise LegacyFormatError("Carga legada limitada à demonstração sintética marcada")
    directory = root / "data" / "legacy"
    database = root / "data" / "warehouse" / "analytics.sqlite"
    initialize_database(database, root)
    files = sorted(directory.glob("*.rel"))
    validate_legacy_demo_sources(directory)
    results = []
    connection = connect_db(database)
    try:
        for path in files:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            prior = connection.execute(
                "SELECT estado, itens FROM ctl_legado_carga WHERE arquivo_sha256=?", (digest,)
            ).fetchone()
            if prior and prior["estado"] == "publicada":
                results.append({"arquivo": path.name, "acao": "ja_publicada", "itens": prior["itens"]})
                continue
            prior_name = connection.execute(
                "SELECT arquivo_sha256 FROM ctl_legado_carga WHERE arquivo_nome=? ORDER BY load_id DESC LIMIT 1",
                (path.name,),
            ).fetchone()
            if prior_name:
                raise LegacyFormatError(
                    f"Fonte sintética já publicada foi alterada: {path.name}; geração bloqueada"
                )
            rows, counts = parse_legacy_sales(path)
            classification = counts["tipo"]
            connection.execute("BEGIN IMMEDIATE")
            try:
                cursor = connection.execute(
                    "INSERT INTO ctl_legado_carga(arquivo_nome,arquivo_sha256,classificacao,estado,linhas,itens,criada_em) "
                    "VALUES(?,?,?,'processando',?,?,?)",
                    (path.name, digest, classification, counts["linhas"], len(rows), SYNTHETIC_CREATED_AT),
                )
                load_id = cursor.lastrowid
                connection.executemany(
                    "INSERT INTO fato_item_legado(arquivo_sha256,linha_origem,load_id,ci,codigo_produto,descricao_produto,unidade,quantidade_x10000,data_impressa,data_emissao,confianca_data,valor_centavos) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(
                        digest, row["linha_origem"], load_id, row["ci"], row["codigo"], row["descricao"],
                        row["unidade"], row["quantidade_x10000"], row["data_impressa"],
                        row["data_emissao"].isoformat(), row["confianca_data"], row["valor_centavos"],
                    ) for row in rows],
                )
                connection.execute("UPDATE ctl_legado_carga SET estado='publicada' WHERE load_id=?", (load_id,))
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise
            results.append({"arquivo": path.name, "acao": classification, "itens": len(rows), **counts})
    finally:
        connection.close()
    return {"arquivos": len(files), "resultados": results}


def verify_legacy(project_root: Path) -> dict:
    """Check source hashes, load classifications, row counts, and temporal coverage."""
    root = project_root.resolve()
    directory = root / "data" / "legacy"
    database = root / "data" / "warehouse" / "analytics.sqlite"
    if not (root / "data" / ".aldebaran-synthetic").is_file():
        return {"ok": False, "error": "Marcador de dados sintéticos ausente"}
    if not database.is_file() or not directory.is_dir():
        return {"ok": False, "error": "Warehouse ou diretório legado ausente"}
    initialize_database(database, root)
    files = sorted(directory.glob("*.rel"))
    expected = {"compras_analitico.rel", "vendas_analitico.rel", "vendas_sintetico.rel"}
    if {path.name for path in files} != expected:
        return {"ok": False, "error": "Conjunto de fontes legadas divergente"}
    connection = connect_db(database)
    try:
        problems = []
        for path in files:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            load = connection.execute(
                "SELECT * FROM ctl_legado_carga WHERE arquivo_sha256=?", (digest,)
            ).fetchone()
            if load is None or load["estado"] != "publicada":
                problems.append(f"Carga ausente ou não publicada: {path.name}")
                continue
            rows, counts = parse_legacy_sales(path)
            if load["classificacao"] != counts["tipo"]:
                problems.append(f"Classificação divergente: {path.name}")
            stored = connection.execute(
                "SELECT COUNT(*) FROM fato_item_legado WHERE load_id=?", (load["load_id"],)
            ).fetchone()[0]
            if load["linhas"] != counts["linhas"] or load["itens"] != len(rows) or stored != len(rows):
                problems.append(f"Contagens divergentes: {path.name}")
            if rows:
                source_rows = connection.execute(
                    "SELECT ci,codigo_produto,data_emissao,valor_centavos FROM fato_item_legado "
                    "WHERE load_id=? ORDER BY linha_origem", (load["load_id"],)
                ).fetchall()
                expected_rows = sorted(rows, key=lambda r: r["linha_origem"])
                if [(r["ci"], r["codigo_produto"], r["data_emissao"], r["valor_centavos"])
                    for r in source_rows] != [(r["ci"], r["codigo"], r["data_emissao"].isoformat(), r["valor_centavos"])
                    for r in expected_rows]:
                    problems.append(f"Conteúdo divergente: {path.name}")
        coverage = connection.execute(
            "SELECT MIN(dataEmissao),MAX(dataEmissao),COUNT(*) FROM vw_historico_comercial "
            "WHERE sistemaOrigem='LEGADO'"
        ).fetchone()
        fk_errors = connection.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            problems.append("Warehouse legado tem violações de chave estrangeira")
        return {
            "ok": not problems,
            "problemas": problems,
            "itens_legado": coverage[2],
            "primeira_data": coverage[0],
            "ultima_data": coverage[1],
        }
    finally:
        connection.close()
