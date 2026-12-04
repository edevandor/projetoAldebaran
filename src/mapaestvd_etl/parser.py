from __future__ import annotations

import json
import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, Inexact, InvalidOperation, ROUND_HALF_UP, localcontext
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import xlrd

from .discovery import SourceFile


_PRODUCT = re.compile(r"^\s*(\d{1,32})\s+-\s*(.*?)\s*$")
_DETAIL_LIKE = re.compile(r"^\s*\d{1,32}\s+-")
_RESPONSIBLE_HEADER = re.compile(r"^\s*respons[aá]vel\s*:\s*(.*?)\s*$", re.IGNORECASE)


class ParseError(ValueError):
    pass


@dataclass
class ParsedWorkbook:
    source: SourceFile
    company: str
    report_title: str
    generated_at: str | None
    scope_json: str
    scope_hash: str
    period_start: date
    period_end: date
    coverage_start: date
    coverage_end: date
    coverage_complete: bool
    rows: list[dict[str, Any]]
    facts: list[dict[str, Any]]
    reconciliations: list[dict[str, Any]]
    occurrences: list[dict[str, Any]]
    counts: dict[str, int]

    @property
    def blocking(self) -> bool:
        return any(item["severidade"] == "error" for item in self.occurrences)


def _is_empty(value: Any) -> bool:
    return value is None or value == ""


def _decimal(value: Any, scale: int, field: str, line: int) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ParseError(f"{field} não é numérico")
    if not math.isfinite(float(value)):
        raise ParseError(f"{field} não é finito")
    try:
        number = Decimal(str(value))
        quantum = Decimal(1).scaleb(-scale)
        with localcontext() as context:
            context.traps[Inexact] = True
            rounded = number.quantize(quantum)
    except (InvalidOperation, Inexact) as exc:
        raise ParseError(f"{field} excede a escala de {scale} casas") from exc
    if len(rounded.as_tuple().digits) > 18:
        raise ParseError(f"{field} excede DECIMAL(18,{scale})")
    return rounded


def _decimal_text(value: Decimal, scale: int) -> str:
    return f"{value:.{scale}f}"


def _excel_display_scale(book: xlrd.book.Book, sheet: xlrd.sheet.Sheet, row_index: int, col_index: int) -> int:
    """Read the number of displayed decimal places from the cell's XLS format."""
    cell = sheet.cell(row_index, col_index)
    try:
        xf = book.xf_list[cell.xf_index]
        format_string = book.format_map[xf.format_key].format_str.split(";", 1)[0]
    except (AttributeError, IndexError, KeyError) as exc:
        raise ParseError("Não foi possível determinar a escala exibida do subtotal Excel") from exc
    # Ignore quoted literals, bracketed colors/conditions and escaped formatting tokens.
    cleaned = re.sub(r'"[^"]*"|\[[^]]*\]|\\.', "", format_string)
    match = re.search(r"\.([0#?]+)", cleaned)
    return len(match.group(1)) if match else 0


def _subtotal_display_value(
    book: xlrd.book.Book, sheet: xlrd.sheet.Sheet, row_index: int, value: Any, line: int
) -> tuple[Decimal, int, bool]:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ParseError("Subtotal Valor não é numérico")
    scale = _excel_display_scale(book, sheet, row_index, 13)
    if scale > 2:
        raise ParseError("Subtotal Valor é exibido com mais de 2 casas; escala monetária requer decisão")
    raw = Decimal(str(value))
    quantum = Decimal(1).scaleb(-scale)
    displayed = raw.quantize(quantum, rounding=ROUND_HALF_UP)
    cents = displayed.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if len(cents.as_tuple().digits) > 18:
        raise ParseError("Subtotal Valor excede DECIMAL(18,2)")
    adjusted_for_display = raw != displayed
    return cents, scale, adjusted_for_display


def _detail_decimal(
    book: xlrd.book.Book,
    sheet: xlrd.sheet.Sheet,
    row_index: int,
    col_index: int,
    value: Any,
    scale: int,
    field: str,
    line: int,
) -> tuple[Decimal, bool]:
    """Accept only binary-conversion tails proven harmless by the XLS display format.

    Substantive precision beyond the contract scale is still a blocking parse error. Raw
    cell values remain in ``raw_cells_json`` in staging for audit.
    """
    try:
        return _decimal(value, scale, field, line), False
    except ParseError as original_error:
        if "excede a escala" not in str(original_error):
            raise
        display_scale = _excel_display_scale(book, sheet, row_index, col_index)
        if display_scale != scale:
            raise original_error
        try:
            raw = Decimal(str(value))
            quantum = Decimal(1).scaleb(-scale)
            displayed = raw.quantize(quantum, rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError) as exc:
            raise original_error from exc
        # XLS readers expose IEEE-754 values as decimal text. Permit only tiny conversion
        # tails (not real excess precision such as 1.235 in a cents-valued field).
        if abs(raw - displayed) > Decimal("0.00000001"):
            raise original_error
        if len(displayed.as_tuple().digits) > 18:
            raise ParseError(f"{field} excede DECIMAL(18,{scale})") from original_error
        return displayed, True


def _excel_date(book: xlrd.book.Book, value: Any, ctype: int, line: int) -> date:
    if ctype != xlrd.XL_CELL_DATE or not isinstance(value, (int, float)):
        raise ParseError("Emissão não é uma data Excel válida")
    try:
        result = xlrd.xldate_as_datetime(value, book.datemode).date()
    except (ValueError, OverflowError, xlrd.XLDateError) as exc:
        raise ParseError("Emissão contém serial Excel inválido") from exc
    if result.year < 2000 or result.year > 2099:
        raise ParseError("Emissão fora do intervalo de anos aceito")
    return result


def _cell_string(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise ParseError(f"{field} deve ser texto no XLS")
    result = value.strip()
    if not result:
        raise ParseError(f"{field} está vazio")
    return result


def _effective_ncols(sheet: xlrd.sheet.Sheet) -> int:
    """Exclude trailing cells that carry formatting but no source value."""
    for col_index in range(sheet.ncols - 1, -1, -1):
        if any(not _is_empty(sheet.cell_value(row_index, col_index)) for row_index in range(sheet.nrows)):
            return col_index + 1
    return 0


def _json_raw_row(sheet: xlrd.sheet.Sheet, row_index: int, ncols: int) -> str:
    cells = []
    for col_index in range(ncols):
        cell = sheet.cell(row_index, col_index)
        value = cell.value
        if isinstance(value, float) and not math.isfinite(value):
            value = str(value)
        cells.append({"coluna": col_index + 1, "tipo_xls": cell.ctype, "valor": value})
    return json.dumps(cells, ensure_ascii=False, separators=(",", ":"), default=str)


def _source_header(book: xlrd.book.Book, sheet: xlrd.sheet.Sheet) -> tuple[str, str, str | None]:
    company_value = sheet.cell_value(0, 1) if sheet.nrows > 0 and sheet.ncols > 1 else ""
    report_value = sheet.cell_value(2, 1) if sheet.nrows > 2 and sheet.ncols > 1 else ""
    company = str(company_value).strip() if company_value is not None else ""
    title = str(report_value).strip() if report_value is not None else ""
    if not company:
        raise ParseError("Cabeçalho sem identificação da empresa")
    if not title or "mapa" not in title.casefold():
        raise ParseError("Cabeçalho não identifica o relatório MapaEstVd")

    generated_at: str | None = None
    if sheet.nrows > 0 and sheet.ncols > 15:
        cell = sheet.cell(0, 15)
        if cell.ctype == xlrd.XL_CELL_DATE:
            try:
                generated_at = xlrd.xldate_as_datetime(cell.value, book.datemode).isoformat()
            except (ValueError, OverflowError, xlrd.XLDateError):
                generated_at = None
    return company, title, generated_at


def _row_classification(row: list[Any], line: int) -> str:
    nonempty = [value for value in row if not _is_empty(value)]
    if not nonempty:
        return "blank"
    first_value = row[0] if row else ""
    first = str(first_value).strip() if first_value is not None else ""
    normalized = first.casefold()
    if normalized.startswith("responsável") or normalized.startswith("responsavel"):
        return "responsible_header"
    if line <= 4:
        return "report_header"
    if re.match(r"^total\s*:\s*artigo\s*:", first, re.IGNORECASE):
        return "article_subtotal"
    if re.match(r"^artigo\s*:", first, re.IGNORECASE):
        return "group_marker"
    if normalized == "produto":
        return "column_header"
    if _DETAIL_LIKE.match(first):
        return "detail"
    if normalized.startswith("total"):
        return "report_total"
    if normalized.startswith("quantidade"):
        return "report_summary"
    return "unknown"


def parse_workbook(source: SourceFile, arquivo_sha256: str, execucao_id: int, data_execucao: str) -> ParsedWorkbook:
    """Read and classify every physical row in the complete XLS worksheet."""
    try:
        book = xlrd.open_workbook(str(source.path), on_demand=True, formatting_info=True)
    except Exception as exc:  # xlrd raises several format-specific exception classes
        raise ParseError(f"Não foi possível abrir o XLS ({type(exc).__name__})") from exc

    try:
        if len(book.sheet_names()) != 1:
            raise ParseError(f"Esperada uma aba fixa; encontrado(s) {len(book.sheet_names())}")
        sheet = book.sheet_by_index(0)
        ncols = _effective_ncols(sheet)
        if ncols != 16:
            raise ParseError(f"Esperadas 16 colunas de dados; encontrado(s) {ncols}")
        if "mapaestvd" not in sheet.name.casefold().replace(".", ""):
            raise ParseError("Aba XLS não corresponde ao layout MapaEstVd conhecido")
        company, report_title, generated_at = _source_header(book, sheet)

        scope = {
            "empresa": company,
            "empresa_origem": "cabecalho_xls",
            "filial": None,
            "filial_origem": "nao_informada",
            "filtros": None,
            "filtros_origem": "nao_informados",
            "cobertura_completa": False,
        }
        scope_json = json.dumps(scope, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        scope_hash = hashlib.sha256(scope_json.encode("utf-8")).hexdigest()

        counts: Counter[str] = Counter()
        rows: list[dict[str, Any]] = []
        facts: list[dict[str, Any]] = []
        reconciliations: list[dict[str, Any]] = []
        occurrences: list[dict[str, Any]] = []
        current_article: str | None = None
        current_article_line: int | None = None
        current_responsible: str | None = None
        current_responsible_line: int | None = None
        current_detail_count = 0
        current_value_cents = 0
        event_dates: list[date] = []
        seen_source_lines: set[int] = set()

        def occurrence(code: str, severity: str, line: int | None, message: str, details: dict[str, Any] | None = None) -> None:
            occurrences.append(
                {
                    "codigo": code,
                    "severidade": severity,
                    "linhaOrigem": line,
                    "mensagem": message,
                    "detalhes_json": json.dumps(details or {}, ensure_ascii=False, sort_keys=True),
                }
            )

        for row_index in range(sheet.nrows):
            line = row_index + 1
            raw_values = sheet.row_values(row_index, end_colx=ncols)
            row_class = _row_classification(raw_values, line)
            counts[row_class] += 1
            row_out: dict[str, Any] = {
                "linhaOrigem": line,
                "arquivo_sha256": arquivo_sha256,
                "execucaoCargaId": execucao_id,
                "dataDeExecucao": data_execucao,
                "classificacao": row_class,
                "Artigo_contexto": current_article,
                "Responsavel_contexto": current_responsible,
                "Responsavel_linha_origem": current_responsible_line,
                "Responsavel": None,
                "ProdutoTextoOriginal": None,
                "ID": None,
                "Artigo": None,
                "Produto": None,
                "Unidade": None,
                "Qtd": None,
                "Emissao": None,
                "Protocolo": None,
                "NF": None,
                "Valor": None,
                "raw_cells_json": _json_raw_row(sheet, row_index, ncols),
                "erro_parse": None,
            }

            first = str(raw_values[0]).strip() if raw_values and raw_values[0] is not None else ""
            if row_class == "responsible_header":
                match = _RESPONSIBLE_HEADER.fullmatch(first)
                responsible = match.group(1).strip() if match else ""
                if not responsible:
                    current_responsible = None
                    current_responsible_line = None
                    occurrence(
                        "RESPONSAVEL_CABECALHO_INVALIDO",
                        "error",
                        line,
                        "Cabeçalho Responsável sem valor textual após os dois-pontos.",
                    )
                else:
                    current_responsible = responsible
                    current_responsible_line = line
                row_out["Responsavel_contexto"] = current_responsible
                row_out["Responsavel_linha_origem"] = current_responsible_line

            elif row_class == "group_marker":
                if current_article is not None:
                    occurrence(
                        "ARTIGO_SEM_SUBTOTAL",
                        "error",
                        current_article_line,
                        "Um novo artigo começou antes do subtotal da seção anterior.",
                    )
                article = first.split(":", 1)[1].strip()
                if not article:
                    occurrence("ARTIGO_VAZIO", "error", line, "Marcador de artigo sem rótulo.")
                    current_article = None
                    current_article_line = None
                else:
                    current_article = article
                    current_article_line = line
                    current_detail_count = 0
                    current_value_cents = 0
                row_out["Artigo_contexto"] = current_article

            elif row_class == "detail":
                if current_article is None:
                    occurrence("DETALHE_SEM_ARTIGO", "error", line, "Linha de detalhe sem contexto Artigo válido.")
                    row_out["classificacao"] = "invalid_detail"
                    row_out["erro_parse"] = "DETALHE_SEM_ARTIGO"
                    counts["invalid_detail"] += 1
                    counts["detail"] -= 1
                else:
                    try:
                        if current_responsible is None:
                            raise ParseError("Linha de detalhe sem contexto Responsável válido")
                        match = _PRODUCT.fullmatch(first)
                        if not match:
                            raise ParseError("Produto não segue código + separador + descrição")
                        raw_id, product = match.groups()
                        if not product:
                            raise ParseError("Descrição do produto está vazia")
                        canonical_id = raw_id.lstrip("0") or "0"
                        unit = _cell_string(raw_values[5], "Un.")
                        quantity, quantity_display_adjusted = _detail_decimal(
                            book, sheet, row_index, 6, raw_values[6], 4, "Qtd.", line
                        )
                        emission = _excel_date(book, raw_values[7], sheet.cell_type(row_index, 7), line)
                        protocol = _cell_string(raw_values[8], "Protocolo")
                        nf = _cell_string(raw_values[9], "NF")
                        amount, amount_display_adjusted = _detail_decimal(
                            book, sheet, row_index, 13, raw_values[13], 2, "Valor", line
                        )
                        if quantity_display_adjusted:
                            counts["caudas_binarias_ajustadas_exibicao"] += 1
                        if amount_display_adjusted:
                            counts["caudas_binarias_ajustadas_exibicao"] += 1
                        if not (source.period_start <= emission <= source.period_end):
                            raise ParseError("Emissão fora do trimestre indicado pelo nome do arquivo")
                        if line in seen_source_lines:
                            raise ParseError("Identidade física de linha duplicada")
                        seen_source_lines.add(line)
                        amount_cents = int(amount * 100)
                        fact = {
                            "linhaOrigem": line,
                            "arquivo_sha256": arquivo_sha256,
                            "execucaoCargaId": execucao_id,
                            "arquivo_nome": Path(source.filename).stem,
                            "ID": canonical_id,
                            "Artigo": current_article,
                            "Responsavel": current_responsible,
                            "Produto": product,
                            "Unidade": unit,
                            "QtdTexto": _decimal_text(quantity, 4),
                            "QtdX10000": int(quantity * 10_000),
                            "Emissao": emission.isoformat(),
                            "Protocolo": protocol,
                            "NF": nf,
                            "ValorTexto": _decimal_text(amount, 2),
                            "ValorCentavos": amount_cents,
                            "ProdutoTextoOriginal": first,
                            "_qtd_decimal": quantity,
                            "_valor_decimal": amount,
                        }
                        facts.append(fact)
                        current_detail_count += 1
                        current_value_cents += amount_cents
                        event_dates.append(emission)
                        row_out.update(
                            {
                                "Artigo_contexto": current_article,
                                "Responsavel_contexto": current_responsible,
                                "Responsavel_linha_origem": current_responsible_line,
                                "Responsavel": current_responsible,
                                "ProdutoTextoOriginal": first,
                                "ID": canonical_id,
                                "Artigo": current_article,
                                "Produto": product,
                                "Unidade": unit,
                                "Qtd": quantity,
                                "Emissao": emission,
                                "Protocolo": protocol,
                                "NF": nf,
                                "Valor": amount,
                            }
                        )
                    except ParseError as exc:
                        row_out["classificacao"] = "invalid_detail"
                        row_out["erro_parse"] = str(exc)
                        counts["detail"] -= 1
                        counts["invalid_detail"] += 1
                        occurrence("DETALHE_INVALIDO", "error", line, str(exc))

            elif row_class == "article_subtotal":
                if current_article is None:
                    occurrence("SUBTOTAL_SEM_ARTIGO", "error", line, "Subtotal sem contexto de artigo.")
                else:
                    try:
                        subtotal, displayed_scale, adjusted_for_display = _subtotal_display_value(
                            book, sheet, row_index, raw_values[13], line
                        )
                        subtotal_cents = int(subtotal * 100)
                        difference = subtotal_cents - current_value_cents
                        status = "conciliada" if difference == 0 else "divergente"
                        reconciliations.append(
                            {
                                "tipo": "subtotal_artigo_valor",
                                "linhaOrigem": line,
                                "artigo": current_article,
                                "quantidade_detalhes": current_detail_count,
                                "soma_valor_centavos": current_value_cents,
                                "subtotal_valor_centavos": subtotal_cents,
                                "diferenca_centavos": difference,
                                "status": status,
                                "metricas_json": json.dumps(
                                    {
                                        "linha_inicio_artigo": current_article_line,
                                        "quantidade_detalhes": current_detail_count,
                                        "medida_comparada": "coluna_N_vs_soma_Valor_dos_detalhes",
                                        "escala_valor": 2,
                                        "escala_exibicao_subtotal": displayed_scale,
                                        "cauda_ajustada_apenas_para_exibicao": adjusted_for_display,
                                    },
                                    ensure_ascii=False,
                                    sort_keys=True,
                                ),
                            }
                        )
                        if difference != 0:
                            occurrence(
                                "SUBTOTAL_VALOR_DIVERGENTE",
                                "warning",
                                line,
                                "Subtotal de artigo difere da soma dos detalhes; os valores originais foram preservados.",
                                {"diferenca_centavos": difference, "artigo": current_article},
                            )
                    except ParseError as exc:
                        occurrence("SUBTOTAL_INVALIDO", "error", line, str(exc))
                    current_article = None
                    current_article_line = None
                    current_detail_count = 0
                    current_value_cents = 0

            elif row_class == "unknown":
                occurrence(
                    "LINHA_NAO_CLASSIFICADA",
                    "error",
                    line,
                    "Linha não vazia não reconhecida pelo contrato; publicação bloqueada.",
                    {"colunas_preenchidas": [index + 1 for index, value in enumerate(raw_values) if not _is_empty(value)]},
                )
            elif row_class == "report_total":
                # Totais gerais/de página são preservados no staging, nunca transformados em fato.
                pass
            elif row_class == "report_summary":
                # Rodapé agregado não é uma linha de venda.
                pass

            rows.append(row_out)

        if current_article is not None:
            occurrence(
                "ARTIGO_SEM_SUBTOTAL",
                "error",
                current_article_line,
                "A última seção de artigo não tem subtotal.",
            )
        if not facts:
            occurrence("ARQUIVO_SEM_DETALHES", "error", None, "Nenhuma linha de detalhe válida foi encontrada.")
        if not event_dates:
            coverage_start = source.period_start
            coverage_end = source.period_end
            occurrence("COBERTURA_SEM_DATAS", "error", None, "Não foi possível determinar cobertura por data de emissão.")
        else:
            coverage_start = min(event_dates)
            coverage_end = max(event_dates)

        if counts["unknown"]:
            counts["linhas_nao_classificadas"] = counts["unknown"]
        counts["detalhes_validos"] = len(facts)
        counts["divergencias_subtotal"] = sum(item["status"] == "divergente" for item in reconciliations)
        return ParsedWorkbook(
            source=source,
            company=company,
            report_title=report_title,
            generated_at=generated_at,
            scope_json=scope_json,
            scope_hash=scope_hash,
            period_start=source.period_start,
            period_end=source.period_end,
            coverage_start=coverage_start,
            coverage_end=coverage_end,
            coverage_complete=False,
            rows=rows,
            facts=facts,
            reconciliations=reconciliations,
            occurrences=occurrences,
            counts=dict(counts),
        )
    finally:
        book.release_resources()


def write_staging_parquet(parsed: ParsedWorkbook, path: Path) -> None:
    """Write every physical row to a typed, attempt-specific Parquet file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    schema = pa.schema(
        [
            ("linhaOrigem", pa.int32()),
            ("arquivo_sha256", pa.string()),
            ("execucaoCargaId", pa.int64()),
            ("dataDeExecucao", pa.string()),
            ("classificacao", pa.string()),
            ("Artigo_contexto", pa.string()),
            ("Responsavel_contexto", pa.string()),
            ("Responsavel_linha_origem", pa.int32()),
            ("Responsavel", pa.string()),
            ("ProdutoTextoOriginal", pa.string()),
            ("ID", pa.string()),
            ("Artigo", pa.string()),
            ("Produto", pa.string()),
            ("Unidade", pa.string()),
            ("Qtd", pa.decimal128(18, 4)),
            ("Emissao", pa.date32()),
            ("Protocolo", pa.string()),
            ("NF", pa.string()),
            ("Valor", pa.decimal128(18, 2)),
            ("raw_cells_json", pa.string()),
            ("erro_parse", pa.string()),
        ]
    )
    columns = {name: [row.get(name) for row in parsed.rows] for name in schema.names}
    arrays = [pa.array(columns[field.name], type=field.type) for field in schema]
    table = pa.Table.from_arrays(arrays, schema=schema)
    temp = path.with_suffix(path.suffix + ".tmp")
    pq.write_table(table, temp, compression="zstd", version="1.0")
    temp.replace(path)


def inspect_source_header(source: SourceFile) -> dict[str, Any]:
    """Read only the workbook identity needed to register a source/partition."""
    try:
        book = xlrd.open_workbook(str(source.path), on_demand=True)
    except Exception as exc:
        raise ParseError(f"Não foi possível abrir o XLS ({type(exc).__name__})") from exc
    try:
        if len(book.sheet_names()) != 1:
            raise ParseError(f"Esperada uma aba fixa; encontrado(s) {len(book.sheet_names())}")
        sheet = book.sheet_by_index(0)
        if sheet.ncols != 16:
            raise ParseError(f"Esperadas 16 colunas; encontrado(s) {sheet.ncols}")
        if "mapaestvd" not in sheet.name.casefold().replace(".", ""):
            raise ParseError("Aba XLS não corresponde ao layout MapaEstVd conhecido")
        company, report_title, generated_at = _source_header(book, sheet)
        scope = {
            "empresa": company,
            "empresa_origem": "cabecalho_xls",
            "filial": None,
            "filial_origem": "nao_informada",
            "filtros": None,
            "filtros_origem": "nao_informados",
            "cobertura_completa": False,
        }
        scope_json = json.dumps(scope, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return {
            "empresa": company,
            "relatorio": report_title,
            "gerado_em": generated_at,
            "escopo_json": scope_json,
            "escopo_hash": hashlib.sha256(scope_json.encode("utf-8")).hexdigest(),
        }
    finally:
        book.release_resources()
