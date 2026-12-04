from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .db import connect_db, initialize_database
from .legacy import load_legacy, verify_legacy
from .pipeline import load_all, status_report, verify_database
from .storage import retention_candidates


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mapaestvd-etl", description="ETL local para o relatório MapaEstVd")
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path.cwd(),
        help="Raiz do projeto de demonstração (padrão: diretório atual)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    load = subparsers.add_parser("load", help="Descobrir e carregar todos os MapaEstVd elegíveis")
    load.add_argument(
        "--reprocess",
        action="store_true",
        help="Reprocessar explicitamente hashes que já tiveram publicação bem-sucedida",
    )
    load.add_argument(
        "--replace-existing-period",
        action="store_true",
        help="Permitir que novo hash substitua a revisão ativa do mesmo período/escopo",
    )

    subparsers.add_parser("verify", help="Verificar integridade, linhagem, Parquets e aceite das fontes")
    subparsers.add_parser("status", help="Listar estado atual das execuções")
    subparsers.add_parser("legacy-load", help="Carregar os relatórios sintéticos do sistema legado")
    subparsers.add_parser("legacy-verify", help="Verificar hashes, contagens e conteúdo do histórico legado")

    hvac = subparsers.add_parser("hvac-load", help="Carregar catálogo HVAC, reconhecer documentos e exportar cadastro CSV")
    hvac.add_argument("--source", type=Path, help="Markdown do catálogo; padrão: composicaoProdutosHVAC.md")
    subparsers.add_parser("hvac-refresh", help="Recalcular HVAC usando catálogo ativo e releases ativas")
    subparsers.add_parser("hvac-verify", help="Verificar atualidade, conservação e integridade HVAC")

    cleanup = subparsers.add_parser("cleanup", help="Auditar retenção de Parquets de cargas falhas")
    cleanup.add_argument("--apply", action="store_true", help="Aplicar exclusões elegíveis (padrão: dry-run)")
    cleanup.add_argument("--retention-days", type=int, default=30)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = args.project_root.resolve()

    try:
        if args.command == "load":
            report = load_all(
                root,
                reprocess=args.reprocess,
                replace_existing=args.replace_existing_period,
            )
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            if report["failed"]:
                return 1
            return 0

        if args.command == "legacy-load":
            report = load_legacy(root)
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "legacy-verify":
            report = verify_legacy(root)
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["ok"] else 1

        database = root / "data" / "warehouse" / "analytics.sqlite"
        if args.command.startswith("hvac-"):
            from .hvac import initialize_hvac_database, load_hvac, refresh_recognition, verify_hvac
            if args.command == "hvac-load":
                report = load_hvac(root, args.source.resolve() if args.source else None)
            else:
                initialize_hvac_database(database, root)
                connection = connect_db(database)
                try:
                    report = refresh_recognition(connection) if args.command == "hvac-refresh" else verify_hvac(connection)
                finally:
                    connection.close()
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report.get("ok", True) else 1

        if args.command == "status":
            print(json.dumps(status_report(root), ensure_ascii=False, indent=2, sort_keys=True))
            return 0

        if args.command == "verify":
            report = verify_database(root)
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["ok"] else 1

        if args.command == "cleanup":
            if not database.is_file():
                print(json.dumps({"eligible_attempts": 0, "files": [], "applied": False}))
                return 0
            initialize_database(database, root)
            connection = connect_db(database)
            try:
                candidates = retention_candidates(
                    connection,
                    root,
                    retention_days=args.retention_days,
                )
                result = []
                for attempt in candidates:
                    files = []
                    for path in attempt["files"]:
                        if args.apply:
                            path.unlink()
                        files.append(str(path))
                    result.append(
                        {
                            "execucaoCargaId": attempt["execucaoCargaId"],
                            "falha_em": attempt["falha_em"],
                            "parquets": files,
                        }
                    )
                print(
                    json.dumps(
                        {
                            "retention_days": args.retention_days,
                            "eligible_attempts": len(result),
                            "applied": bool(args.apply),
                            "attempts": result,
                        },
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                )
            finally:
                connection.close()
            return 0

    except Exception as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
