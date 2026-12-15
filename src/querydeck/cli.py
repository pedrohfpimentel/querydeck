from __future__ import annotations

import argparse
import getpass
import sys

from querydeck.app import QueryDeckApp
from querydeck.database import mysql_url


def build_parser() -> argparse.ArgumentParser:
    # -h é o host, como no cliente mysql; a ajuda fica só em --help.
    parser = argparse.ArgumentParser(description="Cliente SQL agradável para o terminal", add_help=False)
    parser.add_argument("--help", action="help", help="mostra esta ajuda")
    parser.add_argument(
        "target",
        nargs="?",
        metavar="banco|url",
        help="nome de um banco MySQL local (ex.: loja) ou URL SQLAlchemy completa",
    )
    parser.add_argument("-u", "--user", help="usuário MySQL (padrão: usuário do sistema)")
    parser.add_argument("-h", "--host", default="localhost", help="servidor MySQL (padrão: localhost via socket)")
    parser.add_argument("-P", "--port", type=int, default=3306, help="porta MySQL (padrão: 3306)")
    parser.add_argument("-S", "--socket", help="caminho do socket MySQL")
    parser.add_argument("--password", help=argparse.SUPPRESS)
    parser.add_argument("--ask-password", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--allow-write", action="store_true", help="permite comandos que alteram o banco")
    parser.add_argument("--limit", type=int, default=None, help="máximo de linhas exibidas (padrão: sem limite)")
    parser.add_argument(
        "--export-dir", metavar="PASTA", help="pasta das exportações (padrão: ~/querydeck-exports)"
    )
    return parser


def _translate_mysql_password_flags(argv: list[str]) -> list[str]:
    """Reproduce mysql's -p semantics: `-p` alone prompts, `-pSECRET` is inline."""
    translated = []
    for arg in argv:
        if arg in {"-p", "--password"}:
            translated.append("--ask-password")
        elif arg.startswith("-p") and not arg.startswith("--"):
            translated.append(f"--password={arg[2:]}")
        else:
            translated.append(arg)
    return translated


def resolve_url(args: argparse.Namespace) -> str | None:
    if not args.target or "://" in args.target:
        return args.target
    password = args.password
    if args.ask_password:
        password = getpass.getpass("Enter password: ")
    return mysql_url(
        args.target,
        user=args.user,
        password=password,
        host=args.host,
        port=args.port,
        socket=args.socket,
    )


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(_translate_mysql_password_flags(sys.argv[1:] if argv is None else argv))
    QueryDeckApp(
        resolve_url(args), allow_write=args.allow_write, row_limit=args.limit, export_dir=args.export_dir
    ).run()


if __name__ == "__main__":
    main()
