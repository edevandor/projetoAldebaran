"""Cria uma demonstração comercial fictícia e executa o pipeline local."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from pathlib import Path
import random
import subprocess
import sys
import tempfile

import xlwt

from .db import connect_db
from .hvac import load_hvac, verify_hvac
from .legacy import generate_legacy_excluded_reports, generate_legacy_sales, load_legacy, verify_legacy
from .pipeline import load_all, verify_database


CATALOG = """# Catálogo fictício
## Composições registradas
### Brisa | Marca Exemplo | Hi Wall | 12000

- ID Condensadora: `101`.
- ID Evaporadora: `102`.
- ID Painel: `NA`.

### Ventus | Marca Exemplo | Hi Wall | 18000

- ID único do aparelho completo: `201`.
- ID Painel: `NA`.

### Aurora | Marca Exemplo B | Hi Wall | 9000

- ID Condensadora: `301`.
- ID Evaporadora: `302`.
- ID Painel: `NA`.

### Horizonte | Marca Exemplo C | Portátil | 12000

- ID único do aparelho completo: `401`.
- ID Painel: `NA`.
"""


def generate_source(path: Path, quarter: int) -> None:
    book = xlwt.Workbook()
    sheet = book.add_sheet("MapaEstVd")
    money = xlwt.easyxf(num_format_str="0.00")
    quantity = xlwt.easyxf(num_format_str="0.0000")
    day = xlwt.easyxf(num_format_str="DD/MM/YYYY")
    sheet.write(0, 1, "EMPRESA FICTÍCIA")
    sheet.write(0, 15, datetime(2032, 1, 1), day)
    sheet.write(2, 1, "Mapa de vendas fictício")
    sheet.write(3, 0, "Responsável: Fulano")
    sheet.write(4, 0, "Artigo: Equipamentos")
    for col, label in [(0, "Produto"), (5, "Unidade"), (6, "Quantidade"),
                       (7, "Data Emissão"), (8, "Protocolo"), (9, "NF Nº"), (13, "Total Venda")]:
        sheet.write(5, col, label)
    index = 6
    total_cents = 0
    rng = random.Random(731204 + quarter)
    # As marcas, preços, variações e fechamentos são inventados, sem fonte real.
    models = [((101, "UNIDADE EXTERNA BRISA", 119900), (102, "UNIDADE INTERNA BRISA", 79900)),
              ((201, "EQUIPAMENTO INTEGRADO VENTUS", 189900),),
              ((301, "UNIDADE EXTERNA AURORA", 109900), (302, "UNIDADE INTERNA AURORA", 69900)),
              ((401, "EQUIPAMENTO PORTATIL HORIZONTE", 159900),)]
    closures = {(1, 1), (5, 1), (12, 25)}
    first_month = quarter * 3 - 2
    current = datetime(2031, first_month, 1)
    end = datetime(2032, 1, 1) if quarter == 4 else datetime(2031, first_month + 3, 1)
    while current < end:
        # Domingos, fechamentos fictícios e parte dos sábados não têm movimento.
        if current.weekday() == 6 or (current.month, current.day) in closures or (current.weekday() == 5 and rng.randrange(3) == 0):
            current += timedelta(days=1)
            continue
        for sale in range(rng.randint(1, 3)):
            model = rng.choice(models)
            units = rng.choices((1, 2, 3), weights=(7, 2, 1))[0]
            adjustment = rng.randint(-8, 12)
            document = f"S-{current:%Y%m%d}-{sale + 1:02d}"
            for product, label, unit_cents in model:
                cents = ((unit_cents * (100 + adjustment) + 50) // 100) * units
                sheet.write(index, 0, f"{product:06d} - {label}")
                sheet.write(index, 5, "UN")
                sheet.write(index, 6, units, quantity)
                sheet.write(index, 7, current, day)
                sheet.write(index, 8, f"P-{document}")
                sheet.write(index, 9, document)
                sheet.write(index, 13, cents / 100, money)
                total_cents += cents
                index += 1
        # Devoluções só representam aparelhos completos, nunca uma venda negativa isolada de peça.
        if current.day in (9, 20) and current.month % 2 == 0:
            product, label, unit_cents = rng.choice((models[1][0], models[3][0]))
            document = f"D-{current:%Y%m%d}"
            sheet.write(index, 0, f"{product:06d} - {label}")
            sheet.write(index, 5, "UN")
            sheet.write(index, 6, -1, quantity)
            sheet.write(index, 7, current, day)
            sheet.write(index, 8, f"P-{document}")
            sheet.write(index, 9, document)
            sheet.write(index, 13, -unit_cents / 100, money)
            total_cents -= unit_cents
            index += 1
        current += timedelta(days=1)
    sheet.write(index, 0, "Total: Artigo: Equipamentos")
    sheet.write(index, 13, total_cents / 100, money)
    sheet.write(index + 1, 0, "Total: Relatório")
    sheet.write(index + 1, 13, total_cents / 100, money)
    book.save(str(path))


def generate_legacy_demo(directory: Path) -> list[Path]:
    """Create a deterministic legacy fixture set without overwriting edits."""
    directory.mkdir(parents=True, exist_ok=True)
    expected_names = {"vendas_analitico.rel", "vendas_sintetico.rel", "compras_analitico.rel"}
    generated: dict[str, Path] = {}
    with tempfile.TemporaryDirectory() as temporary:
        temp = Path(temporary)
        sales = generate_legacy_sales(temp / "vendas_analitico.rel")
        excluded = generate_legacy_excluded_reports(temp)
        generated = {sales.name: sales, **{path.name: path for path in excluded.values()}}
        for name, expected in generated.items():
            target = directory / name
            if target.exists() and target.read_bytes() != expected.read_bytes():
                raise RuntimeError(f"Fonte legada sintética foi alterada: {target}")
            if not target.exists():
                target.write_bytes(expected.read_bytes())
    if {path.name for path in directory.iterdir() if path.is_file()} != expected_names:
        raise RuntimeError("O diretório legado contém arquivos além dos três cenários sintéticos")
    return [directory / name for name in sorted(expected_names)]


def main() -> None:
    parser = argparse.ArgumentParser(description="Gerar dados fictícios e executar a demonstração")
    parser.add_argument("command", choices=["demo"])
    parser.parse_args()
    root = Path.cwd()
    if not (root / "sql" / "schema.sql").is_file():
        parser.error("Execute a partir da raiz do projeto")
    data = root / "data"
    marker = data / ".aldebaran-synthetic"
    if data.exists() and not marker.is_file():
        parser.error("O diretório data já existe e não pertence à demonstração")
    raw = data / "raw" / "MapaEstVd"
    raw.mkdir(parents=True, exist_ok=True)
    marker.touch(exist_ok=True)
    for quarter in range(1, 5):
        path = raw / f"MapaEstVdQ{quarter}A2031.Xls"
        if not path.exists():
            generate_source(path, quarter)
        else:
            with tempfile.TemporaryDirectory() as directory:
                expected = Path(directory) / path.name
                generate_source(expected, quarter)
                if path.read_bytes() != expected.read_bytes():
                    raise RuntimeError(f"Fonte da demonstração foi alterada: {path}")
    if set(raw.iterdir()) != {raw / f"MapaEstVdQ{quarter}A2031.Xls" for quarter in range(1, 5)}:
        raise RuntimeError("O diretório de entradas contém arquivos adicionais")
    legacy_directory = data / "legacy"
    generate_legacy_demo(legacy_directory)
    catalog = data / "catalogo-demo.md"
    if not catalog.exists():
        catalog.write_text(CATALOG, encoding="utf-8")
    elif catalog.read_text(encoding="utf-8") != CATALOG:
        raise RuntimeError("O catálogo da demonstração foi alterado")
    report = load_all(root)
    if report["failed"]:
        raise RuntimeError(f"Falha na carga: {report}")
    if not verify_database(root)["ok"]:
        raise RuntimeError("Verificação do warehouse falhou")
    legacy_report = load_legacy(root)
    if not any(result["acao"] == "vendas_analitico" and result["itens"] > 0
               for result in legacy_report["resultados"]):
        raise RuntimeError("A demonstração legada não publicou itens analíticos sintéticos")
    if not verify_legacy(root)["ok"]:
        raise RuntimeError("Verificação do histórico legado falhou")
    hvac = load_hvac(root, catalog)
    if not hvac.get("ok", True):
        raise RuntimeError(f"Falha no catálogo: {hvac}")
    connection = connect_db(data / "warehouse" / "analytics.sqlite")
    try:
        if not verify_hvac(connection)["ok"]:
            raise RuntimeError("Verificação do catálogo falhou")
    finally:
        connection.close()
    subprocess.run([sys.executable, str(root / "dashboard" / "pipelines" / "build.py")], check=True)
    print("Demonstração concluída. Painéis em dashboard/entregas/atual/dashboards/.")


if __name__ == "__main__":
    main()
