import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app


class StylistApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    @patch("backend.main.ensure_starter_kit")
    @patch("backend.main.list_wardrobe_items")
    def test_recommendations_use_real_wardrobe_rows(self, list_items, ensure_starter) -> None:
        list_items.return_value = [
            {"id": 1, "name": "White Shirt", "category": "Top", "color": "White", "image_url": None},
            {"id": 2, "name": "Black Trousers", "category": "Bottom", "color": "Black", "image_url": None},
        ]

        response = self.client.post(
            "/api/stylist/recommendations",
            json={"occasion": "work", "style_preference": "classic", "colour_preference": "any"},
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["recommendations"])
        self.assertEqual(payload["recommendations"][0]["item_ids"], [1, 2])
        list_items.assert_called_once_with(owner_id="test-user")

    @patch("backend.main.ensure_starter_kit")
    @patch("backend.main.list_wardrobe_items", return_value=[])
    def test_empty_wardrobe_returns_helpful_message(self, list_items, ensure_starter) -> None:
        response = self.client.post(
            "/api/stylist/recommendations",
            json={"occasion": "everyday", "style_preference": "minimal", "colour_preference": "any"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["recommendations"], [])
        self.assertIn("wardrobe is empty", response.json()["message"].lower())

    def test_invalid_stylist_preferences_return_validation_error(self) -> None:
        response = self.client.post(
            "/api/stylist/recommendations",
            json={"occasion": "invalid", "style_preference": "minimal", "colour_preference": "any"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertTrue(response.json()["detail"])

    @patch("backend.main.ensure_starter_kit")
    @patch(
        "backend.main.list_wardrobe_items",
        return_value=[{"id": 7, "name": "Blue Dress", "category": "Dress", "color": "Blue", "image_url": None}],
    )
    def test_dress_only_wardrobe_produces_a_single_item_recommendation(self, list_items, ensure_starter) -> None:
        response = self.client.post(
            "/api/stylist/recommendations",
            json={"occasion": "evening", "style_preference": "romantic", "colour_preference": "any"},
        )

        self.assertEqual(response.status_code, 200)
        recommendation = response.json()["recommendations"][0]
        self.assertEqual(recommendation["item_ids"], [7])
        self.assertEqual(recommendation["items"][0]["category"], "Dress")

    @patch(
        "backend.main.create_favorite_outfit",
        return_value={"id": 9, "title": "Romantic Evening", "item_ids": [7]},
    )
    @patch(
        "backend.main.list_wardrobe_items",
        return_value=[{"id": 7, "name": "Blue Dress", "category": "Dress", "color": "Blue", "image_url": None}],
    )
    def test_dress_only_stylist_recommendation_can_be_saved(self, list_items, create_favorite) -> None:
        response = self.client.post(
            "/api/stylist/favorites",
            json={
                "occasion": "evening",
                "style_preference": "romantic",
                "colour_preference": "any",
                "item_ids": [7],
            },
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["favorite"]["item_ids"], [7])
        create_favorite.assert_called_once()
        self.assertEqual(create_favorite.call_args.kwargs["owner_id"], "test-user")


if __name__ == "__main__":
    unittest.main()
