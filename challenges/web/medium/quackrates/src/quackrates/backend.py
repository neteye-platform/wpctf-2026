"""QuackRates backend — desk page + rate-feed API, internal port 8003."""
#R# --- maintainer notes (ADR-0006; stripped from the player drop) ---
#R# Serves the public "live FX desk" page and the /feed endpoint that ships the
#R# newest shared.rate_annotations rows to the browser VERBATIM. That is the
#R# intentional stored-XSS sink (ADR-0006 / frozen contract §QuackRates): the page
#R# inserts these annotations as raw HTML. Do NOT escape them here, and do NOT add
#R# a Content-Security-Policy — the sink only fires while the page has no effective
#R# CSP.
#R#
#R# Deliberately absent:
#R#   * NO /flag route — the flag lives on flag.ctf.quack at the resource server
#R#     (contract C5); Caddy's app-origin catch-all sends /flag here, where it must
#R#     404. FastAPI's default 404 covers it; keep it that way.
#R#   * No auth — public desk page.
#R#   * No writes — the feed helper opens a read-only SELECT on
#R#     shared.rate_annotations through the ledger_app role.
#R#
#R# Run (supervisord): uvicorn backend:app --host 0.0.0.0 --port 8003
#R# (the module is imported as top-level backend from /opt/challenge/quackrates).
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote_plus

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

PAGE_DIR = Path(__file__).resolve().parent / "page"

# Frozen query (frozen contract §QuackRates / ADR-0006): newest 20 rows,
# read-only. Injected rows carry movement_id=1 with no FK — never JOIN to
# ledger tables.
FEED_SQL = (
    "SELECT movement_id, annotation FROM shared.rate_annotations "
    "ORDER BY created_at DESC LIMIT 20"
)

app = FastAPI(title="QuackRates Desk", docs_url=None, redoc_url=None,
              openapi_url=None)

print("quackrates desk running", flush=True)


# ---------------------------------------------------------------------------
# database (read-only)
# ---------------------------------------------------------------------------
def psycopg_dsn() -> str:
    """libpq DSN on the ledger_app role.

    env ``LEDGER_DATABASE_URL`` wins (exported by entrypoint.sh); otherwise
    build the contract default from ``LEDGER_DB_PASSWORD``. A SQLAlchemy-style
    ``+psycopg`` scheme suffix is stripped — psycopg takes plain URLs.
    """
    url = (os.environ.get("LEDGER_DATABASE_URL") or "").strip()
    if not url:
        password = os.environ.get("LEDGER_DB_PASSWORD", "")
        url = f"postgresql://ledger_app:{quote_plus(password)}@localhost:5432/challenge"
    scheme, sep, rest = url.partition("://")
    return f"{scheme.removesuffix('+psycopg')}://{rest}" if sep else url


def fetch_feed_rows() -> list[dict]:
    """Latest rate annotations, newest first. SELECT only."""
    #R# The returned annotation values are byte-for-byte what the database holds —
    #R# an ADR-0006 SQLi payload (<svg onload=...>) must survive this function
    #R# untouched, because the page renders it as HTML. Escaping or filtering added
    #R# here silently breaks the challenge chain.
    import psycopg  # lazy: module stays importable/testable without the driver

    with psycopg.connect(psycopg_dsn(), autocommit=True, connect_timeout=5) as conn:
        rows = conn.execute(FEED_SQL).fetchall()
    return [{"movement_id": int(movement_id), "annotation": annotation}
            for movement_id, annotation in rows]


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------
@app.get("/")
async def index() -> HTMLResponse:
    # No CSP header on purpose (ADR-0006): inline event handlers arriving via
    # the feed must execute. FastAPI/uvicorn/Caddy add none; keep it that way.
    html = (PAGE_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html)


@app.get("/app.js")
async def app_js() -> FileResponse:
    return FileResponse(PAGE_DIR / "app.js", media_type="text/javascript")


@app.get("/feed")
async def feed() -> JSONResponse:
    try:
        rows = fetch_feed_rows()
    except Exception:  # DB hiccup must not wedge the page's poll loop
        return JSONResponse([], status_code=503)
    return JSONResponse(rows)


@app.get("/health")
async def health() -> dict:
    """Non-mutating liveness for P5 health checks. No secrets, no auth."""
    return {"status": "ok", "service": "quackrates_backend"}
