import unittest

from fastapi.testclient import TestClient

from backend.main import app


class HomepageRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def tearDown(self) -> None:
        self.client.close()

    def test_root_serves_existing_homepage(self) -> None:
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn("VESTRA AI", response.text)
        self.assertIn("text/html", response.headers["content-type"])

    def test_static_assets_are_served(self) -> None:
        stylesheet = self.client.get("/styles.css")
        script = self.client.get("/app.js")

        self.assertEqual(stylesheet.status_code, 200)
        self.assertIn("text/css", stylesheet.headers["content-type"])
        self.assertEqual(script.status_code, 200)
        self.assertIn("javascript", script.headers["content-type"])

    def test_api_and_docs_routes_are_not_replaced(self) -> None:
        openapi = self.client.get("/openapi.json")
        docs = self.client.get("/docs")

        self.assertEqual(openapi.status_code, 200)
        self.assertEqual(docs.status_code, 200)
        self.assertIn("/api/health", openapi.json()["paths"])


if __name__ == "__main__":
    unittest.main()
