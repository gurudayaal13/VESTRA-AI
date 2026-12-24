"""Database boundary supporting SQLite locally and Neon PostgreSQL in production."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

import psycopg
from psycopg.rows import dict_row


DATABASE_PATH = Path(__file__).resolve().parent / "vestra.db"

OUTFIT_SLOTS = (
    "top",
    "bottom",
    "dress",
    "outerwear",
    "footwear",
    "accessory",
)


STARTER_KIT_VERSION = 1

STARTER_WARDROBE_ITEMS = (
    ("oxford-shirt", "Oxford Shirt", "Top", "Ivory", "/starter-wardrobe/oxford-shirt.svg"),
    ("navy-polo", "Navy Knit Polo", "Top", "Navy", "/starter-wardrobe/navy-polo.svg"),
    ("charcoal-crewneck", "Charcoal Crewneck", "Top", "Charcoal", "/starter-wardrobe/charcoal-crewneck.svg"),
    ("dark-denim", "Dark Denim", "Bottom", "Indigo", "/starter-wardrobe/dark-denim.svg"),
    ("sand-chinos", "Sand Chinos", "Bottom", "Sand", "/starter-wardrobe/sand-chinos.svg"),
    ("black-trousers", "Black Tailored Trousers", "Bottom", "Black", "/starter-wardrobe/black-trousers.svg"),
    ("stone-overshirt", "Stone Overshirt", "Outerwear", "Stone", "/starter-wardrobe/stone-overshirt.svg"),
    ("black-dress", "Black Minimal Dress", "Dress", "Black", "/starter-wardrobe/black-dress.svg"),
    ("white-sneakers", "White Sneakers", "Footwear", "White", "/starter-wardrobe/white-sneakers.svg"),
    ("brown-loafers", "Brown Loafers", "Footwear", "Brown", "/starter-wardrobe/brown-loafers.svg"),
    ("canvas-tote", "Canvas Tote", "Accessory", "Natural", "/starter-wardrobe/canvas-tote.svg"),
    ("minimal-watch", "Minimal Watch", "Accessory", "Silver", "/starter-wardrobe/minimal-watch.svg"),
)

STARTER_OUTFITS = (
    ("Everyday Minimal", {"top": "oxford-shirt", "bottom": "dark-denim", "footwear": "white-sneakers"}),
    ("Smart Casual", {"top": "navy-polo", "bottom": "sand-chinos", "footwear": "brown-loafers", "accessory": "minimal-watch"}),
    ("Weekend Layers", {"top": "charcoal-crewneck", "bottom": "dark-denim", "outerwear": "stone-overshirt", "footwear": "white-sneakers", "accessory": "canvas-tote"}),
    ("Quiet Evening", {"dress": "black-dress", "footwear": "brown-loafers", "accessory": "minimal-watch"}),
)

def _owner_where(owner_id: str | None) -> tuple[str, list[str]]:
    """Return a parameterized owner predicate; None is reserved for legacy/test rows."""
    if owner_id is None:
        return "owner_id IS NULL", []
    return "owner_id = ?", [owner_id]


def _database_url() -> str | None:
    """Return the configured PostgreSQL connection URL, if available."""
    url = os.getenv("DATABASE_URL", "").strip()

    if not url:
        return None

    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]

    return url


def _is_postgres() -> bool:
    return _database_url() is not None


def get_connection() -> Any:
    """Connect to PostgreSQL when configured; otherwise use SQLite."""
    url = _database_url()

    if url:
        return psycopg.connect(url, row_factory=dict_row)

    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _execute(
    connection: Any,
    query: str,
    parameters: tuple | list = (),
) -> Any:
    """Execute SQL using the placeholder syntax required by each database."""
    if _is_postgres():
        query = query.replace("?", "%s")

    return connection.execute(query, parameters)


def _executemany(
    connection: Any,
    query: str,
    parameters: list[tuple],
) -> Any:
    if _is_postgres():
        query = query.replace("?", "%s")
        with connection.cursor() as cursor:
            return cursor.executemany(query, parameters)

    return connection.executemany(query, parameters)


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
    """Create/migrate tables and optionally assign legacy records to one configured account."""

    if _is_postgres():
        _initialize_postgres()
    else:
        _initialize_sqlite()

    # Existing rows have owner_id=NULL and remain hidden until the owner explicitly
    # configures this account ID after creating their first Neon Auth account.
    legacy_owner_id = os.getenv("VESTRA_LEGACY_OWNER_ID", "").strip()
    if legacy_owner_id:
        with connection_scope() as connection:
            for table in ("wardrobe_items", "outfits", "favorite_outfits"):
                _execute(
                    connection,
                    f"UPDATE {table} SET owner_id = ? WHERE owner_id IS NULL",
                    (legacy_owner_id,),
                )
def _initialize_postgres() -> None:
    with connection_scope() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS wardrobe_items (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                color TEXT NOT NULL,
                image_url TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        connection.execute(
            """
            ALTER TABLE wardrobe_items
            ADD COLUMN IF NOT EXISTS image_url TEXT
            """
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS favorite_outfits (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                occasion TEXT NOT NULL,
                style_preference TEXT NOT NULL,
                colour_preference TEXT NOT NULL,
                title TEXT NOT NULL,
                explanation TEXT NOT NULL,
                item_ids_json TEXT NOT NULL,
                items_json TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS outfits (
                id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
                name TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS outfit_items (
                outfit_id BIGINT NOT NULL,
                slot TEXT NOT NULL CHECK (
                    slot IN (
                        'top', 'bottom', 'dress',
                        'outerwear', 'footwear', 'accessory'
                    )
                ),
                wardrobe_item_id BIGINT NOT NULL,
                PRIMARY KEY (outfit_id, slot),
                FOREIGN KEY (outfit_id)
                    REFERENCES outfits(id)
                    ON DELETE CASCADE
            )
            """
        )

        # Nullable during migration so existing shared records remain preserved
        # but are not exposed to any authenticated account by default.
        connection.execute("ALTER TABLE wardrobe_items ADD COLUMN IF NOT EXISTS owner_id TEXT")
        connection.execute("ALTER TABLE outfits ADD COLUMN IF NOT EXISTS owner_id TEXT")
        connection.execute("ALTER TABLE favorite_outfits ADD COLUMN IF NOT EXISTS owner_id TEXT")
        connection.execute("CREATE INDEX IF NOT EXISTS wardrobe_items_owner_idx ON wardrobe_items(owner_id)")
        connection.execute("CREATE INDEX IF NOT EXISTS outfits_owner_idx ON outfits(owner_id)")
        connection.execute("CREATE INDEX IF NOT EXISTS favorite_outfits_owner_idx ON favorite_outfits(owner_id)")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS user_starter_kits (
                owner_id TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def _initialize_sqlite() -> None:
    """Create and migrate the local SQLite database."""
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

        columns = {
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(wardrobe_items)"
            )
        }

        if "image_url" not in columns:
            connection.execute(
                "ALTER TABLE wardrobe_items ADD COLUMN image_url TEXT"
            )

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
                slot TEXT NOT NULL CHECK (
                    slot IN (
                        'top', 'bottom', 'dress',
                        'outerwear', 'footwear', 'accessory'
                    )
                ),
                wardrobe_item_id INTEGER NOT NULL,
                PRIMARY KEY (outfit_id, slot),
                FOREIGN KEY (outfit_id)
                    REFERENCES outfits(id)
                    ON DELETE CASCADE
            )
            """
        )

        outfit_items_schema = connection.execute(
            """
            SELECT sql
            FROM sqlite_master
            WHERE type = 'table' AND name = 'outfit_items'
            """
        ).fetchone()

        if (
            outfit_items_schema
            and "'dress'" not in str(outfit_items_schema["sql"]).lower()
        ):
            connection.execute(
                "ALTER TABLE outfit_items RENAME TO outfit_items_legacy"
            )

            connection.execute(
                """
                CREATE TABLE outfit_items (
                    outfit_id INTEGER NOT NULL,
                    slot TEXT NOT NULL CHECK (
                        slot IN (
                            'top', 'bottom', 'dress',
                            'outerwear', 'footwear', 'accessory'
                        )
                    ),
                    wardrobe_item_id INTEGER NOT NULL,
                    PRIMARY KEY (outfit_id, slot),
                    FOREIGN KEY (outfit_id)
                        REFERENCES outfits(id)
                        ON DELETE CASCADE
                )
                """
            )

            connection.execute(
                """
                INSERT INTO outfit_items (
                    outfit_id, slot, wardrobe_item_id
                )
                SELECT outfit_id, slot, wardrobe_item_id
                FROM outfit_items_legacy
                """
            )

            connection.execute("DROP TABLE outfit_items_legacy")

        for table in ("wardrobe_items", "outfits", "favorite_outfits"):
            columns = {
                row[1]
                for row in connection.execute(f"PRAGMA table_info({table})")
            }
            if "owner_id" not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN owner_id TEXT")
            connection.execute(
                f"CREATE INDEX IF NOT EXISTS {table}_owner_idx ON {table}(owner_id)"
            )


        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS user_starter_kits (
                owner_id TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def ensure_starter_kit(owner_id: str) -> dict[str, Any]:
    """Provision one private, editable demo closet and its saved looks per account.

    The marker makes this idempotent even after a user edits or deletes starter
    rows. Existing personal data is never mixed with the sample collection.
    """
    if not owner_id or not owner_id.strip():
        raise ValueError("A valid account owner is required.")

    with connection_scope() as connection:
        marker = _execute(
            connection,
            """
            INSERT INTO user_starter_kits (owner_id, version)
            VALUES (?, ?)
            ON CONFLICT (owner_id) DO NOTHING
            RETURNING owner_id
            """,
            (owner_id, STARTER_KIT_VERSION),
        ).fetchone()

        if marker is None:
            return {
                "created": False,
                "version": STARTER_KIT_VERSION,
                "item_count": 0,
                "outfit_count": 0,
            }

        existing = _execute(
            connection,
            """
            SELECT
                (SELECT COUNT(*) FROM wardrobe_items WHERE owner_id = ?) AS items,
                (SELECT COUNT(*) FROM outfits WHERE owner_id = ?) AS outfits,
                (SELECT COUNT(*) FROM favorite_outfits WHERE owner_id = ?) AS favorites
            """,
            (owner_id, owner_id, owner_id),
        ).fetchone()

        if any(int(existing[key]) > 0 for key in ("items", "outfits", "favorites")):
            return {
                "created": False,
                "version": STARTER_KIT_VERSION,
                "item_count": 0,
                "outfit_count": 0,
            }

        item_ids: dict[str, int] = {}
        for key, name, category, color, image_url in STARTER_WARDROBE_ITEMS:
            row = _execute(
                connection,
                """
                INSERT INTO wardrobe_items (name, category, color, image_url, owner_id)
                VALUES (?, ?, ?, ?, ?)
                RETURNING id
                """,
                (name, category, color, image_url, owner_id),
            ).fetchone()
            item_ids[key] = int(row["id"])

        for name, slots in STARTER_OUTFITS:
            row = _execute(
                connection,
                "INSERT INTO outfits (name, owner_id) VALUES (?, ?) RETURNING id",
                (name, owner_id),
            ).fetchone()
            outfit_id = int(row["id"])
            _executemany(
                connection,
                """
                INSERT INTO outfit_items (outfit_id, slot, wardrobe_item_id)
                VALUES (?, ?, ?)
                """,
                [
                    (outfit_id, slot, item_ids[item_key])
                    for slot, item_key in slots.items()
                ],
            )

        return {
            "created": True,
            "version": STARTER_KIT_VERSION,
            "item_count": len(STARTER_WARDROBE_ITEMS),
            "outfit_count": len(STARTER_OUTFITS),
        }


def list_wardrobe_items(
    search: str | None = None,
    category: str | None = None,
    owner_id: str | None = None,
) -> list[dict[str, Any]]:
    owner_sql, owner_parameters = _owner_where(owner_id)
    conditions: list[str] = [owner_sql]
    parameters: list[str] = list(owner_parameters)

    if search and search.strip():
        value = (
            search.strip()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{value}%"
        conditions.append(
            """
            (
                LOWER(name) LIKE LOWER(?) ESCAPE '\\'
                OR LOWER(category) LIKE LOWER(?) ESCAPE '\\'
                OR LOWER(color) LIKE LOWER(?) ESCAPE '\\'
            )
            """
        )
        parameters.extend([pattern, pattern, pattern])

    category_alias = {
        "tops": "top",
        "bottoms": "bottom",
        "dresses": "dress",
        "accessories": "accessory",
        "shoes": "footwear",
    }
    normalized_category = category_alias.get(
        (category or "").strip().lower(),
        (category or "").strip().lower(),
    )
    if normalized_category and normalized_category != "all":
        conditions.append("LOWER(category) = LOWER(?)")
        parameters.append(normalized_category)

    where = f" WHERE {' AND '.join(conditions)}"
    with connection_scope() as connection:
        rows = _execute(
            connection,
            f"""
            SELECT id, name, category, color, image_url, created_at
            FROM wardrobe_items
            {where}
            ORDER BY id DESC
            """,
            parameters,
        ).fetchall()
    return [dict(row) for row in rows]
def create_wardrobe_item(
    name: str,
    category: str,
    color: str,
    image_url: str | None = None,
    owner_id: str | None = None,
) -> dict[str, Any]:
    with connection_scope() as connection:
        row = _execute(
            connection,
            """
            INSERT INTO wardrobe_items (name, category, color, image_url, owner_id)
            VALUES (?, ?, ?, ?, ?)
            RETURNING id, name, category, color, image_url, created_at
            """,
            (name, category, color, image_url, owner_id),
        ).fetchone()
    return dict(row)
def update_wardrobe_item(
    item_id: int,
    name: str,
    category: str,
    color: str,
    image_url: str | None = None,
    owner_id: str | None = None,
) -> dict[str, Any] | None:
    owner_sql, owner_parameters = _owner_where(owner_id)
    with connection_scope() as connection:
        cursor = _execute(
            connection,
            f"""
            UPDATE wardrobe_items
            SET name = ?, category = ?, color = ?, image_url = ?
            WHERE id = ? AND {owner_sql}
            """,
            (name, category, color, image_url, item_id, *owner_parameters),
        )
        if cursor.rowcount == 0:
            return None
        row = _execute(
            connection,
            f"""
            SELECT id, name, category, color, image_url, created_at
            FROM wardrobe_items
            WHERE id = ? AND {owner_sql}
            """,
            (item_id, *owner_parameters),
        ).fetchone()
    return dict(row) if row else None
def delete_wardrobe_item(
    item_id: int,
    owner_id: str | None = None,
) -> bool:
    owner_sql, owner_parameters = _owner_where(owner_id)
    with connection_scope() as connection:
        cursor = _execute(
            connection,
            f"DELETE FROM wardrobe_items WHERE id = ? AND {owner_sql}",
            (item_id, *owner_parameters),
        )
    return cursor.rowcount > 0
def _outfit_row(
    row: Any,
    connection: Any,
    owner_id: str | None = None,
) -> dict[str, Any]:
    outfit = {
        "id": row["id"],
        "name": row["name"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "slots": {},
    }
    slot_rows = _execute(
        connection,
        """
        SELECT slot, wardrobe_item_id
        FROM outfit_items
        WHERE outfit_id = ?
        ORDER BY slot
        """,
        (row["id"],),
    ).fetchall()
    item_ids = [int(slot_row["wardrobe_item_id"]) for slot_row in slot_rows]
    items_by_id = {
        item["id"]: item
        for item in get_wardrobe_items_by_ids(item_ids, owner_id=owner_id)
    }
    for slot in OUTFIT_SLOTS:
        outfit["slots"][slot] = {"item_id": None, "item": None}
    for slot_row in slot_rows:
        item_id = int(slot_row["wardrobe_item_id"])
        outfit["slots"][slot_row["slot"]] = {
            "item_id": item_id,
            "item": items_by_id.get(item_id),
        }
    return outfit
def _outfit_select(
    connection: Any,
    outfit_id: int,
    owner_id: str | None = None,
) -> Any:
    owner_sql, owner_parameters = _owner_where(owner_id)
    return _execute(
        connection,
        f"""
        SELECT id, name, created_at, updated_at
        FROM outfits
        WHERE id = ? AND {owner_sql}
        """,
        (outfit_id, *owner_parameters),
    ).fetchone()
def create_outfit(
    name: str,
    slots: dict[str, int],
    owner_id: str | None = None,
) -> dict[str, Any]:
    with connection_scope() as connection:
        row = _execute(
            connection,
            """
            INSERT INTO outfits (name, owner_id)
            VALUES (?, ?)
            RETURNING id
            """,
            (name, owner_id),
        ).fetchone()
        outfit_id = int(row["id"])
        _executemany(
            connection,
            """
            INSERT INTO outfit_items (outfit_id, slot, wardrobe_item_id)
            VALUES (?, ?, ?)
            """,
            [(outfit_id, slot, item_id) for slot, item_id in slots.items() if item_id is not None],
        )
        outfit = _outfit_select(connection, outfit_id, owner_id)
        return _outfit_row(outfit, connection, owner_id)
def get_outfit(
    outfit_id: int,
    owner_id: str | None = None,
) -> dict[str, Any] | None:
    with connection_scope() as connection:
        row = _outfit_select(connection, outfit_id, owner_id)
        return _outfit_row(row, connection, owner_id) if row else None
def list_outfits(owner_id: str | None = None) -> list[dict[str, Any]]:
    owner_sql, owner_parameters = _owner_where(owner_id)
    with connection_scope() as connection:
        rows = _execute(
            connection,
            f"""
            SELECT id, name, created_at, updated_at
            FROM outfits
            WHERE {owner_sql}
            ORDER BY id DESC
            """,
            owner_parameters,
        ).fetchall()
        return [_outfit_row(row, connection, owner_id) for row in rows]
def update_outfit(
    outfit_id: int,
    name: str,
    slots: dict[str, int],
    owner_id: str | None = None,
) -> dict[str, Any] | None:
    owner_sql, owner_parameters = _owner_where(owner_id)
    with connection_scope() as connection:
        if _outfit_select(connection, outfit_id, owner_id) is None:
            return None
        _execute(
            connection,
            f"""
            UPDATE outfits
            SET name = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND {owner_sql}
            """,
            (name, outfit_id, *owner_parameters),
        )
        _execute(connection, "DELETE FROM outfit_items WHERE outfit_id = ?", (outfit_id,))
        _executemany(
            connection,
            """
            INSERT INTO outfit_items (outfit_id, slot, wardrobe_item_id)
            VALUES (?, ?, ?)
            """,
            [(outfit_id, slot, item_id) for slot, item_id in slots.items() if item_id is not None],
        )
        row = _outfit_select(connection, outfit_id, owner_id)
        return _outfit_row(row, connection, owner_id) if row else None
def delete_outfit(
    outfit_id: int,
    owner_id: str | None = None,
) -> bool:
    owner_sql, owner_parameters = _owner_where(owner_id)
    with connection_scope() as connection:
        cursor = _execute(
            connection,
            f"DELETE FROM outfits WHERE id = ? AND {owner_sql}",
            (outfit_id, *owner_parameters),
        )
    return cursor.rowcount > 0
def get_wardrobe_items_by_ids(
    item_ids: list[int],
    owner_id: str | None = None,
) -> list[dict[str, Any]]:
    if not item_ids:
        return []
    placeholders = ", ".join("?" for _ in item_ids)
    owner_sql, owner_parameters = _owner_where(owner_id)
    with connection_scope() as connection:
        rows = _execute(
            connection,
            f"""
            SELECT id, name, category, color, image_url, created_at
            FROM wardrobe_items
            WHERE id IN ({placeholders}) AND {owner_sql}
            """,
            [*item_ids, *owner_parameters],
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
    owner_id: str | None = None,
) -> dict[str, Any]:
    with connection_scope() as connection:
        row = _execute(
            connection,
            """
            INSERT INTO favorite_outfits (
                occasion, style_preference, colour_preference,
                title, explanation, item_ids_json, items_json, owner_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id, occasion, style_preference, colour_preference,
                      title, explanation, item_ids_json, items_json, created_at
            """,
            (
                occasion,
                style_preference,
                colour_preference,
                title,
                explanation,
                json.dumps(item_ids),
                json.dumps(items),
                owner_id,
            ),
        ).fetchone()
    return _favorite_row(row)
def list_favorite_outfits(owner_id: str | None = None) -> list[dict[str, Any]]:
    owner_sql, owner_parameters = _owner_where(owner_id)
    with connection_scope() as connection:
        rows = _execute(
            connection,
            f"""
            SELECT id, occasion, style_preference, colour_preference,
                   title, explanation, item_ids_json, items_json, created_at
            FROM favorite_outfits
            WHERE {owner_sql}
            ORDER BY id DESC
            """,
            owner_parameters,
        ).fetchall()
    return [_favorite_row(row) for row in rows]
def _favorite_row(row: Any) -> dict[str, Any]:
    favorite = dict(row)

    favorite["item_ids"] = json.loads(
        favorite.pop("item_ids_json")
    )

    favorite["items"] = json.loads(
        favorite.pop("items_json")
    )

    return favorite