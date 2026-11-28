
Scope: we are creating a hard challenge for a CTF. It takes inspiration from
the `wp2shell` WordPress exploit (a validation/execution desync), but does not
use WordPress: it is an original multi-service stack that adds its own
weaknesses on top of that idea.

The challenge will be outlined by ADR documents on ./docs/
Each decision MUST be recorded there
Anything under discussion / not decided MUST NOT be recorded

In the ./src is where the code of the challenge must be placed.

The challenge will be deployed as a single container containing all services, one for team that's playing the CTF

## Writing comments (player-source redaction)

Player-facing source is generated with `just dist` (script: `scripts/make_dist.py`),
which copies `src/` to `dist/`, drops `tests/` and `solve/`, redacts the flag, and
strips comments. Whether a comment reaches players depends on how it is written:

- **Python (`.py`)**: every `#` comment is removed automatically (via `tokenize`);
  **docstrings are KEPT**. So: never put spoilers (anything revealing the intended
  vulnerability or solution path) in a docstring. Put solution/implementation notes
  in `#` comments, which never ship. Keep docstrings to neutral, non-spoiler intent.
- **Everything else**: a comment is stripped from `dist` ONLY if it is a FULL-LINE
  comment that starts at **column 0** with the language's removable marker, text
  following it verbatim:
  - `#`-comment files (shell, `Caddyfile`, `supervisord.conf`, `requirements.txt`, `.env.example`): `#R# ...`
  - SQL (`.sql`): `--R# ...`
  - JavaScript (`.js`): `//R# ...`
- Rules for markers: always a full line, always from column 0, always the exact
  opener+`R#`. Inline comments must be moved onto their own marker line (the code
  line keeps no trailing comment). A non-Python comment WITHOUT the marker — or not
  at column 0 — ships to players verbatim.
- Never rely on comments to hide the flag; `just dist` redacts the flag separately.

