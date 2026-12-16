from __future__ import annotations

import argparse
import getpass
import sys
from typing import Callable

from querydeck.app import QueryDeckApp
from querydeck.database import Database, mysql_url

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 3306


def build_parser() -> argparse.ArgumentParser:
    # -h é o host, como no cliente mysql; a ajuda fica só em --help.
    parser = argparse.ArgumentParser(
        description=(
            "Cliente SQL agradável para o terminal. Sem banco, pergunta usuário, banco, "
            "servidor e senha antes de abrir."
        ),
        add_help=False,
    )
    parser.add_argument("--help", action="help", help="mostra esta ajuda")
    parser.add_argument(
        "target",
        nargs="?",
        metavar="banco|url",
        help="nome de um banco MySQL (ex.: loja) ou URL SQLAlchemy completa (ex.: sqlite:///arquivo.db)",
    )
    parser.add_argument("-u", "--user", help="usuário MySQL (com o banco informado, padrão: usuário do sistema)")
    parser.add_argument("-h", "--host", help="servidor MySQL (padrão: localhost via socket)")
    parser.add_argument("-P", "--port", type=int, help="porta MySQL (padrão: 3306)")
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


def _ask_required(label: str, ask: Callable[[str], str]) -> str:
    """Ask until something is typed: user and database are never guessed."""
    while True:
        value = ask(f"{label}: ").strip()
        if value:
            return value
        print(f"{label} é obrigatório.", file=sys.stderr)


def _split_host(value: str) -> tuple[str, int | None]:
    """'servidor:3307' → ('servidor', 3307); 'servidor' → ('servidor', None)."""
    if value.count(":") > 1:
        return value, None  # IPv6 address such as ::1, without a port
    host, separator, port = value.rpartition(":")
    if separator and host and port.isdigit():
        return host, int(port)
    return value, None


def resolve_url(
    args: argparse.Namespace,
    *,
    ask: Callable[[str], str] | None = None,
    ask_secret: Callable[[str], str] | None = None,
) -> str:
    """Turn the arguments into a URL, asking in the terminal for whatever is missing.

    - A full URL (sqlite:///…, postgresql://…) is used as is.
    - With a database name, it behaves like `mysql <banco>`: system user, and a
      password only with -p.
    - Without a database, it asks: user, database, server (Enter = localhost)
      and password (hidden; empty = no password).
    """
    if args.target and "://" in args.target:
        return args.target
    # Looked up at call time (not as defaults) so tests can replace them.
    ask = ask or input
    ask_secret = ask_secret or getpass.getpass

    password = args.password
    host, port = args.host, args.port
    if args.target:
        user, database = args.user, args.target
        if args.ask_password:
            password = ask_secret("Senha: ")
    else:
        user = args.user or _ask_required("Usuário", ask)
        database = _ask_required("Banco", ask)
        if host is None:
            typed = ask(f"Servidor [{DEFAULT_HOST}]: ").strip()
            if typed:
                host, typed_port = _split_host(typed)
                port = port or typed_port
        if password is None:
            password = ask_secret("Senha: ") or None

    return mysql_url(
        database,
        user=user,
        password=password,
        host=host or DEFAULT_HOST,
        port=port or DEFAULT_PORT,
        socket=args.socket,
    )


def _connection_error(error: Exception) -> str:
    # SQLAlchemy wraps the driver's message and adds a long help link; show the driver's.
    original = getattr(error, "orig", None)
    return str(original or error).strip()


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(_translate_mysql_password_flags(sys.argv[1:] if argv is None else argv))
    try:
        url = resolve_url(args)
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado.", file=sys.stderr)
        return 130

    # Test the connection before opening the interface, like the mysql client:
    # a wrong password or an unreachable server is reported right here.
    database = Database(url, allow_write=args.allow_write)
    print(f"Conectando a {database.short_label}…", file=sys.stderr)
    try:
        database.test()
    except Exception as error:
        print(f"Não foi possível conectar: {_connection_error(error)}", file=sys.stderr)
        return 1
    finally:
        database.dispose()

    QueryDeckApp(url, allow_write=args.allow_write, row_limit=args.limit, export_dir=args.export_dir).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
