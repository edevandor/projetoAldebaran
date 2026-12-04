from __future__ import annotations

from mapaestvd_etl.parser import parse_workbook

from conftest import make_xls


def test_binary_float_tail_in_detail_and_subtotal_uses_declared_excel_scale(tmp_path):
    source = make_xls(
        tmp_path / "MapaEstVdQ1A2026.Xls",
        subtotal_value=1.239999999999,
        detail_value=1.239999999999,
    )

    parsed = parse_workbook(source, "a" * 64, 7, "2026-11-02T12:00:00-03:00")

    assert not parsed.blocking
    assert parsed.counts["detalhes_validos"] == 1
    assert parsed.reconciliations[0]["status"] == "conciliada"
    assert parsed.reconciliations[0]["diferenca_centavos"] == 0
    assert parsed.facts[0]["ValorTexto"] == "1.24"
    assert parsed.counts["caudas_binarias_ajustadas_exibicao"] == 1


def test_real_detail_precision_beyond_contract_still_blocks_publication(tmp_path):
    source = make_xls(
        tmp_path / "MapaEstVdQ1A2026.Xls",
        subtotal_value=1.24,
        detail_value=1.235,
    )

    parsed = parse_workbook(source, "d" * 64, 10, "2026-11-02T12:00:00-03:00")

    assert parsed.blocking
    assert parsed.counts["detalhes_validos"] == 0
    assert any(item["codigo"] == "DETALHE_INVALIDO" for item in parsed.occurrences)


def test_real_subtotal_difference_is_warning_not_silent_adjustment(tmp_path):
    source = make_xls(tmp_path / "MapaEstVdQ1A2026.Xls", subtotal_value=1.25)

    parsed = parse_workbook(source, "b" * 64, 8, "2026-11-02T12:00:00-03:00")

    assert not parsed.blocking
    assert parsed.reconciliations[0]["status"] == "divergente"
    assert parsed.reconciliations[0]["diferenca_centavos"] == 1
    assert any(item["codigo"] == "SUBTOTAL_VALOR_DIVERGENTE" for item in parsed.occurrences)


def test_unrecognized_nonempty_row_blocks_publication(tmp_path):
    source = make_xls(tmp_path / "MapaEstVdQ1A2026.Xls", unknown_row=True)

    parsed = parse_workbook(source, "c" * 64, 9, "2026-11-02T12:00:00-03:00")

    assert parsed.blocking
    assert parsed.counts["unknown"] == 1
    assert any(item["codigo"] == "LINHA_NAO_CLASSIFICADA" for item in parsed.occurrences)


def test_responsible_changes_at_the_next_header_and_is_attached_to_each_detail(tmp_path):
    source = make_xls(
        tmp_path / "MapaEstVdQ1A2026.Xls",
        subtotal_value=2.48,
        detail_value=1.24,
        second_responsible="OUTRA PESSOA",
    )

    parsed = parse_workbook(source, "e" * 64, 11, "2026-11-05T12:00:00-03:00")

    assert not parsed.blocking
    assert parsed.counts["detalhes_validos"] == 2
    assert [fact["Responsavel"] for fact in parsed.facts] == ["TESTE", "OUTRA PESSOA"]
    details = [row for row in parsed.rows if row["classificacao"] == "detail"]
    assert [row["Responsavel_linha_origem"] for row in details] == [4, 8]
    assert parsed.reconciliations[0]["diferenca_centavos"] == 0
