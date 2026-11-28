"""Portal UI route tests: page serving, robots policy, static confinement.

No database needed — these exercise app.ui through a plain TestClient.
Skips cleanly when FastAPI/httpx or the ledger service dependencies are
unavailable. Page files are owned by the frontend lane: a route whose
page file does not exist yet is skipped per-file, not failed.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

SRC_DIR = Path(__file__).resolve().parent.parent
LEDGER_DIR = SRC_DIR / "ledger"
PAGE_DIR = LEDGER_DIR / "app" / "page"
STATIC_DIR = LEDGER_DIR / "app" / "static"

# route -> page file the frontend lane provides
PAGE_ROUTES = [
    ("/bank", "index.html"),
    ("/bank/accounts", "accounts.html"),
    ("/bank/transactions", "transactions.html"),
    ("/bank/submit", "submit.html"),
    ("/bank/settlements", "settlements.html"),
    ("/bank/receipt?id=1", "receipt.html"),
    ("/bank/docs", "docs.html"),
    ("/bank/about", "about.html"),
    ("/status", "status.html"),
]

# Traversal / smuggle probes against the static route. None may return 200
# or file content; each must 404 cleanly (never a 500).
TRAVERSAL_PROBES = [
    "/bank/static/....//....//proc/self/environ",
    "/bank/static/....//....//opt/challenge/state/key_material.json",
    "/bank/static/..%2f..%2f..%2fetc%2fpasswd",
    "/bank/static/%2e%2e%2f%2e%2e%2f%2e%2e%2fetc%2fpasswd",
    "/bank/static/%252e%252e%252f%252e%252e%252fetc%252fpasswd",
    "/bank/static/../../../etc/passwd",
    "/bank/static//etc/passwd",
    "/bank/static/%2fetc%2fpasswd",
    "/bank/static/x%00.txt",
    "/bank/static/%00",
    "/bank/static/portal.css/%2e%2e/%2e%2e/settlement-format.txt",
]


@pytest.fixture(scope="module")
def ui_client():
    if str(LEDGER_DIR) not in sys.path:
        sys.path.insert(0, str(LEDGER_DIR))
    try:
        from fastapi.testclient import TestClient

        from app.main import app
    except ImportError as exc:  # deps come from src/ledger/requirements.txt
        pytest.skip(f"ledger service dependencies unavailable: {exc}")
    return TestClient(app)


# ---------------------------------------------------------------------------
# pages
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "route,filename", PAGE_ROUTES, ids=[r for r, _ in PAGE_ROUTES]
)
def test_page_route_serves_when_file_exists(ui_client, route, filename):
    if not (PAGE_DIR / filename).is_file():
        pytest.skip(f"page file not present (frontend lane owns it): {filename}")
    resp = ui_client.get(route)
    assert resp.status_code == 200, (route, resp.text[:200])
    assert "text/html" in resp.headers["content-type"]
    assert resp.text.strip()


def test_missing_page_is_clean_404_not_crash(ui_client):
    # A route whose file may be absent must 404 cleanly either way; the
    # parametrized test above proves the 200 path once files land.
    for route, filename in PAGE_ROUTES:
        if (PAGE_DIR / filename).is_file():
            continue
        assert ui_client.get(route).status_code == 404, route


# ---------------------------------------------------------------------------
# robots.txt (exact neutral content, per the feature plan)
# ---------------------------------------------------------------------------

def test_robots_txt_exact(ui_client):
    resp = ui_client.get("/robots.txt")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    assert resp.text == (
        "User-agent: *\n"
        "Disallow: /bank/admin\n"
        "Disallow: /internal\n"
        "Disallow: /backup\n"
    )


# ---------------------------------------------------------------------------
# static assets: legit names serve, traversal-shaped names never do
# ---------------------------------------------------------------------------

def test_known_static_asset_serves(ui_client):
    # The settlement format doc always ships in static/.
    resp = ui_client.get("/bank/static/settlement-format.txt")
    assert resp.status_code == 200
    assert "L|DEBIT|CREDIT|AMT|CUR|MEMO" in resp.text


@pytest.mark.parametrize(
    "name", ["portal.css", "portal.js"], ids=["css", "js"]
)
def test_frontend_assets_serve_when_present(ui_client, name):
    if not (STATIC_DIR / name).is_file():
        pytest.skip(f"asset not present (frontend lane owns it): {name}")
    assert ui_client.get(f"/bank/static/{name}").status_code == 200


@pytest.mark.parametrize("probe", TRAVERSAL_PROBES)
def test_static_traversal_blocked(ui_client, probe):
    resp = ui_client.get(probe)
    assert resp.status_code == 404, (probe, resp.status_code, resp.text[:200])
    body = resp.content.lower()
    # never leak file content through an error path either
    assert b"root=" not in body          # /proc/self/environ
    assert b"flag" not in body
    assert b"BEGIN" not in body          # key material
    assert b"<html" not in body          # no page bleed-through
