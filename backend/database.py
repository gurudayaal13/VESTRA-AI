"""Small SQLite boundary for the foundation build."""

from contextlib import contextmanager
from pathlib import Path
import sqlite3
import json
from typing import Any


DATABASE_PATH = Path(__file__).resolve().parent / "vestra.db"


def get_connection() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def connection_scope() -> Any:
    connection = get_connection()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    with connection_scope() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS wardrobe_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                color TEXT NOT NULL,
                image_url TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        columns = {row[1] for row in connection.execute("PRAGMA table_info(wardrobe_items)")}
        if "image_url" not in columns:
            connection.execute("ALTER TABLE wardrobe_items ADD COLUMN image_url TEXT")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS favorite_outfits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                occasion TEXT NOT NULL,
                style_preference TEXT NOT NULL,
                colour_preference TEXT NOT NULL,
                title TEXT NOT NULL,
                explanation TEXT NOT NULL,
                item_ids_json TEXT NOT NULL,
                items_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS outfits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS outfit_items (
                outfit_id INTEGER NOT NULL,
                slot TEXT NOT NULL CHECK (slot IN ('top', 'bottom', 'dress', 'outerwear', 'footwear', 'accessory')),
                wardrobe_item_id INTEGER NOT NULL,
                PRIMARY KEY (outfit_id, slot),
                FOREIGN KEY (outfit_id) REFERENCES outfits(id) ON DELETE CASCADE
            )
            """
        )
        outfit_items_schema = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'outfit_items'"
        ).fetchone()
        if outfit_items_schema and "'dress'" not in str(outfit_items_schema["sql"]).lower():
            connection.execute("ALTER TABLE outfit_items RENAME TO outfit_items_legacy")
            connection.execute(
                """
                CREATE TABLE outfit_items (
                    outfit_id INTEGER NOT NULL,
                    slot TEXT NOT NULL CHECK (slot IN ('top', 'bottom', 'dress', 'outerwear', 'footwear', 'accessory')),
                    wardrobe_item_id INTEGER NOT NULL,
                    PRIMARY KEY (outfit_id, slot),
                    FOREIGN KEY (outfit_id) REFERENCES outfits(id) ON DELETE CASCADE
                )
                """
            )
            connection.execute(
                """
                INSERT INTO outfit_items (outfit_id, slot, wardrobe_item_id)
                SELECT outfit_id, slot, wardrobe_item_id FROM outfit_items_legacy
                """
            )
            connection.execute("DROP TABLE outfit_items_legacy")


def list_wardrobe_items(search: str | None = None, category: str | None = None) -> list[dict[str, Any]]:
    conditions: list[str] = []
    parameters: list[str] = []
    if search and search.strip():
        value = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{value}%"
        conditions.append("(name LIKE ? ESCAPE '\\' COLLATE NOCASE OR category LIKE ? ESCAPE '\\' COLLATE NOCASE OR color LIKE ? ESCAPE '\\' COLLATE NOCASE)")
        parameters.extend([pattern, pattern, pattern])
    category_alias = {
        "tops": "top",
        "bottoms": "bottom",
        "dresses": "dress",
        "accessories": "accessory",
        "shoes": "footwear",
    }
    normalized_category = category_alias.get((category or "").strip().lower(), (category or "").strip().lower())
    if normalized_category and normalized_category != "all":
        conditions.append("category = ? COLLATE NOCASE")
        parameters.append(normalized_category)
    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    with connection_scope() as connection:
        rows = connection.execute(
            f"SELECT id, name, category, color, image_url, created_at FROM wardrobe_items{where} ORDER BY id DESC",
            parameters,
        ).fetchall()
    return [dict(row) for row in rows]


def create_wardrobe_item(name: str, category: str, color: str, image_url: str | None = None) -> dict[str, Any]:
    with connection_scope() as connection:
        cursor = connection.execute(
            "INSERT INTO wardrobe_items (name, category, color, image_url) VALUES (?, ?, ?, ?)",
            (name, category, color, image_url),
        )
        row = connection.execute(
            "SELECT id, name, category, color, image_url, created_at FROM wardrobe_items WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return dict(row)


def update_wardrobe_item(item_id: int, name: str, category: str, color: str, image_url: str | None = None) -> dict[str, Any] | None:
    with connection_scope() as connection:
        cursor = connection.execute(
            "UPDATE wardrobe_items SET name = ?, category = ?, color = ?, image_url = ? WHERE id = ?",
            (name, category, color, image_url, item_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT id, name, category, color, image_url, created_at FROM wardrobe_items WHERE id = ?",
            (item_id,),
        ).fetchone()
    return dict(row)


def delete_wardrobe_item(item_id: int) -> bool:
    with connection_scope() as connection:
        cursor = connection.execute("DELETE FROM wardrobe_items WHERE id = ?", (item_id,))
    return cursor.rowcount > 0


OUTFIT_SLOTS = ("top", "bottom", "dress", "outerwear", "footwear", "accessory")


def _outfit_row(row: sqlite3.Row, connection: sqlite3.Connection) -> dict[str, Any]:
    outfit = {"id": row["id"], "name": row["name"], "created_at": row["created_at"], "updated_at": row["updated_at"], "slots": {}}
    slot_rows = connection.execute(
        "SELECT slot, wardrobe_item_id FROM outfit_items WHERE outfit_id = ? ORDER BY rowid",
        (row["id"],),
    ).fetchall()
    item_ids = [int(slot_row["wardrobe_item_id"]) for slot_row in slot_rows]
    items_by_id = {item["id"]: item for item in get_wardrobe_items_by_ids(item_ids)}
    for slot in OUTFIT_SLOTS:
        outfit["slots"][slot] = {"item_id": None, "item": None}
    for slot_row in slot_rows:
        item_id = int(slot_row["wardrobe_item_id"])
        outfit["slots"][slot_row["slot"]] = {"item_id": item_id, "item": items_by_id.get(item_id)}
    return outfit


def _outfit_select(connection: sqlite3.Connection, outfit_id: int) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT id, name, created_at, updated_at FROM outfits WHERE id = ?",
        (outfit_id,),
    ).fetchone()


def create_outfit(name: str, slots: dict[str, int]) -> dict[str, Any]:
    with connection_scope() as connection:
        cursor = connection.execute("INSERT INTO outfits (name) VALUES (?)", (name,))
        outfit_id = int(cursor.lastrowid)
        connection.executemany(
            "INSERT INTO outfit_items (outfit_id, slot, wardrobe_item_id) VALUES (?, ?, ?)",
            [(outfit_id, slot, item_id) for slot, item_id in slots.items() if item_id is not None],
        )
        row = _outfit_select(connection, outfit_id)
        return _outfit_row(row, connection)


def get_outfit(outfit_id: int) -> dict[str, Any] | None:
    with connection_scope() as connection:
        row = _outfit_select(connection, outfit_id)
        return _outfit_row(row, connection) if row else None


def list_outfits() -> list[dict[str, Any]]:
    with connection_scope() as connection:
        rows = connection.execute("SELECT id, name, created_at, updated_at FROM outfits ORDER BY id DESC").fetchall()
        return [_outfit_row(row, connection) for row in rows]


def update_outfit(outfit_id: int, name: str, slots: dict[str, int]) -> dict[str, Any] | None:
    with connection_scope() as connection:
        if _outfit_select(connection, outfit_id) is None:
            return None
        connection.execute(
            "UPDATE outfits SET name = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (name, outfit_id),
        )
        connection.execute("DELETE FROM outfit_items WHERE outfit_id = ?", (outfit_id,))
        connection.executemany(
            "INSERT INTO outfit_items (outfit_id, slot, wardrobe_item_id) VALUES (?, ?, ?)",
            [(outfit_id, slot, item_id) for slot, item_id in slots.items() if item_id is not None],
        )
        row = _outfit_select(connection, outfit_id)
        return _outfit_row(row, connection)


def delete_outfit(outfit_id: int) -> bool:
    with connection_scope() as connection:
        cursor = connection.execute("DELETE FROM outfits WHERE id = ?", (outfit_id,))
    return cursor.rowcount > 0


def get_wardrobe_items_by_ids(item_ids: list[int]) -> list[dict[str, Any]]:
    if not item_ids:
        return []
    placeholders = ", ".join("?" for _ in item_ids)
    with connection_scope() as connection:
        rows = connection.execute(
            f"SELECT id, name, category, color, image_url, created_at FROM wardrobe_items WHERE id IN ({placeholders})",
            item_ids,
        ).fetchall()
    by_id = {int(row["id"]): dict(row) for row in rows}
    return [by_id[item_id] for item_id in item_ids if item_id in by_id]


def create_favorite_outfit(
    occasion: str,
    style_preference: str,
    colour_preference: str,
    title: str,
    explanation: str,
    item_ids: list[int],
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    with connection_scope() as connection:
        cursor = connection.execute(
            """
            INSERT INTO favorite_outfits
                (occasion, style_preference, colour_preference, title, explanation, item_ids_json, items_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (occasion, style_preference, colour_preference, title, explanation, json.dumps(item_ids), json.dumps(items)),
        )
        row = connection.execute(
            "SELECT id, occasion, style_preference, colour_preference, title, explanation, item_ids_json, items_json, created_at FROM favorite_outfits WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
    return _favorite_row(row)


def list_favorite_outfits() -> list[dict[str, Any]]:
    with connection_scope() as connection:
        rows = connection.execute(
            "SELECT id, occasion, style_preference, colour_preference, title, explanation, item_ids_json, items_json, created_at FROM favorite_outfits ORDER BY id DESC"
        ).fetchall()
    return [_favorite_row(row) for row in rows]


def _favorite_row(row: sqlite3.Row) -> dict[str, Any]:
    favorite = dict(row)
    favorite["item_ids"] = json.loads(favorite.pop("item_ids_json"))
    favorite["items"] = json.loads(favorite.pop("items_json"))
    return favorite
