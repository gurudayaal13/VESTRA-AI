import tempfile
import unittest
from pathlib import Path

from backend import database


class WardrobeDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "wardrobe.sqlite3"
        self.original_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.database_path
        database.initialize_database()

    def tearDown(self) -> None:
        database.DATABASE_PATH = self.original_path
        self.temp_dir.cleanup()

    def test_create_edit_delete_and_persist_records(self) -> None:
        created = database.create_wardrobe_item("Linen Shirt", "Top", "Ivory", "https://example.test/shirt.jpg")
        updated = database.update_wardrobe_item(created["id"], "Silk Shirt", "Top", "Black", None)

        self.assertIsNotNone(updated)
        self.assertEqual(updated["name"], "Silk Shirt")
        self.assertEqual(database.list_wardrobe_items()[0]["color"], "Black")
        self.assertEqual(database.list_wardrobe_items()[0]["id"], created["id"])
        self.assertTrue(database.delete_wardrobe_item(created["id"]))
        self.assertEqual(database.list_wardrobe_items(), [])

    def test_search_matches_name_category_and_color(self) -> None:
        database.create_wardrobe_item("Denim Jacket", "Outerwear", "Blue")
        database.create_wardrobe_item("Ivory Blouse", "Top", "Ivory")
        database.create_wardrobe_item("Black Trousers", "Bottom", "Black")

        self.assertEqual(len(database.list_wardrobe_items(search="denim")), 1)
        self.assertEqual(len(database.list_wardrobe_items(search="outerwear")), 1)
        self.assertEqual(len(database.list_wardrobe_items(search="ivory")), 1)

    def test_wardrobe_records_are_isolated_by_owner(self) -> None:
        alice_item = database.create_wardrobe_item("Alice Shirt", "Top", "Blue", owner_id="alice")
        bob_item = database.create_wardrobe_item("Bob Jacket", "Outerwear", "Black", owner_id="bob")
        legacy_item = database.create_wardrobe_item("Unassigned Legacy", "Top", "White")

        self.assertEqual([item["id"] for item in database.list_wardrobe_items(owner_id="alice")], [alice_item["id"]])
        self.assertEqual([item["id"] for item in database.list_wardrobe_items(owner_id="bob")], [bob_item["id"]])
        self.assertEqual([item["id"] for item in database.list_wardrobe_items()], [legacy_item["id"]])

        self.assertIsNone(database.update_wardrobe_item(
            alice_item["id"], "Hijacked", "Top", "Red", owner_id="bob"
        ))
        self.assertFalse(database.delete_wardrobe_item(alice_item["id"], owner_id="bob"))
        self.assertEqual(database.list_wardrobe_items(owner_id="alice")[0]["name"], "Alice Shirt")

    def test_starter_kit_is_created_once_per_owner(self) -> None:
        first = database.ensure_starter_kit("alice")

        self.assertTrue(first["created"])
        self.assertEqual(first["item_count"], 12)
        self.assertEqual(first["outfit_count"], 4)
        self.assertEqual(len(database.list_wardrobe_items(owner_id="alice")), 12)
        self.assertEqual(len(database.list_outfits(owner_id="alice")), 4)

        second = database.ensure_starter_kit("alice")

        self.assertFalse(second["created"])
        self.assertEqual(len(database.list_wardrobe_items(owner_id="alice")), 12)
        self.assertEqual(len(database.list_outfits(owner_id="alice")), 4)

    def test_starter_kits_are_private_for_each_account(self) -> None:
        database.ensure_starter_kit("alice")
        database.ensure_starter_kit("bob")

        alice_items = database.list_wardrobe_items(owner_id="alice")
        bob_items = database.list_wardrobe_items(owner_id="bob")
        alice_outfits = database.list_outfits(owner_id="alice")
        bob_outfits = database.list_outfits(owner_id="bob")

        self.assertEqual(len(alice_items), 12)
        self.assertEqual(len(bob_items), 12)
        self.assertTrue({item["id"] for item in alice_items}.isdisjoint({item["id"] for item in bob_items}))
        self.assertEqual(len(alice_outfits), 4)
        self.assertEqual(len(bob_outfits), 4)
        self.assertTrue({outfit["id"] for outfit in alice_outfits}.isdisjoint({outfit["id"] for outfit in bob_outfits}))

        database.delete_wardrobe_item(alice_items[0]["id"], owner_id="alice")
        self.assertEqual(len(database.list_wardrobe_items(owner_id="alice")), 11)
        self.assertEqual(len(database.list_wardrobe_items(owner_id="bob")), 12)

    def test_existing_personal_data_is_not_mixed_with_the_starter_kit(self) -> None:
        personal = database.create_wardrobe_item(
            "My own shirt", "Top", "Blue", owner_id="alice"
        )

        result = database.ensure_starter_kit("alice")

        self.assertFalse(result["created"])
        self.assertEqual(
            [item["id"] for item in database.list_wardrobe_items(owner_id="alice")],
            [personal["id"]],
        )
        self.assertEqual(database.list_outfits(owner_id="alice"), [])


    def test_category_filters_and_invalid_ids(self) -> None:
        top = database.create_wardrobe_item("Knit Top", "Top", "Cream")
        database.create_wardrobe_item("Loafers", "Footwear", "Brown")

        self.assertEqual([item["id"] for item in database.list_wardrobe_items(category="tops")], [top["id"]])
        self.assertEqual(len(database.list_wardrobe_items(category="footwear")), 1)
        self.assertIsNone(database.update_wardrobe_item(99999, "Missing", "Top", "Black"))
        self.assertFalse(database.delete_wardrobe_item(99999))


if __name__ == "__main__":
    unittest.main()
