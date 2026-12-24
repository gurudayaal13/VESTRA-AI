import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend import database


class OutfitDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_path = database.DATABASE_PATH
        database.DATABASE_PATH = Path(self.temp_dir.name) / "outfits.sqlite3"
        database.initialize_database()
        self.top = database.create_wardrobe_item("White Shirt", "Top", "White")
        self.bottom = database.create_wardrobe_item("Black Trousers", "Bottom", "Black")
        self.jacket = database.create_wardrobe_item("Wool Coat", "Outerwear", "Camel")
        self.shoes = database.create_wardrobe_item("Loafers", "Footwear", "Brown")
        self.dress = database.create_wardrobe_item("Evening Dress", "Dress", "Black")

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_path
        self.temp_dir.cleanup()

    def test_select_replace_remove_and_retrieve_outfit(self) -> None:
        outfit = database.create_outfit("Office Edit", {"top": self.top["id"], "bottom": self.bottom["id"], "outerwear": self.jacket["id"]})
        self.assertEqual(outfit["slots"]["top"]["item"]["id"], self.top["id"])
        self.assertEqual(outfit["slots"]["outerwear"]["item"]["name"], "Wool Coat")

        updated = database.update_outfit(outfit["id"], "Travel Edit", {"top": self.top["id"], "bottom": self.bottom["id"], "footwear": self.shoes["id"]})
        self.assertEqual(updated["name"], "Travel Edit")
        self.assertIsNone(updated["slots"]["outerwear"]["item_id"])
        self.assertEqual(updated["slots"]["footwear"]["item"]["id"], self.shoes["id"])

    def test_saved_outfits_persist_and_can_be_deleted(self) -> None:
        outfit = database.create_outfit("Saved Look", {"top": self.top["id"], "bottom": self.bottom["id"]})
        retrieved = database.get_outfit(outfit["id"])
        self.assertEqual(retrieved["name"], "Saved Look")
        self.assertEqual(len(database.list_outfits()), 1)
        self.assertTrue(database.delete_outfit(outfit["id"]))
        self.assertIsNone(database.get_outfit(outfit["id"]))
        self.assertFalse(database.delete_outfit(99999))

    def test_saved_outfits_are_isolated_by_owner(self) -> None:
        alice = database.create_wardrobe_item("Alice Top", "Top", "Blue", owner_id="alice")
        alice_bottom = database.create_wardrobe_item("Alice Bottom", "Bottom", "Black", owner_id="alice")
        bob = database.create_wardrobe_item("Bob Top", "Top", "Green", owner_id="bob")
        bob_bottom = database.create_wardrobe_item("Bob Bottom", "Bottom", "Grey", owner_id="bob")

        alice_outfit = database.create_outfit(
            "Alice Look", {"top": alice["id"], "bottom": alice_bottom["id"]}, owner_id="alice"
        )
        bob_outfit = database.create_outfit(
            "Bob Look", {"top": bob["id"], "bottom": bob_bottom["id"]}, owner_id="bob"
        )

        self.assertEqual([item["id"] for item in database.list_outfits(owner_id="alice")], [alice_outfit["id"]])
        self.assertEqual([item["id"] for item in database.list_outfits(owner_id="bob")], [bob_outfit["id"]])
        self.assertIsNone(database.get_outfit(alice_outfit["id"], owner_id="bob"))
        self.assertIsNone(database.update_outfit(
            alice_outfit["id"], "Changed", {"top": bob["id"], "bottom": bob_bottom["id"]}, owner_id="bob"
        ))
        self.assertFalse(database.delete_outfit(alice_outfit["id"], owner_id="bob"))
        self.assertEqual(database.get_outfit(alice_outfit["id"], owner_id="alice")["name"], "Alice Look")

    def test_deleted_garment_reference_is_explicitly_missing(self) -> None:
        outfit = database.create_outfit("Archive Look", {"top": self.top["id"], "bottom": self.bottom["id"]})
        self.assertTrue(database.delete_wardrobe_item(self.top["id"]))
        retrieved = database.get_outfit(outfit["id"])

        self.assertEqual(retrieved["slots"]["top"]["item_id"], self.top["id"])
        self.assertIsNone(retrieved["slots"]["top"]["item"])
        self.assertEqual(retrieved["slots"]["bottom"]["item"]["id"], self.bottom["id"])

    def test_dress_only_outfit_with_optional_garments_can_be_saved(self) -> None:
        outfit = database.create_outfit(
            "Evening Dress Look",
            {"dress": self.dress["id"], "footwear": self.shoes["id"]},
        )

        retrieved = database.get_outfit(outfit["id"])
        self.assertEqual(retrieved["slots"]["dress"]["item"]["id"], self.dress["id"])
        self.assertEqual(retrieved["slots"]["footwear"]["item"]["id"], self.shoes["id"])
        self.assertIsNone(retrieved["slots"]["top"]["item_id"])
        self.assertIsNone(retrieved["slots"]["bottom"]["item_id"])

    def test_legacy_outfit_schema_migrates_without_losing_saved_items(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        original_path = database.DATABASE_PATH
        legacy_path = Path(temporary.name) / "legacy.sqlite3"
        database.DATABASE_PATH = legacy_path
        try:
            connection = sqlite3.connect(legacy_path)
            connection.executescript(
                """
                CREATE TABLE wardrobe_items (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    color TEXT NOT NULL,
                    image_url TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE outfits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE outfit_items (
                    outfit_id INTEGER NOT NULL,
                    slot TEXT NOT NULL CHECK (slot IN ('top', 'bottom', 'outerwear', 'footwear', 'accessory')),
                    wardrobe_item_id INTEGER NOT NULL,
                    PRIMARY KEY (outfit_id, slot),
                    FOREIGN KEY (outfit_id) REFERENCES outfits(id) ON DELETE CASCADE
                );
                INSERT INTO wardrobe_items (id, name, category, color) VALUES (10, 'Legacy Shirt', 'Top', 'White');
                INSERT INTO wardrobe_items (id, name, category, color) VALUES (11, 'Legacy Trousers', 'Bottom', 'Black');
                INSERT INTO outfits (id, name) VALUES (1, 'Legacy Look');
                INSERT INTO outfit_items (outfit_id, slot, wardrobe_item_id) VALUES (1, 'top', 10);
                INSERT INTO outfit_items (outfit_id, slot, wardrobe_item_id) VALUES (1, 'bottom', 11);
                """
            )
            connection.commit()
            connection.close()

            database.initialize_database()
            legacy = database.get_outfit(1)
            self.assertEqual(legacy["slots"]["top"]["item"]["name"], "Legacy Shirt")
            self.assertEqual(legacy["slots"]["bottom"]["item"]["name"], "Legacy Trousers")

            dress = database.create_wardrobe_item("Migrated Dress", "Dress", "Blue")
            saved = database.create_outfit("New Dress Look", {"dress": dress["id"]})
            self.assertEqual(database.get_outfit(saved["id"])["slots"]["dress"]["item"]["name"], "Migrated Dress")
        finally:
            database.DATABASE_PATH = original_path
            temporary.cleanup()


if __name__ == "__main__":
    unittest.main()
