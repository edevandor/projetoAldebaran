from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from mapaestvd_etl.legacy import (
    LegacyFormatError,
    generate_legacy_excluded_reports,
    generate_legacy_sales,
    load_legacy,
    parse_legacy_sales,
    verify_legacy,
)


def test_parser_reconstructs_synthetic_sales_and_flags_regressed_years(tmp_path):
    source = generate_legacy_sales(tmp_path / "vendas_analitico.rel")
    records, counts = parse_legacy_sales(source)

    assert len(records) > 400
    assert counts["itens"] == len(records)
    assert min(row["data_emissao"].year for row in records) == 2002
    assert max(row["data_emissao"].year for row in records) == 2022
    assert any(row["confianca_data"] == "inferida_suspeita" for row in records)
    assert all(len(row["codigo"]) == 6 and row["valor_centavos"] > 0 for row in records)


@pytest.mark.parametrize(
    ("title", "excluded_key"),
    [("sales_summary", "excluidas_agregadas"), ("purchases", "excluidas_compras")],
)
def test_parser_classifies_non_sales_reports_without_publishing_rows(tmp_path, title, excluded_key):
    paths = generate_legacy_excluded_reports(tmp_path)
    records, counts = parse_legacy_sales(paths[title])
    assert records == []
    assert counts[excluded_key] == 1


def test_legacy_load_is_idempotent_separate_and_verified(tmp_path):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).resolve().parents[1] / "sql", project / "sql")
    legacy_dir = project / "data" / "legacy"
    legacy_dir.mkdir(parents=True)
    (project / "data" / ".aldebaran-synthetic").touch()
    generate_legacy_sales(legacy_dir / "vendas_analitico.rel")
    generate_legacy_excluded_reports(legacy_dir)

    first = load_legacy(project)
    second = load_legacy(project)
    assert next(r for r in first["resultados"] if r["arquivo"] == "vendas_analitico.rel")["itens"] > 400
    assert all(r["acao"] == "ja_publicada" for r in second["resultados"])
    assert verify_legacy(project)["ok"]
    with sqlite3.connect(project / "data" / "warehouse" / "analytics.sqlite") as connection:
        assert connection.execute("SELECT COUNT(*) FROM vw_itens_legado").fetchone()[0] > 400
        assert connection.execute("SELECT COUNT(*) FROM vw_historico_comercial WHERE sistemaOrigem='LEGADO'").fetchone()[0] > 400
        assert connection.execute("SELECT COUNT(*) FROM fato_item_legado WHERE load_id IN (SELECT load_id FROM ctl_legado_carga WHERE classificacao!='vendas_analitico')").fetchone()[0] == 0


def test_changed_legacy_source_is_blocked_after_first_publication(tmp_path):
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).resolve().parents[1] / "sql", project / "sql")
    legacy_dir = project / "data" / "legacy"
    legacy_dir.mkdir(parents=True)
    (project / "data" / ".aldebaran-synthetic").touch()
    generate_legacy_sales(legacy_dir / "vendas_analitico.rel")
    generate_legacy_excluded_reports(legacy_dir)
    load_legacy(project)
    database = project / "data" / "warehouse" / "analytics.sqlite"
    with sqlite3.connect(database) as connection:
        before = connection.execute(
            "SELECT (SELECT COUNT(*) FROM ctl_legado_carga), "
            "(SELECT COUNT(*) FROM fato_item_legado)"
        ).fetchone()
    with (legacy_dir / "vendas_analitico.rel").open("a", encoding="latin-1") as stream:
        stream.write("\n")
    with pytest.raises(LegacyFormatError):
        load_legacy(project)
    with sqlite3.connect(database) as connection:
        after = connection.execute(
            "SELECT (SELECT COUNT(*) FROM ctl_legado_carga), "
            "(SELECT COUNT(*) FROM fato_item_legado)"
        ).fetchone()
    assert after == before
