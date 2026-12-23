import unittest
from pathlib import Path


class FrontendStylistContractTests(unittest.TestCase):
    def test_frontend_posts_to_stylist_endpoint_and_maps_network_errors(self) -> None:
        app_js = (Path(__file__).parents[1] / "frontend" / "app.js").read_text(encoding="utf-8")

        self.assertIn("/api/stylist/recommendations", app_js)
        self.assertIn("method: 'POST'", app_js)
        self.assertIn("'Content-Type': 'application/json'", app_js)
        self.assertIn("VESTRA could not reach the FastAPI server", app_js)
        self.assertIn("function apiErrorMessage", app_js)

    def test_try_on_clears_previous_result_before_request_and_on_failure(self) -> None:
        app_js = (Path(__file__).parents[1] / "frontend" / "app.js").read_text(encoding="utf-8")
        submit_function = app_js.split("async function submitTryOn", 1)[1].split("async function legacyLoadWardrobe", 1)[0]
        request_index = submit_function.index("apiFetch('/api/try-on'")
        self.assertLess(submit_function.index("resultImage.classList.add('hidden')"), request_index)
        self.assertLess(submit_function.index("resultImage.removeAttribute('src')"), request_index)
        self.assertIn("typeof data.result_url !== 'string' || !data.result_url.trim()", submit_function)

        failure_branch = submit_function.split("} catch (error) {", 1)[1]
        self.assertIn("resultImage.classList.add('hidden')", failure_branch)
        self.assertIn("resultImage.removeAttribute('src')", failure_branch)


if __name__ == "__main__":
    unittest.main()
