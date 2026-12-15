from sqlalchemy.engine import make_url

from querydeck import database
from querydeck.cli import _translate_mysql_password_flags, build_parser, resolve_url


def parse(*argv: str):
    return build_parser().parse_args(_translate_mysql_password_flags(list(argv)))


def test_bare_name_connects_like_mysql_client(monkeypatch) -> None:
    monkeypatch.setattr(database, "MY_CNF", database.Path("/nao/existe"))
    monkeypatch.setattr(database.os.path, "exists", lambda path: path == "/run/mysqld/mysqld.sock")
    url = make_url(resolve_url(parse("loja", "-u", "root")))
    assert url.drivername == "mysql+pymysql"
    assert url.database == "loja"
    assert url.username == "root"
    assert url.query["unix_socket"] == "/run/mysqld/mysqld.sock"


def test_full_url_is_kept() -> None:
    assert resolve_url(parse("sqlite:///x.db")) == "sqlite:///x.db"


def test_password_flags_follow_mysql() -> None:
    assert parse("-p", "loja").ask_password
    assert parse("-psegredo", "loja").password == "segredo"


def test_dash_h_is_host() -> None:
    assert parse("-h", "10.0.0.5", "loja").host == "10.0.0.5"
