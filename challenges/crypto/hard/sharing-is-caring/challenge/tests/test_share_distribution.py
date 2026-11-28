import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class ShareDistributionTests(unittest.TestCase):
    def test_share_package_imports_without_server_package(self):
        source_share = Path(__file__).resolve().parents[1] / "share"
        with tempfile.TemporaryDirectory() as tempdir:
            package_root = Path(tempdir) / "challenge"
            shutil.copytree(source_share, package_root / "share")
            subprocess.run(
                [sys.executable, "-c", "import share"],
                cwd=package_root,
                check=True,
            )


if __name__ == "__main__":
    unittest.main()
