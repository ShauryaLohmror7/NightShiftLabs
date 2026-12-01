import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from nightshift.api.foundation import create_app


class FixtureApiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "fixtures").mkdir()
        (self.root / "schema.json").write_text(json.dumps({"$defs": {"Example": {}}}))
        (self.root / "fixtures" / "Example.json").write_text('{"value": "fixture"}')
        (self.root / "fixtures" / "Unpublished.json").write_text("{}")
        self.client = TestClient(create_app(self.root))
        self.addCleanup(self.client.close)

    def test_only_published_examples_are_exposed(self):
        self.assertEqual(self.client.get("/api/fixtures").json(), {"source": "fixture", "models": ["Example"]})
        response = self.client.get("/api/fixtures/Example")
        self.assertEqual(response.json(), {"value": "fixture"})
        self.assertEqual(response.headers["X-Nightshift-Source"], "fixture")
        self.assertEqual(self.client.get("/api/fixtures/Unpublished").status_code, 404)

    def test_missing_or_damaged_catalog_is_unavailable(self):
        (self.root / "schema.json").write_text("{")
        self.assertEqual(self.client.get("/api/fixtures").status_code, 503)

    def test_damaged_fixture_is_unavailable(self):
        (self.root / "fixtures" / "Example.json").write_text("")
        self.assertEqual(self.client.get("/api/fixtures/Example").status_code, 503)
