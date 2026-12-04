import importlib.util
import json
import shutil
import sqlite3
from pathlib import Path

import pytest

from mapaestvd_etl.demo import CATALOG, generate_source
from mapaestvd_etl.hvac import load_hvac
from mapaestvd_etl.pipeline import load_all


PROJECT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('dashboard_build', PROJECT / 'dashboard/pipelines/build.py')
dashboard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dashboard)


@pytest.fixture
def demo_root(tmp_path, monkeypatch):
    root = tmp_path / 'project'
    shutil.copytree(PROJECT / 'sql', root / 'sql')
    raw = root / 'data/raw/MapaEstVd'
    raw.mkdir(parents=True)
    (root / 'data/.aldebaran-synthetic').touch()
    for quarter in range(1, 5):
        generate_source(raw / f'MapaEstVdQ{quarter}A2031.Xls', quarter)
    catalog = root / 'data/catalogo-demo.md'
    catalog.write_text(CATALOG, encoding='utf-8')
    assert load_all(root)['published'] == 4
    load_hvac(root, catalog)
    monkeypatch.setattr(dashboard, 'ROOT', root / 'dashboard')
    return root


def test_export_validation_accepts_rebuilt_synthetic_warehouse(demo_root):
    data = dashboard.verified_demo_data(demo_root / 'data/warehouse/analytics.sqlite', None, None)
    assert {row['nome'] for row in data['vendedores']['valores']} == {'Fulano'}


def test_synthetic_scenario_has_variety_and_is_reproducible(demo_root, tmp_path):
    regenerated = tmp_path / 'quarter.xls'
    generate_source(regenerated, 1)
    assert regenerated.read_bytes() == (demo_root / 'data/raw/MapaEstVd/MapaEstVdQ1A2031.Xls').read_bytes()
    database = demo_root / 'data/warehouse/analytics.sqlite'
    with sqlite3.connect(database) as connection:
        days = connection.execute('''SELECT "Emissão",SUM(ValorCentavos) FROM vw_itens_venda
                                     GROUP BY "Emissão" ORDER BY "Emissão"''').fetchall()
        models = connection.execute('SELECT COUNT(DISTINCT composicao_id) FROM vw_hvac_conjuntos_documento WHERE conjuntos_vendidos>0').fetchone()[0]
        returns = connection.execute('SELECT COALESCE(SUM(conjuntos_devolvidos),0) FROM vw_hvac_conjuntos_documento').fetchone()[0]
    assert len(days) > 250
    assert len({total for _, total in days}) > 100
    assert models == 4 and returns > 1
    from datetime import date
    assert all(date.fromisoformat(day).weekday() != 6 for day, _ in days)


def test_export_replaces_source_timestamps_with_synthetic_date(demo_root):
    database = demo_root / 'data/warehouse/analytics.sqlite'
    local = dashboard.extract(database, '2031-01-01', '2031-03-31')
    exported = dashboard.verified_demo_data(database, '2031-01-01', '2031-03-31')
    assert exported['meta']['hvac']['processado_em'] == dashboard.SYNTHETIC_ORIGIN_TIMESTAMP
    assert all(r['dataDeExecucao'] == dashboard.SYNTHETIC_ORIGIN_TIMESTAMP for r in exported['meta']['releases'])
    assert exported['vendas'] == local['vendas']


def test_export_validation_rejects_altered_warehouse(demo_root):
    database = demo_root / 'data/warehouse/analytics.sqlite'
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE fato_item_documento SET Responsavel='DADO CONFIDENCIAL TESTE'")
    with pytest.raises(ValueError, match='diverge do cenário sintético'):
        dashboard.verified_demo_data(database, None, None)


def test_export_validation_rejects_changed_invoice_number(demo_root):
    database = demo_root / 'data/warehouse/analytics.sqlite'
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE fato_item_documento SET NF='OUTRA-NOTA' WHERE rowid=(SELECT MIN(rowid) FROM fato_item_documento)")
    with pytest.raises(ValueError, match='diverge do cenário sintético'):
        dashboard.verified_demo_data(database, None, None)


def test_date_filter_does_not_hide_an_altered_record(demo_root):
    database = demo_root / 'data/warehouse/analytics.sqlite'
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE fato_item_documento SET Responsavel='OUTRO' WHERE Emissao=(SELECT MAX(Emissao) FROM fato_item_documento)")
    with pytest.raises(ValueError, match='diverge do cenário sintético'):
        dashboard.verified_demo_data(database, '2031-01-01', '2031-01-31')


@pytest.mark.parametrize('table,column', [
    ('ctl_carga', 'dataDeExecucao'),
    ('ctl_hvac_processamento', 'processado_em'),
])
@pytest.mark.parametrize('value', ['DADO CONFIDENCIAL TESTE', '2045-07-18T15:42:31+00:00'])
def test_export_does_not_disclose_source_timestamp(demo_root, table, column, value):
    database = demo_root / 'data/warehouse/analytics.sqlite'
    with sqlite3.connect(database) as connection:
        connection.execute(f"UPDATE {table} SET {column}=?", (value,))
    exported = dashboard.verified_demo_data(database, None, None)
    assert value not in json.dumps(exported, ensure_ascii=False)
    assert exported['meta']['hvac']['processado_em'] == dashboard.SYNTHETIC_ORIGIN_TIMESTAMP
    assert all(r['dataDeExecucao'] == dashboard.SYNTHETIC_ORIGIN_TIMESTAMP for r in exported['meta']['releases'])


def test_export_validation_rejects_external_or_unmarked_warehouse(demo_root, tmp_path):
    database = demo_root / 'data/warehouse/analytics.sqlite'
    external = tmp_path / 'other.sqlite'
    shutil.copyfile(database, external)
    with pytest.raises(ValueError, match='somente o warehouse local'):
        dashboard.verified_demo_data(external, None, None)
    (demo_root / 'data/.aldebaran-synthetic').unlink()
    with pytest.raises(ValueError, match='Marcador'):
        dashboard.verified_demo_data(database, None, None)


def test_export_uses_new_opaque_invoice_tokens_per_snapshot(demo_root, tmp_path, monkeypatch):
    database = demo_root / 'data/warehouse/analytics.sqlite'
    monkeypatch.setattr(dashboard, 'render', lambda data, directory: directory.mkdir(parents=True))
    first = dashboard.build(database, output=tmp_path / 'output')
    second = dashboard.build(database, output=tmp_path / 'output')
    snapshots = [json.loads((path / 'data/snapshot.json').read_text()) for path in (first, second)]
    tokens = [{token for day in data['vendas']['dias'] for token in day['nfs']} for data in snapshots]
    with sqlite3.connect(database) as connection:
        expected = connection.execute('SELECT COUNT(DISTINCT NF) FROM vw_itens_venda WHERE ValorCentavos>0').fetchone()[0]
    assert len(tokens[0]) == len(tokens[1]) == expected
    assert tokens[0].isdisjoint(tokens[1])
    assert all(len(token) == 32 for group in tokens for token in group)


def test_invoice_tokens_preserve_identity_across_days():
    data = {'vendas': {'dias': [{'nfs': [0, 1]}, {'nfs': [0, 2]}]}}
    dashboard.anonymize_invoice_ids(data)
    first, second = (day['nfs'] for day in data['vendas']['dias'])
    assert first[0] == second[0]
    assert len(set(first + second)) == 3
