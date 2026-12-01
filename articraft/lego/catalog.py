from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from .errors import LegoError

CATALOG_FILES = (
    "parts",
    "part_categories",
    "colors",
    "inventory_parts",
    "elements",
    "part_mappings",
    "color_mappings",
)
SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE metadata (signature TEXT NOT NULL);
CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE parts (
    part TEXT PRIMARY KEY COLLATE NOCASE, name TEXT NOT NULL,
    category_id INTEGER NOT NULL, material TEXT
);
CREATE TABLE colors (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, rgb TEXT NOT NULL,
    transparent INTEGER NOT NULL
);
CREATE TABLE part_colors (
    part TEXT COLLATE NOCASE, color INTEGER, image_url TEXT,
    PRIMARY KEY (part, color)
) WITHOUT ROWID;
CREATE TABLE part_mappings (
    part TEXT COLLATE NOCASE, system TEXT, external_id TEXT, export_id INTEGER
);
CREATE TABLE color_mappings (
    color INTEGER, system TEXT, external_id TEXT, export_id INTEGER
);
CREATE INDEX part_mapping_lookup ON part_mappings (part, system);
CREATE INDEX color_mapping_lookup ON color_mappings (color, system);
"""


def catalog_signature(directory: Path) -> str:
    files = {}
    for name in CATALOG_FILES:
        try:
            stat = (directory / f"{name}.csv").stat()
        except FileNotFoundError:
            raise LegoError(
                f"Rebrickable export is missing {directory / (name + '.csv')}"
            ) from None
        files[name] = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    return json.dumps([SCHEMA_VERSION, files], sort_keys=True)


def csv_rows(directory: Path, name: str, *fields: str):
    with (directory / f"{name}.csv").open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if not set(fields).issubset(reader.fieldnames or ()):
            raise LegoError(f"Unexpected columns in the Rebrickable {name}.csv export")
        for row in reader:
            yield tuple(row[field] for field in fields)


def index_catalog(directory: Path, database: Path, signature: str) -> None:
    database.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=database.parent, suffix=".sqlite3", delete=False
    ) as temporary:
        staging = Path(temporary.name)
    try:
        with closing(sqlite3.connect(staging)) as connection, connection:
            connection.executescript(SCHEMA)
            connection.executemany(
                "INSERT INTO categories VALUES (?, ?)",
                csv_rows(directory, "part_categories", "id", "name"),
            )
            connection.executemany(
                "INSERT INTO parts VALUES (?, ?, ?, ?)",
                csv_rows(
                    directory,
                    "parts",
                    "part_num",
                    "name",
                    "part_cat_id",
                    "part_material",
                ),
            )
            connection.executemany(
                "INSERT INTO colors VALUES (?, ?, ?, ?)",
                (
                    (color, name, rgb, transparent.casefold() in {"t", "true", "1"})
                    for color, name, rgb, transparent in csv_rows(
                        directory, "colors", "id", "name", "rgb", "is_trans"
                    )
                ),
            )
            connection.executemany(
                """
                INSERT INTO part_colors VALUES (?, ?, ?)
                ON CONFLICT (part, color) DO UPDATE SET image_url = excluded.image_url
                WHERE part_colors.image_url IS NULL AND excluded.image_url IS NOT NULL
                """,
                (
                    (part, color, url or None)
                    for part, color, url in csv_rows(
                        directory, "inventory_parts", "part_num", "color_id", "img_url"
                    )
                ),
            )
            connection.executemany(
                "INSERT OR IGNORE INTO part_colors VALUES (?, ?, NULL)",
                csv_rows(directory, "elements", "part_num", "color_id"),
            )
            for table, field in (
                ("part_mappings", "part_num"),
                ("color_mappings", "id"),
            ):
                connection.executemany(
                    f"INSERT INTO {table} VALUES (?, ?, ?, ?)",
                    (
                        (key, system, value, export.lower() == "true")
                        for key, system, value, export in csv_rows(
                            directory,
                            table,
                            field,
                            "ext_system",
                            "ext_id",
                            "is_export_id",
                        )
                        if value
                    ),
                )
            connection.execute("INSERT INTO metadata VALUES (?)", (signature,))
        if catalog_signature(directory) != signature:
            raise LegoError("The Rebrickable export changed while indexing. Run the command again.")
        staging.replace(database)
    finally:
        staging.unlink(missing_ok=True)


def index_is_current(database: Path, signature: str) -> bool:
    if not database.is_file():
        return False
    try:
        with closing(sqlite3.connect(database)) as connection:
            return connection.execute("SELECT signature FROM metadata").fetchone() == (signature,)
    except sqlite3.DatabaseError:
        return False


@dataclass(frozen=True)
class PartColor:
    id: int
    name: str
    rgb: str
    transparent: bool
    image_url: str | None


def substring(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class Catalog:
    def __init__(self, connection: sqlite3.Connection, cache: Path):
        self.connection = connection
        self.cache = cache

    def search(self, query: str, category: str | None, limit: int) -> list[dict]:
        query = re.sub(r"(?<=\d)\s*[x×]\s*(?=\d)", " x ", query.strip(), flags=re.IGNORECASE)
        tokens = re.findall(r"\d+(?:\s+x\s+\d+)+|\S+", query)
        clauses = [
            "(p.part LIKE ? ESCAPE '\\' OR p.name LIKE ? ESCAPE '\\' OR c.name LIKE ? ESCAPE '\\')"
            for _ in tokens
        ]
        parameters = [substring(token) for token in tokens for _ in range(3)]
        if category:
            clauses.append("(CAST(c.id AS TEXT) = ? OR c.name LIKE ? ESCAPE '\\')")
            parameters.extend([category, substring(category)])
        if not clauses:
            raise LegoError("Enter a search term or a category")
        sql = f"""
            SELECT p.part, p.name, c.name AS category FROM parts p
            JOIN categories c ON c.id = p.category_id
            WHERE {" AND ".join(clauses)}
            ORDER BY p.part = ? DESC, p.name = ? COLLATE NOCASE DESC, length(p.name), p.part
            LIMIT ?
        """
        return [
            dict(row) for row in self.connection.execute(sql, (*parameters, query, query, limit))
        ]

    def part(self, number: str) -> dict:
        row = self.connection.execute(
            """
            SELECT p.part, p.name, p.material, c.name AS category FROM parts p
            JOIN categories c ON c.id = p.category_id WHERE p.part = ?
            """,
            (number,),
        ).fetchone()
        if row is None:
            raise LegoError(f"Unknown Rebrickable part {number!r}")
        return dict(row)

    def colors(self, number: str) -> list[PartColor]:
        rows = self.connection.execute(
            """
            SELECT c.id, c.name, c.rgb, c.transparent, pc.image_url FROM part_colors pc
            JOIN colors c ON c.id = pc.color WHERE pc.part = ? ORDER BY c.name, c.id
            """,
            (number,),
        )
        return [PartColor(row[0], row[1], row[2], bool(row[3]), row[4]) for row in rows]

    def color(self, number: str, color: str | int) -> PartColor:
        query = str(color).strip().casefold()
        matches = [
            entry
            for entry in self.colors(number)
            if query in (str(entry.id), entry.name.casefold())
        ]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise LegoError(
                f"Multiple colors match {color!r} for {number}. Use the numeric color ID."
            )
        raise LegoError(f"Color {color!r} is absent from the local catalog for part {number}")

    def part_mappings(self, number: str) -> list[dict]:
        rows = self.connection.execute(
            "SELECT DISTINCT system, external_id, export_id FROM part_mappings WHERE part = ? ORDER BY 1, 2, 3 DESC",
            (number,),
        )
        return [dict(row) for row in rows]

    def part_id(self, number: str, system: str) -> str:
        rows = [row for row in self.part_mappings(number) if row["system"] == system]
        return mapping_id(rows, f"{system} part mapping for {number}")

    def color_id(self, color: int, system: str) -> str:
        rows = self.connection.execute(
            "SELECT external_id, export_id FROM color_mappings WHERE color = ? AND system = ?",
            (color, system),
        )
        return mapping_id(rows, f"{system} color mapping for {color}")


def mapping_id(rows, description: str) -> str:
    rows = list(rows)
    if not rows:
        raise LegoError(f"Missing {description}")
    candidates = {row["external_id"] for row in rows if row["export_id"]}
    if not candidates:
        candidates = {row["external_id"] for row in rows}
    if len(candidates) != 1:
        raise LegoError(f"Ambiguous {description}: {', '.join(sorted(candidates))}")
    return candidates.pop()


@contextmanager
def open_catalog(directory: Path, cache: Path):
    directory = directory.resolve()
    catalog_id = hashlib.sha256(str(directory).encode()).hexdigest()[:12]
    database = cache / f"catalog-{catalog_id}.sqlite3"
    signature = catalog_signature(directory)
    if not index_is_current(database, signature):
        index_catalog(directory, database, signature)
    with closing(sqlite3.connect(database)) as connection:
        connection.row_factory = sqlite3.Row
        yield Catalog(connection, cache)
