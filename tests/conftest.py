from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import xlwt

from mapaestvd_etl.discovery import SourceFile


def make_xls(
    path: Path,
    *,
    subtotal_value: float = 1.239999999999,
    detail_value: float = 1.24,
    second_responsible: str | None = None,
    second_detail_value: float | None = None,
    unknown_row: bool = False,
    emission_date: date = date(2026, 1, 15),
) -> SourceFile:
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook = xlwt.Workbook()
    sheet = workbook.add_sheet("MapaEstVd")
    money_style = xlwt.easyxf(num_format_str="#,##0.00")
    quantity_style = xlwt.easyxf(num_format_str="0.0000")
    date_style = xlwt.easyxf(num_format_str="DD/MM/YYYY")

    sheet.write(0, 1, "EMPRESA TESTE")
    sheet.write(0, 12, "Data..:")
    sheet.write(0, 15, datetime(2026, 11, 2), xlwt.easyxf(num_format_str="DD/MM/YYYY"))
    sheet.write(1, 12, "Hora..:")
    sheet.write(1, 15, datetime(2026, 11, 2, 12, 0), xlwt.easyxf(num_format_str="DD/MM/YYYY HH:MM"))
    sheet.write(2, 1, "Mapa Est. de Vendas")
    sheet.write(3, 0, "Responsável: TESTE")
    sheet.write(4, 0, "Artigo: TESTE")
    sheet.write(5, 0, "Produto")
    sheet.write(5, 3, "Qtd. Estoque")
    sheet.write(5, 5, "Unidade")
    sheet.write(5, 6, "Quantidade")
    sheet.write(5, 7, "Data Emissão")
    sheet.write(5, 8, "Protocolo")
    sheet.write(5, 9, "NF Nº")
    sheet.write(5, 13, "Total Venda")
    sheet.write(6, 0, "0000000123 - PRODUTO TESTE")
    sheet.write(6, 5, "UN")
    sheet.write(6, 6, 1.25, quantity_style)
    sheet.write(6, 7, datetime(emission_date.year, emission_date.month, emission_date.day), date_style)
    sheet.write(6, 8, "P-1")
    sheet.write(6, 9, "N-1")
    sheet.write(6, 13, detail_value, money_style)
    subtotal_row = 7
    if second_responsible is not None:
        sheet.write(7, 0, f"Responsável: {second_responsible}")
        sheet.write(8, 0, "0000000124 - SEGUNDO PRODUTO TESTE")
        sheet.write(8, 5, "UN")
        sheet.write(8, 6, 2.0, quantity_style)
        sheet.write(8, 7, datetime(emission_date.year, emission_date.month, emission_date.day), date_style)
        sheet.write(8, 8, "P-2")
        sheet.write(8, 9, "N-2")
        sheet.write(8, 13, detail_value if second_detail_value is None else second_detail_value, money_style)
        subtotal_row = 9
    sheet.write(subtotal_row, 0, "Total: Artigo: TESTE")
    sheet.write(subtotal_row, 13, subtotal_value, money_style)
    sheet.write(subtotal_row + 1, 0, "Total: Relatório")
    sheet.write(subtotal_row + 1, 13, subtotal_value, money_style)
    sheet.write(subtotal_row + 2, 0, "Quantidade total")
    if unknown_row:
        sheet.write(10, 0, "Rótulo inesperado")
    # Um formato residual em Q é metadado visual, não uma 17ª coluna de dados.
    sheet.write(0, 16, "", xlwt.easyxf(num_format_str="0.00"))
    workbook.save(str(path))
    return SourceFile(path, path.name, 2026, 1, date(2026, 1, 1), date(2026, 3, 31))
