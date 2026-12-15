#!/usr/bin/env python3
"""Rebuild assets/stats.svg and assets/heatmap.svg from live GitHub data.

The two stills in assets/stills/ are embedded into the cards on every run, so
the artwork stays put and only the numbers and the calendar change.

Local run:
    GITHUB_TOKEN=$(gh auth token) python scripts/build_cards.py

In GitHub Actions GITHUB_TOKEN is supplied by the workflow. A token is not
required for a public profile, it just raises the API rate limit.

Only the standard library is used, so there is nothing to install.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path

API = "https://api.github.com"
ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
STILLS = ASSETS / "stills"

DEFAULT_LOGIN = "laurencechua"

# Palette shared with the hand-built cards in this repo.
INK = "#0b0f1a"
INK_EDGE = "#150d1a"
BORDER = "#1d2744"
ACCENT = "#ff3b4e"
TEXT = "#e8ecf8"
MUTED = "#8fa0c8"
DIM = "#5b6785"
MONO = "'JetBrains Mono','Fira Code',Consolas,monospace"

# GitHub's five heat levels, mapped onto the profile palette.
LEVEL_FILL = {
    0: "#1a2140",
    1: "#34437f",
    2: "#5a6fd0",
    3: "#9fb3ff",
    4: ACCENT,
}

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


# --------------------------------------------------------------------------- #
# fetching
# --------------------------------------------------------------------------- #


def _get(url: str, *, token: str | None = None, accept: str | None = None) -> str:
    headers = {
        "User-Agent": "laurencechua-profile-cards/1.0 (+https://github.com/laurencechua)",
        "Accept": accept or "*/*",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", "replace")


def _get_with_retry(url: str, *, token: str | None = None, accept: str | None = None,
                    attempts: int = 3) -> str:
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return _get(url, token=token, accept=accept)
        except (urllib.error.URLError, TimeoutError) as exc:  # transient
            last = exc
            if attempt + 1 < attempts:
                time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"could not fetch {url}: {last}")


def fetch_account(login: str, token: str | None) -> tuple[int, int, int]:
    """Return (public repositories, non-fork stars, followers)."""
    profile = json.loads(
        _get_with_retry(f"{API}/users/{login}", token=token,
                        accept="application/vnd.github+json")
    )

    stars = 0
    page = 1
    while True:
        repos = json.loads(
            _get_with_retry(
                f"{API}/users/{login}/repos?per_page=100&page={page}&type=owner",
                token=token,
                accept="application/vnd.github+json",
            )
        )
        if not repos:
            break
        stars += sum(int(repo.get("stargazers_count") or 0)
                     for repo in repos if not repo.get("fork"))
        if len(repos) < 100:
            break
        page += 1

    return int(profile.get("public_repos") or 0), stars, int(profile.get("followers") or 0)


_TD = re.compile(r"<td\b[^>]*>")
_ATTR = re.compile(r'([a-zA-Z0-9:_-]+)="([^"]*)"')
_TIP = re.compile(
    r'for="(contribution-day-component-\d+-\d+)"[^>]*>([^<]*)</tool-tip>'
)
_CELL_ID = re.compile(r"contribution-day-component-(\d+)-(\d+)$")


def fetch_contributions(login: str) -> list[tuple[date, int, int, int, int]]:
    """Scrape the public contribution calendar.

    Returns (day, weekday row, week column, level 0-4, count) tuples. The
    endpoint is the same partial the profile page renders, so no token and no
    GraphQL call is needed.
    """
    html = ""
    for url in (
        f"https://github.com/users/{login}/contributions",
        f"https://github.com/{login}",
    ):
        try:
            html = _get_with_retry(url)
        except RuntimeError:
            continue
        if "contribution-day-component" in html:
            break
    if "contribution-day-component" not in html:
        raise RuntimeError("contribution calendar was not in the response")

    counts: dict[str, int] = {}
    for cid, tip in _TIP.findall(html):
        match = re.match(r"(\d+|No)\s+contributions?", tip.strip())
        if match:
            counts[cid] = 0 if match.group(1) == "No" else int(match.group(1))

    cells: dict[date, tuple[date, int, int, int, int]] = {}
    for tag in _TD.findall(html):
        attrs = dict(_ATTR.findall(tag))
        day, cid, level = attrs.get("data-date"), attrs.get("id", ""), attrs.get("data-level")
        grid = _CELL_ID.search(cid)
        if not (day and level and grid):
            continue
        try:
            parsed = datetime.strptime(day, "%Y-%m-%d").date()
        except ValueError:
            continue
        cells[parsed] = (
            parsed,
            int(grid.group(1)),
            int(grid.group(2)),
            int(level),
            counts.get(cid, 0),
        )

    if len(cells) < 300:
        raise RuntimeError(f"only {len(cells)} calendar cells parsed")
    return sorted(cells.values(), key=lambda cell: (cell[1], cell[2]))


# --------------------------------------------------------------------------- #
# rendering
# --------------------------------------------------------------------------- #


def data_uri(path: Path) -> str:
    if not path.exists():
        raise SystemExit(
            f"missing still {path.relative_to(ROOT)} - keep the artwork in assets/stills/"
        )
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


# Each still is shaded differently: the stats card fades the art out towards the
# numbers, while the heatmap sits under a flat, darker wash so the cells read.
SHADES = {
    "stats": (
        f'<linearGradient id="shade" x1="0" y1="0" x2="1" y2="0">\n'
        f'      <stop offset="0" stop-color="{INK}" stop-opacity="0.93"/>\n'
        f'      <stop offset="0.55" stop-color="{INK}" stop-opacity="0.78"/>\n'
        f'      <stop offset="1" stop-color="{INK_EDGE}" stop-opacity="0.55"/>\n'
        f'    </linearGradient>'
    ),
    "heatmap": (
        f'<linearGradient id="shade" x1="0" y1="0" x2="0" y2="1">\n'
        f'      <stop offset="0" stop-color="{INK}" stop-opacity="0.8"/>\n'
        f'      <stop offset="1" stop-color="{INK}" stop-opacity="0.9"/>\n'
        f'    </linearGradient>'
    ),
}


def _card(art: str, height: int, body: str, label: str, *, shade: str,
          animate_image: bool = False) -> str:
    """Wrap card body markup in the shared dark panel with the embedded still."""
    pulse = ('\n      <animate attributeName="opacity" values="0.85;1;0.85" '
             'dur="8s" repeatCount="indefinite"/>' if animate_image else "")
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 {height}" width="900" height="{height}" role="img" aria-label="{label}">
  <defs>
    <clipPath id="card"><rect x="1" y="1" width="898" height="{height - 2}" rx="16"/></clipPath>
    {SHADES[shade]}
  </defs>
  <g clip-path="url(#card)">
    <rect width="900" height="{height}" fill="{INK}"/>
    <image href="{art}" x="0" y="0" width="900" height="{height}" preserveAspectRatio="xMidYMid slice">{pulse}
    </image>
    <rect width="900" height="{height}" fill="url(#shade)"/>
    <rect x="0" y="0" width="900" height="3" fill="{ACCENT}" opacity="0.8"/>
  </g>
  <rect x="1" y="1" width="898" height="{height - 2}" rx="16" fill="none" stroke="{BORDER}" stroke-width="2"/>
{body}
</svg>
"""


def render_stats(login: str, repos: int, stars: int, contributions: int,
                 followers: int) -> str:
    stats = (
        (50, repos, "REPOSITORIES"),
        (255, stars, "STARS"),
        (460, contributions, "CONTRIBUTIONS"),
        (665, followers, "FOLLOWERS"),
    )
    blocks = []
    for x, value, name in stats:
        blocks.append(
            f'  <g>\n'
            f'    <text x="{x}" y="175" font-family="{MONO}" font-size="44" font-weight="700" fill="{TEXT}">{value}</text>\n'
            f'    <text x="{x}" y="204" font-family="{MONO}" font-size="11" letter-spacing="3" fill="{MUTED}">{name}</text>\n'
            f'    <circle cx="{x + 4}" cy="232" r="5" fill="{ACCENT}"/>'
            f'<line x1="{x + 18}" y1="232" x2="{x + 150}" y2="232" stroke="{ACCENT}" stroke-opacity="0.5" stroke-dasharray="3 6"/>\n'
            f'  </g>'
        )
    body = "\n".join(
        [
            f'  <text x="50" y="58" font-family="{MONO}" font-size="11" letter-spacing="4" fill="{ACCENT}">PROFILE SIGNAL</text>',
            f'  <text x="50" y="92" font-family="{MONO}" font-size="24" font-weight="700" fill="{TEXT}">Momentum, made visible</text>',
            f'  <line x1="50" y1="112" x2="850" y2="112" stroke="{MUTED}" stroke-opacity="0.35" stroke-dasharray="4 8"/>',
            *blocks,
            f'  <text x="870" y="262" text-anchor="end" font-family="{MONO}" font-size="10" fill="{DIM}">@{login}</text>',
        ]
    )
    label = (f"GitHub stats: {repos} repositories, {stars} stars, "
             f"{contributions} contributions, {followers} followers")
    return _card(data_uri(STILLS / "stats.jpg"), 280, body, label,
                 shade="stats", animate_image=True)


def _month_labels(cells: list[tuple[date, int, int, int, int]], x0: int,
                  step: int) -> list[tuple[int, str]]:
    """Tick a month on the first week that starts inside it.

    Columns are weeks, so the label belongs on the week whose first day moves
    into a new month; that is what GitHub's own calendar shows.
    """
    column_start: dict[int, date] = {}
    for day, _row, col, _level, _count in cells:
        if col not in column_start or day < column_start[col]:
            column_start[col] = day

    labels: list[tuple[int, str]] = []
    last_month = None
    last_col = 0
    for col in sorted(column_start):
        day = column_start[col]
        month = (day.year, day.month)
        if month == last_month:
            continue
        # Never let two ticks collide when a range opens mid-month.
        if labels and col - last_col < 2:
            last_month = month
            continue
        labels.append((x0 + col * step, MONTHS[day.month - 1]))
        last_month, last_col = month, col
    return labels


def render_heatmap(cells: list[tuple[date, int, int, int, int]]) -> str:
    x0, y0, step, size = 81, 118, 14, 11
    total = sum(cell[4] for cell in cells)
    busiest = max(cell[4] for cell in cells)

    labels = _month_labels(cells, x0, step)
    month_text = "\n".join(
        f'  <text x="{x}" y="108" font-family="{MONO}" font-size="10" fill="{DIM}">{name}</text>'
        for x, name in labels
    )

    # The most recent busiest day keeps the slow accent pulse from the original.
    pulse_day = next((cell[0] for cell in reversed(cells)
                      if cell[4] == busiest and busiest > 0), None)

    rects = []
    for day, row, col, level, count in cells:
        fill = LEVEL_FILL.get(level, LEVEL_FILL[0])
        x, y = x0 + col * step, y0 + row * step
        noun = "contribution" if count == 1 else "contributions"
        pulse = ""
        if day == pulse_day:
            pulse = ('<animate attributeName="opacity" values="1;0.45;1" dur="4s" '
                     'repeatCount="indefinite"/>')
        rects.append(
            f'  <rect x="{x}" y="{y}" width="{size}" height="{size}" rx="3" fill="{fill}">'
            f'{pulse}<title>{count} {noun} on {day.isoformat()}</title></rect>'
        )
    body = "\n".join(
        [
            f'  <text x="50" y="58" font-family="{MONO}" font-size="11" letter-spacing="4" fill="{ACCENT}">CONTRIBUTION ENERGY</text>',
            f'  <text x="50" y="90" font-family="{MONO}" font-size="24" font-weight="700" fill="{TEXT}">Every day leaves a trace</text>',
            month_text,
            *rects,
            f'  <text x="50" y="296" font-family="{MONO}" font-size="11" fill="{MUTED}">'
            f'{total} contributions in the last year &#183; brighter cells mark busier days</text>',
            f'  <g transform="translate(690 285)">',
            f'    <text x="0" y="9" font-family="{MONO}" font-size="10" fill="{DIM}">less</text>',
            f'    <rect x="30" y="0" width="11" height="11" rx="3" fill="{LEVEL_FILL[0]}"/>'
            f'<rect x="46" y="0" width="11" height="11" rx="3" fill="{LEVEL_FILL[1]}"/>'
            f'<rect x="62" y="0" width="11" height="11" rx="3" fill="{LEVEL_FILL[2]}"/>'
            f'<rect x="78" y="0" width="11" height="11" rx="3" fill="{LEVEL_FILL[3]}"/>'
            f'<rect x="94" y="0" width="11" height="11" rx="3" fill="{LEVEL_FILL[4]}"/>',
            f'    <text x="118" y="9" font-family="{MONO}" font-size="10" fill="{DIM}">more</text>',
            f'  </g>',
        ]
    )
    label = f"GitHub contribution heatmap: {total} contributions in the last year"
    return _card(data_uri(STILLS / "heatmap.jpg"), 320, body, label, shade="heatmap")


# --------------------------------------------------------------------------- #
# writing
# --------------------------------------------------------------------------- #


def write_if_changed(path: Path, text: str) -> bool:
    text = unicodedata.normalize("NFC", text)
    if path.exists() and path.read_text(encoding="utf-8") == text:
        print(f"{path.relative_to(ROOT)}: already current")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print(f"{path.relative_to(ROOT)}: updated")
    return True


def previous_total() -> int:
    """Contribution count baked into the last heatmap, used if scraping fails."""
    path = ASSETS / "heatmap.svg"
    if not path.exists():
        return 0
    match = re.search(r"(\d+)\s+contributions in the last year", path.read_text(encoding="utf-8"))
    return int(match.group(1)) if match else 0


def resolve_login() -> str:
    if len(sys.argv) > 1 and sys.argv[1].strip():
        return sys.argv[1].strip()
    if os.environ.get("GH_LOGIN"):
        return os.environ["GH_LOGIN"].strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        return repo.split("/", 1)[0]
    return DEFAULT_LOGIN


def main() -> int:
    login = resolve_login()
    token = os.environ.get("GITHUB_TOKEN") or None

    print(f"collecting data for @{login}")
    repos, stars, followers = fetch_account(login, token)
    print(f"  repositories={repos} stars={stars} followers={followers}")

    try:
        cells = fetch_contributions(login)
        contributions = sum(cell[4] for cell in cells)
        print(f"  contributions={contributions} ({len(cells)} days, "
              f"{max(cell[2] for cell in cells) + 1} weeks)")
    except RuntimeError as exc:
        cells = None
        contributions = previous_total()
        print(f"  warning: {exc}; keeping the last heatmap and count ({contributions})")

    changed = write_if_changed(
        ASSETS / "stats.svg",
        render_stats(login, repos, stars, contributions, followers),
    )
    if cells is not None:
        changed = write_if_changed(ASSETS / "heatmap.svg", render_heatmap(cells)) or changed

    print("changed" if changed else "no changes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
