"""QuackBank ledger portal HTTP surface: pages, assets, and info routes.

Serves the static page shells from ``page/`` and their CSS/JS assets from
``static/`` inside this package, plus the crawler policy file. Everything
here is a read-only file response; names that do not resolve to a regular
file under the package directories answer 404.
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse

router = APIRouter()

PAGE_DIR = Path(__file__).resolve().parent / "page"
STATIC_DIR = (Path(__file__).resolve().parent / "static").resolve()


def _serve_page(filename: str) -> FileResponse:
    # Existence checked per-request, never at import: a missing asset must
    # 404, not break service startup.
    path = PAGE_DIR / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(path)


# ---------------------------------------------------------------------------
# Portal pages (fixed route -> fixed filename; no user input in the path)
# ---------------------------------------------------------------------------
@router.get("/bank")
def bank_home() -> FileResponse:
    """Portal landing page."""
    return _serve_page("index.html")


@router.get("/bank/accounts")
def bank_accounts() -> FileResponse:
    """Account directory view."""
    return _serve_page("accounts.html")


@router.get("/bank/transactions")
def bank_transactions() -> FileResponse:
    """Public record browser and search view."""
    return _serve_page("transactions.html")


@router.get("/bank/submit")
def bank_submit() -> FileResponse:
    """Settlement submission form view."""
    return _serve_page("submit.html")


@router.get("/bank/settlements")
def bank_settlements() -> FileResponse:
    """Settlement history view."""
    return _serve_page("settlements.html")


@router.get("/bank/receipt")
def bank_receipt() -> FileResponse:
    """Per-settlement receipt shell (the ``id`` query param is read
    client-side)."""
    return _serve_page("receipt.html")


@router.get("/bank/docs")
def bank_docs() -> FileResponse:
    """Settlement file-format documentation view."""
    return _serve_page("docs.html")


@router.get("/bank/about")
def bank_about() -> FileResponse:
    """About QuackBank."""
    return _serve_page("about.html")


@router.get("/status")
def status_page() -> FileResponse:
    """Service status board."""
    return _serve_page("status.html")


# ---------------------------------------------------------------------------
# Static assets (confined to STATIC_DIR)
# ---------------------------------------------------------------------------
@router.get("/bank/static/{name:path}")
def static_asset(name: str) -> FileResponse:
    """Portal CSS/JS/image asset from the package static directory."""
    # This service runs privileged on shared infrastructure, so a URL
    # segment must NEVER escape STATIC_DIR. Reject traversal-shaped input
    # before touching the filesystem, then resolve and re-verify that the
    # final path (symlinks followed) is still inside STATIC_DIR.
    decoded = unquote(name)
    if (
        not name
        or "\x00" in name
        or "\x00" in decoded
        or name.startswith("/")
        or "%2e" in name.lower()
        or ".." in name
        or ".." in decoded
        or unquote(decoded) != decoded  # double-encoded: not expected, reject
    ):
        raise HTTPException(status_code=404, detail="not found")
    target = (STATIC_DIR / name).resolve()
    if not target.is_relative_to(STATIC_DIR) or not target.is_file():
        raise HTTPException(status_code=404, detail="not found")
    return FileResponse(target)


# ---------------------------------------------------------------------------
# Crawler policy
# ---------------------------------------------------------------------------
ROBOTS_TEXT = (
    "User-agent: *\n"
    "Disallow: /bank/admin\n"
    "Disallow: /internal\n"
    "Disallow: /backup\n"
)


@router.get("/robots.txt", response_class=PlainTextResponse)
def robots() -> str:
    """Crawler directives for this origin."""
    return ROBOTS_TEXT
