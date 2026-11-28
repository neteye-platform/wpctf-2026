"""Playwright host for the QuackRates desk browser."""
#R# Reads the key material handoff written by quackrates.provision
#R# (KEY_MATERIAL_PATH, default /opt/challenge/state/key_material.json)
#R# and keeps a headless Chromium page open on the desk URL; the real workload
#R# (offline-token refresh, signed rate calls, /feed polling) runs as
#R# in-page JS. This browser context is where the stored XSS executes — the
#R# credentials ride in localStorage, exactly where the desk needs them.
#R#
#R# Credential injection uses context.add_init_script so the desk key and
#R# offline_token are in localStorage BEFORE any page script runs, on every
#R# navigation.
#R#
#R# Run (supervisord): python driver.py — start LAST, after provisioning.
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

DEFAULT_PAGE_URL = "https://app.ctf.quack/"
ALIVE_POLL_MS = 10_000
GOTO_RETRIES = 10


def _log(msg: str) -> None:
    print(f"[driver] {msg}", flush=True)


# ---------------------------------------------------------------------------
# handoff (written atomically by provision.py: {key, offline_token})
# ---------------------------------------------------------------------------
def load_material(wait_seconds: int = 180) -> tuple[dict, str]:
    """Read the key material handoff, waiting while provisioning has not produced it.

    Raises RuntimeError once ``wait_seconds`` elapse without a usable file.
    """
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            with open("/opt/challenge/state/key_material.json", "r") as f:
                material = json.loads(f.read())
            jwk, offline_token = material["key"], material["offline_token"]
            if not isinstance(jwk, dict) or "d" not in jwk:
                raise ValueError("key lacks the private member 'd'")
            if not offline_token:
                raise ValueError("offline_token is empty")
            return jwk, str(offline_token)
        except Exception as exc:
            if time.monotonic() >= deadline:
                raise RuntimeError(
                    f"key material handoff unusable after {wait_seconds}s: {exc}") from exc
            time.sleep(2.0)


def build_init_script(jwk: dict, offline_token: str) -> str:
    """localStorage seeding executed before page scripts on EVERY navigation.

    The page JS contract (app.js) reads exactly these two keys. Guarded
    because init scripts also run on opaque origins (about:blank), where
    localStorage access throws; on the real desk origin it always applies.
    """
    return (
        "try {\n"
        '  localStorage.setItem("key", ' + json.dumps(json.dumps(jwk)) + ");\n"
        '  localStorage.setItem("offline_token", ' + json.dumps(offline_token) + ");\n"
        "} catch (e) { /* opaque origin, nothing to seed */ }\n"
    )


# ---------------------------------------------------------------------------
# browser lifecycle
# ---------------------------------------------------------------------------
def open_desk_page(browser, jwk: dict, offline_token: str, page_url: str):
    """Fresh context (credentials pre-seeded) navigated to the desk page."""
    context = browser.new_context(ignore_https_errors=True)
    context.add_init_script(build_init_script(jwk, offline_token))
    page = context.new_page()
    for attempt in range(1, GOTO_RETRIES + 1):
        try:
            page.goto(page_url, wait_until="domcontentloaded")
            return context, page
        except Exception:
            if attempt >= GOTO_RETRIES:
                context.close()
                raise
            time.sleep(3.0)
    raise RuntimeError("unreachable")


def main() -> int:
    page_url = os.environ.get("PAGE_URL", DEFAULT_PAGE_URL)

    _log("waiting for provisioning")
    jwk, offline_token = load_material()

    # Imported here (not at module scope) so this module stays importable on
    # machines without the browser bundle (tests, lint).
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage",
                  "--ignore-certificate-errors"],
        )
        fingerprint = json.dumps([jwk, offline_token], sort_keys=True)
        context, page = open_desk_page(browser, jwk, offline_token, page_url)
        _log("running")

        # Keep the page alive forever; its own setInterval loops do the work.
        while True:
            page.wait_for_timeout(ALIVE_POLL_MS)
            # If provisioning re-ran (fresh key + token), the browser's copies
            # are dead material — rebind into a clean context.
            try:
                new_jwk, new_token = load_material(wait_seconds=0)
                new_fingerprint = json.dumps([new_jwk, new_token], sort_keys=True)
            except RuntimeError:
                continue  # transient read/parse hiccup; current session stands
            if new_fingerprint != fingerprint:
                try:
                    context.close()
                except Exception:
                    pass
                jwk, offline_token = new_jwk, new_token
                fingerprint = new_fingerprint
                context, page = open_desk_page(browser, jwk, offline_token, page_url)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        _log("shutting down (SIGINT)")
        sys.exit(0)
    except Exception as exc:
        _log(f"FATAL: {exc}")
        sys.exit(1)
