import builtins

import pytest
from sqlalchemy.engine import make_url

from querydeck import cli, database
from querydeck.cli import _translate_mysql_password_flags, build_parser, main, resolve_url


def parse(*argv: str):
    return build_parser().parse_args(_translate_mysql_password_flags(list(argv)))


@pytest.fixture(autouse=True)
def no_local_mysql_files(monkeypatch):
    """Tests must not depend on a ~/.my.cnf or a MySQL socket on this machine."""
    monkeypatch.setattr(database, "MY_CNF", database.Path("/nao/existe"))
    monkeypatch.setattr(database, "MYSQL_SOCKETS", ())


class Answers:
    """Stand-in for input(): returns the answers in order and records the questions."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.questions: list[str] = []

    def __call__(self, question: str) -> str:
        self.questions.append(question)
        if not self.answers:
            raise AssertionError(f"pergunta inesperada: {question!r}")
        return self.answers.pop(0)


def test_bare_name_connects_like_mysql_client(monkeypatch, tmp_path) -> None:
    socket = tmp_path / "mysqld.sock"
    socket.touch()
    monkeypatch.setattr(database, "MYSQL_SOCKETS", (str(socket),))
    url = make_url(resolve_url(parse("loja", "-u", "root"), ask=Answers(), ask_secret=Answers()))
    assert url.drivername == "mysql+pymysql"
    assert url.database == "loja"
    assert url.username == "root"
    assert url.query["unix_socket"] == str(socket)


def test_bare_name_never_asks_anything() -> None:
    # `querydeck loja` is `mysql loja`: system user, no password, no questions.
    url = make_url(resolve_url(parse("loja"), ask=Answers(), ask_secret=Answers()))
    assert url.database == "loja"
    assert url.password is None


def test_full_url_is_kept() -> None:
    assert resolve_url(parse("sqlite:///x.db")) == "sqlite:///x.db"


def test_password_flags_follow_mysql() -> None:
    assert parse("-p", "loja").ask_password
    assert parse("-psegredo", "loja").password == "segredo"
    secret = Answers("segredo")
    url = make_url(resolve_url(parse("-u", "root", "-p", "loja"), ask=Answers(), ask_secret=secret))
    assert url.password == "segredo"
    assert secret.questions == ["Senha: "]


def test_dash_h_is_host() -> None:
    assert parse("-h", "10.0.0.5", "loja").host == "10.0.0.5"


def test_without_database_asks_user_database_server_and_password() -> None:
    ask, secret = Answers("root", "loja", ""), Answers("segredo")
    url = make_url(resolve_url(parse(), ask=ask, ask_secret=secret))
    assert ask.questions == ["Usuário: ", "Banco: ", "Servidor [localhost]: "]
    assert secret.questions == ["Senha: "]
    assert (url.username, url.database, url.host, url.password) == ("root", "loja", "localhost", "segredo")


def test_user_and_database_are_required(capsys) -> None:
    ask = Answers("", "root", " ", "loja", "db.exemplo:3307")
    url = make_url(resolve_url(parse(), ask=ask, ask_secret=Answers("")))
    assert ask.questions == ["Usuário: ", "Usuário: ", "Banco: ", "Banco: ", "Servidor [localhost]: "]
    assert "Usuário é obrigatório." in capsys.readouterr().err
    assert (url.host, url.port) == ("db.exemplo", 3307)
    assert url.password is None  # empty password = no password


def test_only_what_is_missing_is_asked() -> None:
    ask = Answers("loja")
    url = make_url(resolve_url(parse("-u", "root", "-h", "srv", "-P", "3310"), ask=ask, ask_secret=Answers("x")))
    assert ask.questions == ["Banco: "]
    assert (url.username, url.host, url.port, url.database) == ("root", "srv", 3310, "loja")


class FakeApp:
    opened: list[str] = []

    def __init__(self, url: str, **options) -> None:
        self.url = url

    def run(self) -> None:
        FakeApp.opened.append(self.url)


def test_main_tests_the_connection_before_opening(monkeypatch, tmp_path, capsys) -> None:
    FakeApp.opened = []
    monkeypatch.setattr(cli, "QueryDeckApp", FakeApp)
    url = f"sqlite:///{tmp_path / 'ok.db'}"
    assert main([url]) == 0
    assert FakeApp.opened == [url]
    assert "Conectando a" in capsys.readouterr().err


def test_main_stops_when_the_connection_fails(monkeypatch, tmp_path, capsys) -> None:
    FakeApp.opened = []
    monkeypatch.setattr(cli, "QueryDeckApp", FakeApp)

    def refuse(self) -> None:
        raise RuntimeError("Access denied for user 'root'")

    monkeypatch.setattr(cli.Database, "test", refuse)
    assert main([f"sqlite:///{tmp_path / 'x.db'}"]) == 1
    assert FakeApp.opened == []
    assert "Não foi possível conectar: Access denied for user 'root'" in capsys.readouterr().err


def test_ctrl_c_while_asking_cancels(monkeypatch, capsys) -> None:
    def interrupt(question: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(builtins, "input", interrupt)
    monkeypatch.setattr(cli, "QueryDeckApp", FakeApp)
    assert main([]) == 130
    assert "Cancelado." in capsys.readouterr().err
