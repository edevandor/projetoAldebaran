import importlib.util
from pathlib import Path
import zipfile

import pytest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('package_demo', ROOT / 'scripts/package_demo.py')
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_package_is_allowlisted_and_replaces_existing_file(tmp_path):
    output = module.package(tmp_path / 'demo.zip')
    with zipfile.ZipFile(output) as archive:
        assert set(archive.namelist()) == set(module.FILES)
        assert not any(name.startswith(('data/', '.venv/', 'dashboard/build/')) for name in archive.namelist())
        assert archive.testzip() is None
    output.write_bytes(b'pacote antigo')
    module.package(output)
    with zipfile.ZipFile(output) as archive:
        assert set(archive.namelist()) == set(module.FILES)
        assert archive.testzip() is None


def test_package_rejects_missing_allowlisted_file(tmp_path, monkeypatch):
    output = tmp_path / 'demo.zip'
    output.write_bytes(b'pacote anterior')
    monkeypatch.setattr(module, 'FILES', ('arquivo-inexistente',))
    with pytest.raises(ValueError, match='ausente'):
        module.package(output)
    assert output.read_bytes() == b'pacote anterior'


def test_package_rejects_source_file_as_output():
    with pytest.raises(ValueError, match='arquivo de origem'):
        module.package(ROOT / 'README.md')
