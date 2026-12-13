"""데이터베이스 카탈로그 — 테이블·컬럼·인덱스·행 수를 **읽기만** 한다.

파일을 열 때 `mode=ro` 로 열고 `PRAGMA query_only` 를 건다. 이 도구는 인덱스를 만들지
않고, 데이터를 고치지 않는다. 인덱스 효과를 재야 할 때는 **메모리 사본**(backup)에서만
만들어 본다(`advise.py`).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class CatalogError(ValueError):
    pass


@dataclass
class Column:
    name: str
    type: str = ""
    notnull: bool = False
    default: str | None = None
    pk: int = 0
    generated: bool = False       # 생성 컬럼(가상) — 인덱스가 없으면 계산된다
    hidden: bool = False

    @property
    def affinity(self) -> str:
        """SQLite 타입 선호도(type affinity) 규칙."""
        t = (self.type or "").upper()
        if "INT" in t:
            return "INTEGER"
        if any(word in t for word in ("CHAR", "CLOB", "TEXT")):
            return "TEXT"
        if "BLOB" in t or t == "":
            return "BLOB"
        if any(word in t for word in ("REAL", "FLOA", "DOUB")):
            return "REAL"
        return "NUMERIC"


@dataclass
class Index:
    name: str
    table: str
    columns: list[str] = field(default_factory=list)
    collations: list[str] = field(default_factory=list)
    desc: list[bool] = field(default_factory=list)
    unique: bool = False
    partial: bool = False
    origin: str = "c"            # c=CREATE INDEX, u=UNIQUE, pk=PRIMARY KEY
    sql: str = ""
    rowid: bool = False          # INTEGER PRIMARY KEY(rowid 별칭)를 나타내는 가상 인덱스
    seq: int = 0                 # 만들어진 순서(작을수록 먼저) — 동점일 때 SQLite 는 먼저 것을 고른다

    def prefix(self, count: int) -> list[str]:
        return self.columns[:count]


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    indexes: list[Index] = field(default_factory=list)
    rows: int | None = None
    rows_exact: bool = False
    without_rowid: bool = False
    is_view: bool = False
    sql: str = ""

    def column(self, name: str) -> Column | None:
        lowered = name.lower()
        for column in self.columns:
            if column.name.lower() == lowered:
                return column
        return None

    @property
    def rowid_alias(self) -> Column | None:
        """INTEGER PRIMARY KEY 한 칸짜리 = rowid 별칭(별도 인덱스가 없다)."""
        if self.without_rowid:
            return None
        pk = [c for c in self.columns if c.pk]
        if len(pk) == 1 and pk[0].type.strip().upper() == "INTEGER":
            return pk[0]
        return None

    @property
    def has_rowid(self) -> bool:
        return not self.without_rowid


@dataclass
class Catalog:
    tables: dict[str, Table] = field(default_factory=dict)
    views: dict[str, Table] = field(default_factory=dict)
    path: str = ":memory:"
    sqlite_version: str = ""
    has_stats: bool = False
    page_size: int = 4096
    page_count: int = 0
    assume_rows: int | None = None   # 데이터 없는 스키마만 있을 때 규칙이 쓰는 가정

    # -- 조회 ---------------------------------------------------------------
    def table(self, name: str) -> Table | None:
        lowered = name.lower()
        for key, table in self.tables.items():
            if key.lower() == lowered:
                return table
        for key, view in self.views.items():
            if key.lower() == lowered:
                return view
        return None

    def require(self, name: str) -> Table:
        table = self.table(name)
        if table is None:
            raise CatalogError(f"테이블을 찾을 수 없습니다: {name}")
        return table

    def all_tables(self) -> list[Table]:
        return list(self.tables.values())

    @property
    def index_count(self) -> int:
        return sum(len(t.indexes) for t in self.tables.values())

    def size_bytes(self) -> int:
        return self.page_size * self.page_count

    def summary(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "tables": len(self.tables),
            "views": len(self.views),
            "indexes": self.index_count,
            "rows": sum(t.rows or 0 for t in self.tables.values()),
            "bytes": self.size_bytes(),
            "stats": self.has_stats,
            "sqlite": self.sqlite_version,
        }


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def read_catalog(conn: sqlite3.Connection, path: str = ":memory:") -> Catalog:
    catalog = Catalog(path=path, sqlite_version=sqlite3.sqlite_version)
    catalog.page_size = int(conn.execute("PRAGMA page_size").fetchone()[0])
    try:
        catalog.page_count = int(conn.execute("PRAGMA page_count").fetchone()[0])
    except sqlite3.Error:
        catalog.page_count = 0

    rows = conn.execute(
        "SELECT type, name, sql FROM sqlite_master "
        "WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY type DESC, name"
    ).fetchall()
    for kind, name, sql in rows:
        table = Table(name=name, sql=sql or "", is_view=(kind == "view"))
        try:
            info = conn.execute(f"PRAGMA table_xinfo({_quote(name)})").fetchall()
        except sqlite3.Error:
            info = []
        if not info:
            try:
                info = conn.execute(f"PRAGMA table_info({_quote(name)})").fetchall()
            except sqlite3.Error:
                info = []
        for row in info:
            cid, col_name, col_type, notnull, default, pk = row[:6]
            hidden = row[6] if len(row) > 6 else 0
            table.columns.append(Column(name=col_name, type=col_type or "",
                                        notnull=bool(notnull), default=default, pk=pk or 0,
                                        generated=hidden in (2, 3), hidden=hidden == 1))
        table.without_rowid = "WITHOUT ROWID" in (sql or "").upper()

        if not table.is_view:
            for index_name, unique, origin, partial, seq in _index_list(conn, name):
                index = _read_index(conn, table, index_name, bool(unique), origin,
                                    bool(partial), seq)
                if index is not None:
                    table.indexes.append(index)
            table.indexes.sort(key=lambda item: item.seq)
            table.rows, table.rows_exact = _row_count(conn, table)
        if table.is_view:
            catalog.views[name] = table
        else:
            catalog.tables[name] = table

    try:
        catalog.has_stats = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='sqlite_stat1'").fetchone() is not None
    except sqlite3.Error:
        catalog.has_stats = False
    return catalog


def _index_list(conn: sqlite3.Connection, table: str) -> list[tuple[str, int, str, int, int]]:
    try:
        rows = conn.execute(f"PRAGMA index_list({_quote(table)})").fetchall()
    except sqlite3.Error:
        return []
    out = []
    for row in rows:
        # seq, name, unique, origin, partial
        seq = row[0]
        name, unique, origin = row[1], row[2], row[3] if len(row) > 3 else "c"
        partial = row[4] if len(row) > 4 else 0
        out.append((name, unique, origin, partial, seq))
    return out


def _read_index(conn: sqlite3.Connection, table: Table, name: str, unique: bool,
                origin: str, partial: bool, seq: int = 0) -> Index | None:
    try:
        info = conn.execute(f"PRAGMA index_xinfo({_quote(name)})").fetchall()
    except sqlite3.Error:
        return None
    columns, collations, desc = [], [], []
    for row in info:
        # seqno, cid, name, desc, coll, key
        seqno, cid, col_name, is_desc, coll, key = (list(row) + [None] * 6)[:6]
        if key == 0 or col_name is None:
            continue
        columns.append(col_name)
        collations.append((coll or "BINARY").upper())
        desc.append(bool(is_desc))
    if not columns:
        # 표현식 인덱스 — 컬럼 이름이 NULL 로 나온다
        columns = [f"<expr:{name}>"]
        collations = ["BINARY"]
        desc = [False]
    sql_row = conn.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()
    return Index(name=name, table=table.name, columns=columns, collations=collations,
                 desc=desc, unique=unique, partial=partial, origin=origin,
                 sql=(sql_row[0] if sql_row else "") or "", seq=seq)


def _row_count(conn: sqlite3.Connection, table: Table) -> tuple[int | None, bool]:
    """정확한 수를 먼저 시도하되, 큰 테이블은 max(rowid)·통계로 근사한다."""
    try:
        stat = conn.execute(
            "SELECT stat FROM sqlite_stat1 WHERE tbl=? AND idx IS NULL", (table.name,)).fetchone()
        if stat and stat[0]:
            return int(str(stat[0]).split()[0]), False
    except sqlite3.Error:
        pass
    if table.has_rowid:
        try:
            value = conn.execute(f"SELECT max(rowid) FROM {_quote(table.name)}").fetchone()[0]
            if value is None:
                return 0, True
            if value <= 2_000_000:
                exact = conn.execute(f"SELECT COUNT(*) FROM {_quote(table.name)}").fetchone()[0]
                return int(exact), True
            return int(value), False
        except sqlite3.Error:
            return None, False
    try:
        exact = conn.execute(f"SELECT COUNT(*) FROM {_quote(table.name)}").fetchone()[0]
        return int(exact), True
    except sqlite3.Error:
        return None, False


def connect_readonly(path: str | Path) -> sqlite3.Connection:
    target = Path(path).expanduser()
    if not target.exists():
        raise CatalogError(f"데이터베이스 파일이 없습니다: {target}")
    uri = f"file:{target.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.execute("PRAGMA query_only=ON")
    return conn


def load_schema(sql_text: str) -> tuple[sqlite3.Connection, Catalog]:
    """스키마 SQL 만으로 메모리 DB 를 만든다(예제·테스트용, 데이터 없음)."""
    conn = sqlite3.connect(":memory:")
    if sql_text.strip():
        conn.executescript(sql_text)
    catalog = read_catalog(conn, path=":memory:")
    catalog.assume_rows = 10000     # 데이터가 없으니 '큰 테이블'로 가정하고 규칙을 적용한다
    return conn, catalog


def open_database(path: str | Path) -> tuple[sqlite3.Connection, Catalog]:
    conn = connect_readonly(path)
    catalog = read_catalog(conn, path=str(Path(path).expanduser()))
    return conn, catalog


def clone_to_memory(conn: sqlite3.Connection) -> sqlite3.Connection:
    """읽기 전용 원본을 메모리 사본으로 — 인덱스 실험은 여기서만."""
    memory = sqlite3.connect(":memory:")
    try:
        conn.commit()          # 백업은 쓰기 트랜잭션 밖에서만 진행된다
    except sqlite3.Error:
        pass
    conn.backup(memory)
    return memory


def format_rows(value: int | None, exact: bool = True) -> str:
    if value is None:
        return "?"
    text = f"{value:,}"
    return text if exact else f"~{text}"
