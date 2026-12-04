#!/usr/bin/env python3
"""Cria um ZIP de fontes da demonstração a partir de uma lista explícita."""
import argparse
import os
from pathlib import Path
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = (
    '.gitignore', '.github/workflows/ci.yml', 'README.md', 'TERCEIROS.md', 'pyproject.toml', 'uv.lock',
    'contracts/mapaestvd.json',
    'dashboard/package.json', 'dashboard/package-lock.json',
    'dashboard/pipelines/build.py',
    'dashboard/src/dashboard.css', 'dashboard/src/dashboard.html',
    'dashboard/src/dashboard.js', 'dashboard/src/hvac-logistics.css',
    'dashboard/src/hvac-logistics.js',
    'dashboard/tests/browser.cjs', 'dashboard/tests/hvac-logistics.cjs',
    'dashboard/tests/test_pipeline.py',
    'dashboard/vendor/echarts.min.js', 'dashboard/vendor/LICENSE-echarts.txt',
    'dashboard/vendor/NOTICE-echarts.txt', 'dashboard/vendor/LICENSE-d3.txt',
    'scripts/package_demo.py',
    'sql/hvac_queries.sql', 'sql/hvac_schema.sql', 'sql/hvac_views.sql',
    'sql/schema.sql', 'sql/views.sql',
    'src/mapaestvd_etl/__init__.py', 'src/mapaestvd_etl/cli.py',
    'src/mapaestvd_etl/db.py', 'src/mapaestvd_etl/demo.py',
    'src/mapaestvd_etl/discovery.py', 'src/mapaestvd_etl/hvac.py',
    'src/mapaestvd_etl/legacy.py',
    'src/mapaestvd_etl/parser.py', 'src/mapaestvd_etl/pipeline.py',
    'src/mapaestvd_etl/storage.py',
    'tests/conftest.py', 'tests/test_demo_export.py', 'tests/test_hvac.py', 'tests/test_legacy.py',
    'tests/test_parser_regressions.py', 'tests/test_pipeline_integration.py',
    'tests/test_package_demo.py',
)


def package(output: Path) -> Path:
    output = output.absolute()
    if output.resolve() in {(ROOT / name).resolve() for name in FILES}:
        raise ValueError('O destino não pode substituir um arquivo de origem')
    if len(set(FILES)) != len(FILES):
        raise ValueError('Lista de arquivos contém duplicatas')
    sources = {}
    for name in FILES:
        path = ROOT / name
        if any(part.is_symlink() for part in (path, *path.parents) if part != ROOT.parent):
            raise ValueError(f'Link simbólico não permitido: {name}')
        if not path.is_file() or not path.resolve().is_relative_to(ROOT):
            raise ValueError(f'Arquivo obrigatório ausente ou fora do projeto: {name}')
        sources[name] = path.read_bytes()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.aldebaran-package-', dir=output.parent) as temp:
        archive = Path(temp) / 'package.zip'
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
            for name, content in sources.items():
                z.writestr(name, content)
        with zipfile.ZipFile(archive) as z:
            if sorted(z.namelist()) != sorted(FILES) or z.testzip() is not None:
                raise ValueError('Conteúdo do pacote inválido')
            if any(z.read(name) != content for name, content in sources.items()):
                raise ValueError('Conteúdo do pacote diverge das fontes')
        # Substituição atômica apenas depois de validar o ZIP completo.
        os.replace(archive, output)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', nargs='?', type=Path, default=ROOT / 'dist/aldebaran-demo.zip')
    print(package(parser.parse_args().output))


if __name__ == '__main__':
    main()
