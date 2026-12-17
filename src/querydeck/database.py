from __future__ import annotations

import getpass
import os
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from sqlalchemy import bindparam, create_engine, event, inspect, text
from sqlalchemy.engine import Connection, Engine, URL, make_url
from sqlalchemy.engine.reflection import ObjectKind


MYSQL_SOCKETS = (
    "/var/run/mysqld/mysqld.sock",
    "/run/mysqld/mysqld.sock",
    "/var/lib/mysql/mysql.sock",
    "/tmp/mysql.sock",
)
MY_CNF = Path("~/.my.cnf").expanduser()

SERVER_READ_ONLY = {
    "mysql": "SET SESSION TRANSACTION READ ONLY",
    "mariadb": "SET SESSION TRANSACTION READ ONLY",
    "postgresql": "SET SESSION default_transaction_read_only = on",
    "sqlite": "PRAGMA query_only = ON",
}
"""Per-connection command that makes the server refuse data changes."""


def mysql_url(
    database: str,
    *,
    user: str | None = None,
    password: str | None = None,
    host: str = "localhost",
    port: int = 3306,
    socket: str | None = None,
) -> str:
    """Build a URL that connects the way `mysql <database>` does.

    Like the mysql client, "localhost" means the local Unix socket, which also
    makes socket-authenticated accounts (e.g. root via `sudo`) work.
    """
    query: dict[str, str] = {}
    if host == "localhost":
        socket = socket or next((path for path in MYSQL_SOCKETS if os.path.exists(path)), None)
    if socket:
        query["unix_socket"] = socket
    if MY_CNF.exists():
        query["read_default_file"] = str(MY_CNF)
    url = URL.create(
        "mysql+pymysql",
        username=user or getpass.getuser(),
        password=password,
        host=host,
        port=None if socket else port,
        database=database,
        query=query,
    )
    return url.render_as_string(hide_password=False)


@dataclass(slots=True)
class QueryResult:
    columns: list[str]
    rows: list[tuple[Any, ...]]
    elapsed_ms: float
    truncated: bool = False
    affected: int | None = None
    """Rows changed by a command that returns no result set (UPDATE, DELETE…)."""
    sql: str = ""
    database: str = ""
    """Where it ran, without the password (e.g. root@localhost/loja)."""
    executed_at: datetime | None = None


@dataclass(slots=True)
class ColumnInfo:
    name: str
    type: str
    nullable: bool
    default: str | None = None
    comment: str | None = None
    primary_key: bool = False
    unique: bool = False
    indexed: bool = False
    references: str | None = None

    @property
    def key(self) -> str:
        """Short key marker, in the spirit of MySQL's DESCRIBE."""
        markers = []
        if self.primary_key:
            markers.append("PK")
        if self.references:
            markers.append("FK")
        if self.unique and not self.primary_key:
            markers.append("UNI")
        elif self.indexed and not self.primary_key:
            markers.append("IDX")
        return " ".join(markers)


@dataclass(slots=True)
class ColumnHit:
    """One column of the database, as listed by the column search."""

    schema: str | None
    table: str
    column: str
    type: str
    comment: str | None = None


class Database:
    def __init__(self, connection_url: str, *, row_limit: int | None = None, allow_write: bool = False) -> None:
        self.url = self._normalise_url(connection_url)
        self.row_limit = row_limit or None  # None (or 0) means every row, like the mysql client
        self.allow_write = allow_write
        engine_options: dict[str, Any] = {"pool_pre_ping": True}
        # Textual executes database work on worker threads to keep the UI fluid.
        # SQLite defaults to thread-affine connections, so explicitly permit the
        # pool to hand a connection to those workers.
        if self.url.drivername == "sqlite":
            engine_options["connect_args"] = {"check_same_thread": False}
        self.engine: Engine = create_engine(self.url, **engine_options)
        # True while every connection got the server's read-only mode; False if
        # the server refused it (the filter and the rollback still protect).
        self.server_read_only = False
        if not allow_write:
            self.server_read_only = True
            event.listen(self.engine, "connect", self._make_session_read_only)

    def _make_session_read_only(self, dbapi_connection: Any, _record: Any) -> None:
        """Ask the server itself to refuse changes, on every new connection."""
        statement = SERVER_READ_ONLY.get(self.url.get_backend_name())
        if statement is None:
            self.server_read_only = False
            return
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(statement)
            # Committed so PostgreSQL keeps the setting: a rolled back SET is undone.
            dbapi_connection.commit()
        except Exception:
            dbapi_connection.rollback()
            self.server_read_only = False
        finally:
            cursor.close()

    @staticmethod
    def _normalise_url(connection_url: str) -> URL:
        url = make_url(connection_url)
        if url.drivername == "postgresql":
            url = url.set(drivername="postgresql+psycopg")
        elif url.drivername in {"mysql", "mariadb"}:
            url = url.set(drivername=f"{url.drivername}+pymysql")
        return url

    @property
    def safe_label(self) -> str:
        if self.url.get_backend_name() == "sqlite":
            # render_as_string would show "E:" as "E%3A" in Windows paths.
            return f"sqlite:///{self.url.database}" if self.url.database else "sqlite (memória)"
        return self.url.render_as_string(hide_password=True)

    @property
    def short_label(self) -> str:
        """Compact name for lists, e.g. root@localhost/loja."""
        if self.url.get_backend_name() == "sqlite":
            return self.url.database or ":memory:"
        user = f"{self.url.username}@" if self.url.username else ""
        return f"{user}{self.url.host or 'localhost'}/{self.url.database or ''}"

    def test(self) -> None:
        with self.engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def execute(self, sql: str) -> QueryResult:
        with self.engine.connect() as connection:
            result = self.run(connection, sql)
            self._finish(connection)
        return result

    def run(self, connection: Connection, sql: str, *, limit: int | None = None) -> QueryResult:
        """Run one statement on the given connection, without commit or rollback."""
        limit = limit or self.row_limit
        # Kept with the result for exports and evidence.
        context = {"sql": sql, "database": self.short_label, "executed_at": datetime.now().replace(microsecond=0)}
        started = perf_counter()
        # Send the SQL to the driver exactly as typed. text() would read
        # ":name" as a bind parameter (breaking literals like '{"a":1}'), and
        # no_parameters keeps drivers such as PyMySQL from treating "%" in
        # LIKE '%x%' as a format placeholder.
        cursor = connection.exec_driver_sql(sql, execution_options={"no_parameters": True})
        if not cursor.returns_rows:
            affected = cursor.rowcount if cursor.rowcount >= 0 else None
            return QueryResult([], [], (perf_counter() - started) * 1000, affected=affected, **context)
        columns = list(cursor.keys())
        fetched = cursor.fetchall() if limit is None else cursor.fetchmany(limit + 1)
        rows = [tuple(row) for row in fetched]
        cursor.close()
        truncated = limit is not None and len(rows) > limit
        if truncated:
            rows = rows[:limit]
        return QueryResult(columns, rows, (perf_counter() - started) * 1000, truncated, **context)

    def begin(self) -> Transaction:
        """A connection with an open transaction, for the safer writes (writes.py)."""
        return Transaction(self)

    def _finish(self, connection: Connection) -> None:
        # SQLAlchemy 2 rolls back whatever is not committed when the connection
        # closes. Only commit when writing was explicitly allowed: in read-only
        # mode that rollback is a second barrier behind validate_read_only.
        if self.allow_write:
            connection.commit()

    def catalog(self) -> list[tuple[str, list[tuple[str, str]]]]:
        inspector = inspect(self.engine)
        # In MySQL every database is a schema; when one was chosen, show only it.
        if self.url.get_backend_name() in {"mysql", "mariadb"} and self.url.database:
            schemas = [self.url.database]
        else:
            schemas = inspector.get_schema_names()
        ignored = {"information_schema", "pg_catalog", "pg_toast", "sys", "mysql", "performance_schema"}
        result: list[tuple[str, list[tuple[str, str]]]] = []
        for schema in schemas:
            if schema in ignored:
                continue
            tables: list[tuple[str, str]] = []
            for table_name in inspector.get_table_names(schema=schema):
                tables.append((table_name, "table"))
            for view_name in inspector.get_view_names(schema=schema):
                tables.append((view_name, "view"))
            if tables:
                result.append((schema, sorted(tables)))
        return result

    def describe_table(self, schema: str | None, table: str) -> list[ColumnInfo]:
        inspector = inspect(self.engine)
        primary_keys = set(inspector.get_pk_constraint(table, schema=schema).get("constrained_columns") or [])
        references: dict[str, str] = {}
        for foreign_key in inspector.get_foreign_keys(table, schema=schema):
            target = foreign_key["referred_table"]
            # Dialects may report the table's own schema too; only name it when
            # the reference points to another database/schema.
            referred_schema = foreign_key.get("referred_schema")
            if referred_schema and referred_schema != schema:
                target = f"{referred_schema}.{target}"
            for column, referred in zip(foreign_key["constrained_columns"], foreign_key["referred_columns"]):
                references[column] = f"{target}.{referred}"
        unique: set[str] = set()
        indexed: set[str] = set()
        for index in inspector.get_indexes(table, schema=schema):
            names = [name for name in index["column_names"] if name]
            indexed.update(names)
            if index.get("unique") and len(names) == 1:
                unique.update(names)

        columns = []
        for column in inspector.get_columns(table, schema=schema):
            name = column["name"]
            try:
                type_name = str(column["type"])
            except Exception:
                # Some dialect-specific types cannot be compiled generically.
                type_name = type(column["type"]).__name__
            default = column.get("default")
            columns.append(
                ColumnInfo(
                    name=name,
                    type=type_name,
                    nullable=bool(column.get("nullable", True)),
                    default=None if default is None else str(default),
                    comment=column.get("comment"),
                    primary_key=name in primary_keys,
                    unique=name in unique,
                    indexed=name in indexed,
                    references=references.get(name),
                )
            )
        return columns

    def column_index(self, schemas: list[str]) -> list[ColumnHit]:
        """Every column of the given schemas, read once from the metadata.

        Only the structure is read (names, types, comments), never table data,
        so the cost depends on how many columns exist, not on how many rows.
        """
        if not schemas:
            return []
        if self.url.get_backend_name() in {"mysql", "mariadb"}:
            # One query instead of one SHOW CREATE TABLE per table.
            query = text(
                "SELECT TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, COLUMN_COMMENT"
                " FROM information_schema.COLUMNS WHERE TABLE_SCHEMA IN :schemas"
                " ORDER BY TABLE_SCHEMA, TABLE_NAME, ORDINAL_POSITION"
            ).bindparams(bindparam("schemas", expanding=True))
            with self.engine.connect() as connection:
                rows = connection.execute(query, {"schemas": schemas}).all()
            return [
                ColumnHit(str(schema), str(table), str(column), str(type_name), str(comment) if comment else None)
                for schema, table, column, type_name, comment in rows
            ]

        inspector = inspect(self.engine)
        hits: list[ColumnHit] = []
        for schema in schemas:
            columns_by_table = inspector.get_multi_columns(schema=schema, kind=ObjectKind.ANY)
            for (_, table), columns in sorted(columns_by_table.items(), key=lambda item: item[0][1]):
                for column in columns:
                    try:
                        type_name = str(column["type"])
                    except Exception:
                        type_name = type(column["type"]).__name__
                    hits.append(ColumnHit(schema, table, column["name"], type_name, column.get("comment")))
        return hits

    def dispose(self) -> None:
        self.engine.dispose()


class Transaction:
    """One connection kept open with an uncommitted transaction (one per tab).

    Every statement of the tab runs here until COMMIT or ROLLBACK, so a SELECT
    sees the changes not saved yet. Use it from one thread at a time.
    """

    def __init__(self, database: Database) -> None:
        self.database = database
        self.connection = database.engine.connect()
        try:
            self._outer = self.connection.begin()
        except Exception:
            self.connection.close()
            raise
        self.statements: list[str] = []
        self.affected = 0
        self.closed = False

    def _guard(self) -> Any:
        # In PostgreSQL an error aborts the whole transaction (only ROLLBACK
        # works after it). A savepoint per statement undoes just that statement,
        # as MySQL and SQLite already do on their own.
        if self.database.url.get_backend_name() == "postgresql":
            return self.connection.begin_nested()
        return nullcontext()

    def run(self, sql: str) -> QueryResult:
        with self._guard():
            return self.database.run(self.connection, sql)

    def record(self, result: QueryResult) -> None:
        """Count a writing command as pending in this transaction."""
        self.statements.append(result.sql)
        self.affected += result.affected or 0

    def preview(self, count_sql: str, preview_sql: str, rows: int) -> tuple[int, QueryResult]:
        with self._guard():
            count = self.connection.exec_driver_sql(count_sql, execution_options={"no_parameters": True}).scalar()
            result = self.database.run(self.connection, preview_sql, limit=rows)
        return int(count or 0), result

    def commit(self) -> None:
        try:
            self._outer.commit()
        finally:
            self._close()

    def rollback(self) -> None:
        try:
            if self._outer.is_active:
                self._outer.rollback()
        finally:
            self._close()

    def _close(self) -> None:
        self.closed = True
        self.connection.close()
