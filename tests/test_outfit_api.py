import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app


class OutfitApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)
        self.dress = {"id": 31, "name": "Silk Dress", "category": "Dress", "color": "Blue", "image_url": None}
        self.top = {"id": 32, "name": "White Shirt", "category": "Top", "color": "White", "image_url": None}
        self.bottom = {"id": 33, "name": "Black Trousers", "category": "Bottom", "color": "Black", "image_url": None}

    def tearDown(self) -> None:
        self.client.close()

    @patch("backend.main.create_outfit", return_value={"id": 1})
    @patch("backend.main.list_wardrobe_items")
    def test_api_saves_a_dress_only_outfit(self, list_items, create_outfit) -> None:
        list_items.return_value = [self.dress]

        response = self.client.post(
            "/api/outfits",
            json={"name": "Dress Look", "dress_id": self.dress["id"]},
        )

        self.assertEqual(response.status_code, 201)
        list_items.assert_called_once_with(owner_id="test-user")
        create_outfit.assert_called_once_with("Dress Look", {"dress": self.dress["id"]}, owner_id="test-user")

    @patch("backend.main.create_outfit", return_value={"id": 2})
    @patch("backend.main.list_wardrobe_items")
    def test_existing_top_and_bottom_outfits_remain_valid(self, list_items, create_outfit) -> None:
        list_items.return_value = [self.top, self.bottom]

        response = self.client.post(
            "/api/outfits",
            json={
                "name": "Classic Look",
                "top_id": self.top["id"],
                "bottom_id": self.bottom["id"],
            },
        )

        self.assertEqual(response.status_code, 201)
        list_items.assert_called_once_with(owner_id="test-user")
        create_outfit.assert_called_once_with(
            "Classic Look",
            {"top": self.top["id"], "bottom": self.bottom["id"]},
            owner_id="test-user",
        )

    def test_outfit_rejects_a_partial_top_and_bottom_base(self) -> None:
        response = self.client.post(
            "/api/outfits",
            json={"name": "Incomplete Look", "top_id": self.top["id"]},
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"], "Choose a dress or both a top and a bottom.")


if __name__ == "__main__":
    unittest.main()
