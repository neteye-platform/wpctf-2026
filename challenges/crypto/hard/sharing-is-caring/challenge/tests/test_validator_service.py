import tempfile
import unittest
from pathlib import Path

try:
    import flask  # noqa: F401
except ModuleNotFoundError:
    FLASK_AVAILABLE = False
else:
    FLASK_AVAILABLE = True

from config import VALIDATOR_B_PRIVATE_KEY
from server import KeyStore

if FLASK_AVAILABLE:
    from signing_service import SigningService, create_app
else:
    SigningService = create_app = None


@unittest.skipUnless(FLASK_AVAILABLE, "Flask is installed in the container image")
class SigningServiceTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.database = str(Path(self.tempdir.name) / "state.sqlite3")
        self.a_client = create_app(SigningService(self.database, "a")).test_client()
        self.b_client = create_app(SigningService(self.database, "b")).test_client()

    def tearDown(self):
        self.tempdir.cleanup()

    def test_instances_share_protocol_routes_but_have_distinct_roles(self):
        self.assertEqual(
            self.a_client.get("/health").get_json(),
            {"service": "signing-a", "status": "ok"},
        )
        self.assertEqual(
            self.b_client.get("/health").get_json(),
            {"service": "signing-b", "status": "ok"},
        )
        self.assertEqual(self.a_client.get("/handover").status_code, 404)
        handover = self.b_client.get("/handover")
        self.assertEqual(handover.status_code, 200)
        self.assertEqual(int(handover.get_json()["x_b"], 16), VALIDATOR_B_PRIVATE_KEY)
        self.assertEqual(
            KeyStore(self.database).load_or_create().secret_b, VALIDATOR_B_PRIVATE_KEY
        )


if __name__ == "__main__":
    unittest.main()
