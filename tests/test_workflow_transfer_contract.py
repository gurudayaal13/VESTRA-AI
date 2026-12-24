import unittest
from pathlib import Path


class WorkflowTransferContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app_js = (Path(__file__).parents[1] / "frontend" / "app.js").read_text(encoding="utf-8")

    def test_starter_closet_is_promised_and_illustrations_are_bundled(self) -> None:
        self.assertIn("12 sample garments", self.app_js)
        self.assertIn("4 saved outfits", self.app_js)
        self.assertIn("This is a demo starter closet, not a claim about what you own", self.app_js)
        assets = Path(__file__).parents[1] / "frontend" / "public" / "starter-wardrobe"
        self.assertEqual(len(list(assets.glob("*.svg"))), 12)
        self.assertIn("starter_kit?.created", self.app_js)

    def test_stylist_transfer_keeps_real_ids_and_preferences(self) -> None:
        self.assertIn("item_ids: recommendations[Number(button.dataset.recommendationIndex)].item_ids", self.app_js)
        self.assertIn("preferences: Object.fromEntries(new FormData(form))", self.app_js)
        self.assertIn("const ids = Array.isArray(transfer) ? transfer : (transfer.item_ids || [])", self.app_js)

    def test_composer_transfer_keeps_garment_records(self) -> None:
        self.assertIn("id: item.id, slot, category: item.category, name: item.name", self.app_js)
        self.assertIn("image_url: item.image_url || null", self.app_js)
        self.assertIn("selected_garment_id: null", self.app_js)
        self.assertIn("Try This Outfit", self.app_js)

    def test_dress_filter_and_stylist_composer_transfer_preserve_dress(self) -> None:
        self.assertIn('data-category="dress" type="button">Dresses</button>', self.app_js)
        self.assertIn("['dress', 'Dress', false]", self.app_js)
        self.assertIn("composerSlots.dress", self.app_js)
        self.assertIn("composerCategoryKey(item.category)", self.app_js)
        self.assertIn("`${slot}_id`", self.app_js)
        self.assertIn("composerSlots.dress ? !composerSlots.top && !composerSlots.bottom", self.app_js)
        setup_composer = self.app_js.split("async function setupComposer() {", 1)[1].split(
            "\nfunction renderComposerPreferences()", 1
        )[0]
        self.assertIn("composerSlots = { top: null, bottom: null, dress: null", setup_composer)

    def test_saved_outfit_is_retrieved_before_try_on_navigation(self) -> None:
        self.assertIn("/api/outfits/${outfitId}", self.app_js)
        self.assertIn("This saved outfit is incomplete", self.app_js)
        self.assertIn("contains removed", self.app_js)
        self.assertIn("location.hash = '#try-on'", self.app_js)

    def test_saved_outfit_edit_and_delete_actions_are_wired(self) -> None:
        self.assertEqual(self.app_js.count("async function loadSavedOutfits("), 1)
        self.assertIn("async function loadComposerOutfit(outfitId)", self.app_js)
        self.assertIn("async function deleteComposerOutfit(outfitId)", self.app_js)

        load_function = self.app_js.split("async function loadSavedOutfits(", 1)[1].split(
            "\nasync function loadComposerOutfit(", 1
        )[0]
        for selector in (
            ".load-composer-outfit",
            ".try-on-composer-outfit",
            ".delete-composer-outfit",
        ):
            self.assertIn(f"querySelectorAll('{selector}')", load_function)

        delete_function = self.app_js.split("async function deleteComposerOutfit(", 1)[1].split(
            "\nasync function transferSavedOutfit(", 1
        )[0]
        self.assertIn("method: 'DELETE'", delete_function)
        self.assertIn("await loadSavedOutfits(composerRoot)", delete_function)
        self.assertIn("const method = composerEditingId ? 'PUT' : 'POST'", self.app_js)

    def test_try_on_allows_garment_selection_and_handles_missing_images(self) -> None:
        self.assertIn("try-on-garment-choice", self.app_js)
        self.assertIn("image missing", self.app_js)
        self.assertIn("Browser security requires the local image", self.app_js)

    def test_try_on_uses_structured_provider_errors(self) -> None:
        self.assertIn("apiErrorMessage(data, 'The try-on service could not process this request.')", self.app_js)
        self.assertIn("CLOTHSY_NOT_CONFIGURED", Path(__file__).parents[1].joinpath("backend", "services", "clothsy.py").read_text(encoding="utf-8"))

    def test_cross_origin_composer_methods_are_allowed(self) -> None:
        main_py = Path(__file__).parents[1].joinpath("backend", "main.py").read_text(encoding="utf-8")
        self.assertIn('allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"]', main_py)


    def test_frontend_uses_neon_auth_and_guards_private_routes(self) -> None:
        self.assertIn("createAuthClient", self.app_js)
        self.assertIn("authClient.token()", self.app_js)
        self.assertIn("Authorization", self.app_js)
        self.assertIn("protectedRoutes = new Set(['try-on', 'wardrobe', 'stylist', 'composer'])", self.app_js)


if __name__ == "__main__":
    unittest.main()
