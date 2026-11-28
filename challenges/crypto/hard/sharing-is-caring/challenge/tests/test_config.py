import unittest
from pathlib import Path

from config import DATABASE_PATH, SERVICE_PORTS, load_config


class ConfigTests(unittest.TestCase):
    def test_only_flag_is_required(self):
        config = load_config({"FLAG": "WPCTF{test}"})
        self.assertEqual(config.flag, "WPCTF{test}")
        self.assertEqual(config.database_path, DATABASE_PATH)
        self.assertEqual(
            [(team.year, team.name) for team in config.last_year_teams],
            [(2023, "PEARACK"), (2024, "LoHacker"), (2025, "Tower of Hanoi")],
        )

    def test_team_id_is_ignored_and_flag_is_not_coerced(self):
        config = load_config({"TEAM_ID": "not-used", "FLAG": "  flag\n"})
        self.assertEqual(config.flag, "  flag\n")

    def test_missing_or_invalid_values_fail_clearly(self):
        with self.assertRaisesRegex(RuntimeError, "FLAG environment variable"):
            load_config({})

    def test_ports_are_fixed(self):
        self.assertEqual(SERVICE_PORTS["ui"], 5000)
        self.assertEqual(SERVICE_PORTS["signing_a"], 5001)
        self.assertEqual(SERVICE_PORTS["signing_b"], 5002)
        self.assertEqual(SERVICE_PORTS["nginx"], 8080)


class ContainerConfigurationTests(unittest.TestCase):
    @staticmethod
    def _root() -> Path:
        """Locate the source tree in both checkout and flattened image layouts."""

        test_file = Path(__file__).resolve()
        checkout_root = test_file.parents[2]
        if (checkout_root / "supervisord.conf").is_file():
            return checkout_root
        # Dockerfile copies challenge/* directly into /app and places the
        # deployment files alongside them.
        image_root = test_file.parents[1]
        if (image_root / "supervisord.conf").is_file():
            return image_root
        raise AssertionError("could not locate the challenge deployment files")

    @classmethod
    def _read(cls, *parts: str) -> str:
        return (cls._root().joinpath(*parts)).read_text()

    def test_supervisor_starts_all_processes(self):
        supervisor = self._read("supervisord.conf")
        for name in ("ui", "signing-a", "signing-b", "bootstrap", "nginx"):
            self.assertIn(f"[program:{name}]", supervisor)
        self.assertIn("[program:bootstrap]", supervisor)
        self.assertIn("autorestart=false", supervisor)

    def test_bootstrap_is_not_an_http_service(self):
        root = self._root()
        bootstrap_path = root / "challenge" / "bootstrap.py"
        if not bootstrap_path.is_file():
            bootstrap_path = root / "bootstrap.py"
        bootstrap = bootstrap_path.read_text()
        self.assertNotIn("Flask", bootstrap)
        self.assertNotIn("@app.get", bootstrap)

    def test_nginx_routes_public_signing_to_a_and_keeps_b_internal(self):
        nginx = self._read("nginx.conf")
        self.assertIn("listen 8080", nginx)
        self.assertIn("location ^~ /api/sign/", nginx)
        self.assertIn("proxy_pass http://127.0.0.1:5001/sign/", nginx)
        self.assertIn("location ^~ /internal/sign-b/", nginx)
        self.assertIn("internal;", nginx)
        self.assertIn("proxy_pass http://127.0.0.1:5002/sign/", nginx)


if __name__ == "__main__":
    unittest.main()
