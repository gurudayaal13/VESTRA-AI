import unittest

from backend.stylist_engine import generate_recommendations


def wardrobe_item(item_id: int, name: str, category: str, color: str) -> dict:
    return {"id": item_id, "name": name, "category": category, "color": color, "image_url": None}


class StylistEngineTests(unittest.TestCase):
    def test_empty_wardrobe_is_actionable(self) -> None:
        result = generate_recommendations([], "work", "classic", "neutral")
        self.assertEqual(result["recommendations"], [])
        self.assertIn("wardrobe is empty", result["message"])

    def test_tops_only_names_missing_bottom(self) -> None:
        result = generate_recommendations(
            [wardrobe_item(1, "Silk Shirt", "Top", "Ivory")],
            "work",
            "classic",
            "neutral",
        )
        self.assertEqual(result["recommendations"], [])
        self.assertIn("bottom", result["message"])

    def test_top_and_bottom_form_complete_looks(self) -> None:
        items = [
            wardrobe_item(1, "Silk Shirt", "Top", "Ivory"),
            wardrobe_item(2, "Tailored Trousers", "Bottom", "Navy"),
        ]
        result = generate_recommendations(items, "work", "classic", "neutral")
        self.assertGreaterEqual(len(result["recommendations"]), 1)
        self.assertEqual(set(result["recommendations"][0]["item_ids"]), {1, 2})

    def test_complete_categories_are_included_when_available(self) -> None:
        items = [
            wardrobe_item(1, "Silk Shirt", "Top", "Ivory"),
            wardrobe_item(2, "Tailored Trousers", "Bottom", "Navy"),
            wardrobe_item(3, "Long Coat", "Outerwear", "Camel"),
            wardrobe_item(4, "Loafers", "Footwear", "Black"),
        ]
        result = generate_recommendations(items, "work", "classic", "neutral")
        self.assertTrue(result["recommendations"])
        first_categories = {item["category"] for item in result["recommendations"][0]["items"]}
        self.assertTrue({"Top", "Bottom"}.issubset(first_categories))
        self.assertTrue(first_categories.issubset({item["category"] for item in items}))


if __name__ == "__main__":
    unittest.main()
