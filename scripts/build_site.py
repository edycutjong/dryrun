"""Generate the landing (site/index.html, scripts/site_landing.py), the judge page (site/judge/, scripts/site_judge.py) and the
deck (site/deck/, scripts/site_deck.py) from committed files only (run from the repo root):

    uv run python scripts/build_site.py

Every number on the pages is read from runs/, records/, evidence/, site/try/data/ or the docs; nothing is typed in. On the
judge page each number names its file and the command that re-runs it.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

SITE_URL = "https://dryrun.edycu.dev"
# cache-buster for link previews: a content hash of the served card, so a changed card gets a new URL
OG_V = __import__("hashlib").sha256((ROOT / "site" / "og-image.png").read_bytes()).hexdigest()[:10]


def version_chip() -> str:
    """Release chip for the footer: the version is read from pyproject.toml, never typed here."""
    m = re.search(r'^version\s*=\s*"([^"]+)"', (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    v = m.group(1) if m else "dev"
    return (f'<a class="chip" href="https://github.com/edycutjong/dryrun/releases/tag/v{v}">v{v}</a>')


def social(title: str, desc: str, icon: str, path: str = "") -> str:
    """Favicon + Open Graph / Twitter card (the card image is docs/assets' og-image at 1200x630). og:description <= 125 chars."""
    assert len(desc) <= 125, (len(desc), desc)
    alt = "Dry run: the pinned question lock-file-sections goes from 10 rows to 0 after a scripted bulk fix; HOLD, nothing pushed"
    return (f'<link rel="icon" href="{icon}" type="image/svg+xml">'
            f'<meta property="og:type" content="website"><meta property="og:site_name" content="Dry run">'
            f'<meta property="og:title" content="{title}"><meta property="og:description" content="{desc}">'
            f'<meta property="og:url" content="{SITE_URL}/{path}">'
            f'<meta property="og:image" content="{SITE_URL}/og-image.png?v={OG_V}"><meta property="og:image:width" content="1200">'
            f'<meta property="og:image:height" content="630"><meta property="og:image:alt" content="{alt}">'
            f'<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{SITE_URL}/og-image.png?v={OG_V}">\n')


def main() -> int:
    import site_landing  # noqa: E402  (scripts/ is on sys.path when run as a script)
    facts = site_landing.write_landing(social("Dry run — rehearse an agent's Neo4j write in Relate before it lands",
                                      "Rehearse an agent's Neo4j write in Relate first: which pinned answers change, and what push cannot carry.",
                                      "icon.svg"), version_chip())
    import site_judge  # noqa: E402
    site_judge.write_judge(facts, social("Dry run — evidence",
                                         "Every number Dry run claims, read from the committed run files, with the command that re-runs it.",
                                         "../icon.svg", "judge/"), version_chip())
    import site_deck  # noqa: E402
    site_deck.write_deck(facts, social("Dry run — deck", "Ten slides on Dry run: the route strip, what relate push cannot carry, parity "
                                       "on Neo4j and the agent trials.", "../icon.svg", "deck/"), version_chip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
