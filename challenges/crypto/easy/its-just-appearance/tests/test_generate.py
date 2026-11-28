import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

CHALLENGE_DIR = Path(__file__).resolve().parent.parent

if str(CHALLENGE_DIR) not in sys.path:
    sys.path.insert(0, str(CHALLENGE_DIR))

import generate  # noqa: E402

# Ordinary integration tests build the artifact via generate.py (which
# shells out to steghide), so they skip when steghide is missing.
requires_steghide = pytest.mark.skipif(
    shutil.which("steghide") is None, reason="steghide is not installed"
)


@pytest.fixture(scope="module")
def built_artifact(tmp_path_factory):
    out_dir = tmp_path_factory.mktemp("built")
    artifact = out_dir / "its-just-appearance.jpg"
    subprocess.run(
        [sys.executable, "generate.py", "--output", str(artifact)],
        cwd=CHALLENGE_DIR,
        check=True,
        capture_output=True,
    )
    assert artifact.exists()
    return artifact


# --- decoy-passphrase invariant (unit, no steghide needed) ---------------

def test_decoy_invariant_rejects_collision_with_real_flag():
    # Regression: a decoy passphrase whose `wpctf`-wrapped form equals the
    # real flag lets a player score without solving (walkthrough.md Step 1
    # shows them staring right at the decoy). Must be rejected.
    with pytest.raises(ValueError, match="decoy invariant violated"):
        generate.check_decoy_invariant(
            "WPCTF{4_v3ry_34sy_ch4ll3ng3}", "{4_v3ry_34sy_ch4ll3ng3}"
        )


def test_decoy_invariant_accepts_normal_values():
    # The shipped configuration must satisfy the invariant...
    config = generate.load_config()
    flag = generate.load_flag()
    generate.check_decoy_invariant(flag, config["decoy"]["passphrase"])

    # ...and unrelated decoys must pass regardless of shape (braced or
    # bare), as long as they don't collide.
    generate.check_decoy_invariant("WPCTF{real_body}", "{other}")
    generate.check_decoy_invariant("WPCTF{real_body}", "real_b0dy")


def test_load_config_parses_challenge_toml():
    # Behavior check for the tomli-backed config loader: the shipped
    # challenge.toml must parse into the structure the pipeline relies on.
    config = generate.load_config()
    assert config["cipher"]["algorithm"] in generate.CIPHERS
    assert "{flag}" in config["message"]["template"]
    assert config["decoy"]["passphrase"]
    assert config["image"]["source"] and config["output"]["artifact"]


def test_submitted_decoy_flag_wraps_wpctf_around_decoy():
    assert (
        generate.submitted_decoy_flag("{4_v3ry_34sy_ch4ll3ng3}")
        == "WPCTF{4_v3ry_34sy_ch4ll3ng3}"
    )
    assert generate.submitted_decoy_flag("no_braces") == "WPCTF{no_braces}"


# --- artifact integration tests -------------------------------------------

@requires_steghide
def test_solve_recovers_the_real_flag(built_artifact):
    expected_flag = (CHALLENGE_DIR / "flag.txt").read_text().strip()
    result = subprocess.run(
        [sys.executable, "solve.py", str(built_artifact), "--flag-file", "flag.txt"],
        cwd=CHALLENGE_DIR,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert expected_flag in result.stdout


@requires_steghide
def test_decoy_passphrase_is_visible_in_cleartext(built_artifact):
    raw = built_artifact.read_bytes()
    assert b"the flag for this challenge is {" in raw


@requires_steghide
def test_real_flag_never_appears_verbatim(built_artifact):
    expected_flag = (CHALLENGE_DIR / "flag.txt").read_text().strip()
    raw = built_artifact.read_bytes()
    assert expected_flag.encode() not in raw


@requires_steghide
def test_artifact_is_a_valid_baseline_jpeg(built_artifact):
    from PIL import Image

    with Image.open(built_artifact) as im:
        im.verify()

    with Image.open(built_artifact) as im:
        assert "progression" not in im.info


# --- release path (build.sh -> zip) end-to-end -----------------------------

def test_release_path_end_to_end(tmp_path):
    # The release path must never silently skip: ship-blocking checks run
    # wherever the suite runs.
    if shutil.which("steghide") is None:
        pytest.fail(
            "release-path test requires steghide to be provisioned; "
            "refusing to silently skip a ship-blocking check"
        )

    # Disposable copy of the challenge's build inputs (the directory name
    # matters: build.sh derives the artifact/zip names from it).
    src = tmp_path / "release-sandbox" / CHALLENGE_DIR.name
    src.parent.mkdir(parents=True)
    shutil.copytree(
        CHALLENGE_DIR,
        src,
        ignore=shutil.ignore_patterns(
            "__pycache__", ".pytest_cache", ".venv", "tests", "*.zip"
        ),
    )

    result = subprocess.run(
        ["bash", "build.sh"], cwd=src, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stdout + result.stderr

    # The release ZIP must contain exactly the player artifact.
    zip_path = src / f"{CHALLENGE_DIR.name}.zip"
    assert zip_path.is_file(), f"build.sh did not produce {zip_path}"
    with zipfile.ZipFile(zip_path) as zf:
        assert zf.namelist() == ["its-just-appearance.jpg"]
        extracted = tmp_path / "release-extracted"
        zf.extractall(extracted)

    assert sorted(p.name for p in extracted.iterdir()) == ["its-just-appearance.jpg"]
    artifact = extracted / "its-just-appearance.jpg"

    # Scan the shipped bytes: real flag must be absent; the artifact must
    # still be a genuine artifact (JPEG SOI + visible decoy), not an empty
    # or placeholder file that would pass the absence checks for free.
    data = artifact.read_bytes()
    flag = (src / "flag.txt").read_text().strip()
    assert flag.encode() not in data
    assert data[:2] == b"\xff\xd8"
    assert b"the flag for this challenge is {" in data

    # Organizer-only materials must not ride along in the release. The
    # exact-namelist assertion above already forbids them by name; also
    # make sure none of their *content* leaked into the artifact.
    for organizer_file in ("walkthrough.md", "generate.py", "solve.py"):
        path = CHALLENGE_DIR / organizer_file
        if not path.exists():
            continue
        lines = path.read_text().splitlines()
        marker = next(
            (
                line.strip()
                for line in lines
                if line.strip() and not line.startswith("#!")
            ),
            "",
        )
        assert marker and marker.encode("utf-8", "ignore") not in data, (
            f"organizer-only content from {organizer_file} leaked into release"
        )

    # Solve the *extracted release artifact* (not the source tree copy).
    result = subprocess.run(
        [sys.executable, "solve.py", str(artifact), "--flag-file", "flag.txt"],
        cwd=src,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert flag in result.stdout
