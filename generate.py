#!/usr/bin/env python3
"""Rebuilds stats.svg and heatmap.svg from live GitHub data. Standard library only."""
import base64, json, os, re, sys, urllib.request

USER = os.environ.get("PROFILE_USER") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "laurencechua"
TOKEN = os.environ.get("GITHUB_TOKEN")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
F = "font-family=\"'JetBrains Mono','Fira Code',Consolas,monospace\""


def get(url, accept=None):
    headers = {"User-Agent": "profile-readme-updater"}
    if accept:
        headers["Accept"] = accept
    if TOKEN and url.startswith("https://api.github.com"):
        headers["Authorization"] = f"Bearer {TOKEN}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return r.read().decode("utf-8")


def fetch_numbers():
    user = json.loads(get(f"https://api.github.com/users/{USER}"))
    stars, page = 0, 1
    while True:
        repos = json.loads(get(f"https://api.github.com/users/{USER}/repos?per_page=100&page={page}"))
        stars += sum(r.get("stargazers_count", 0) for r in repos)
        if len(repos) < 100:
            break
        page += 1
    return user["public_repos"], stars, user["followers"]


def fetch_contributions():
    html = get(f"https://github.com/users/{USER}/contributions")
    cells = re.findall(r'data-date="([\d-]+)" id="contribution-day-component-(\d)-(\d+)"[^>]*data-level="(\d)"', html)
    tips = re.findall(r"<tool-tip[^>]*>([^<]*)</tool-tip>", html)
    if not cells or len(cells) != len(tips):
        raise RuntimeError("Could not parse the contribution calendar")
    data = []
    for (d, r, c, l), t in zip(cells, tips):
        n = re.match(r"(\d+)", t)
        data.append((d, int(r), int(c), int(l), int(n.group(1)) if n else 0))
    return data


def img_b64(name):
    with open(os.path.join(ROOT, "assets", name), "rb") as f:
        return base64.b64encode(f.read()).decode()


def build_stats(repos, stars, contribs, followers):
    W, H = 900, 280
    items = [(repos, "REPOSITORIES"), (stars, "STARS"), (contribs, "CONTRIBUTIONS"), (followers, "FOLLOWERS")]
    cols = ""
    for i, (v, label) in enumerate(items):
        x = 50 + i * 205
        b = 0.6 + i * 0.25
        cols += f'''
  <g opacity="0"><animate attributeName="opacity" from="0" to="1" dur="0.7s" begin="{b}s" fill="freeze"/>
    <text x="{x}" y="175" {F} font-size="44" font-weight="700" fill="#e8ecf8">{v}</text>
    <text x="{x}" y="204" {F} font-size="11" letter-spacing="3" fill="#8fa0c8">{label}</text>
    <circle cx="{x+4}" cy="232" r="5" fill="#ff3b4e"/><line x1="{x+18}" y1="232" x2="{x+150}" y2="232" stroke="#ff3b4e" stroke-opacity="0.5" stroke-dasharray="3 6"/>
  </g>'''
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="GitHub stats: {repos} repositories, {stars} stars, {contribs} contributions, {followers} followers">
  <defs>
    <clipPath id="card"><rect x="1" y="1" width="{W-2}" height="{H-2}" rx="16"/></clipPath>
    <linearGradient id="shade" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#0b0f1a" stop-opacity="0.93"/>
      <stop offset="0.55" stop-color="#0b0f1a" stop-opacity="0.78"/>
      <stop offset="1" stop-color="#150d1a" stop-opacity="0.55"/>
    </linearGradient>
  </defs>
  <g clip-path="url(#card)">
    <rect width="{W}" height="{H}" fill="#0b0f1a"/>
    <image href="data:image/jpeg;base64,{img_b64("still-stats.jpg")}" x="0" y="0" width="{W}" height="{H}" preserveAspectRatio="xMidYMid slice">
      <animate attributeName="opacity" values="0.85;1;0.85" dur="8s" repeatCount="indefinite"/>
    </image>
    <rect width="{W}" height="{H}" fill="url(#shade)"/>
    <rect x="0" y="0" width="{W}" height="3" fill="#ff3b4e" opacity="0.8"/>
  </g>
  <rect x="1" y="1" width="{W-2}" height="{H-2}" rx="16" fill="none" stroke="#1d2744" stroke-width="2"/>
  <text x="50" y="58" {F} font-size="11" letter-spacing="4" fill="#ff3b4e">PROFILE SIGNAL</text>
  <text x="50" y="92" {F} font-size="24" font-weight="700" fill="#e8ecf8">Momentum, made visible</text>
  <line x1="50" y1="112" x2="{W-50}" y2="112" stroke="#8fa0c8" stroke-opacity="0.35" stroke-dasharray="4 8"/>{cols}
  <text x="{W-30}" y="{H-18}" text-anchor="end" {F} font-size="10" fill="#5b6785">@{USER}</text>
</svg>'''


def build_heatmap(data):
    W, H = 900, 320
    total = sum(x[4] for x in data)
    weeks = max(x[2] for x in data) + 1
    pitch, cell, y0 = 14, 11, 118
    x0 = (W - weeks * pitch) // 2 + 2
    colors = ["#1a2140", "#34437f", "#5a6fd0", "#9fb3ff", "#ff3b4e"]
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    rects, labels, last, k = "", "", None, 0
    for d, r, c, l, n in data:
        x, y = x0 + c * pitch, y0 + r * pitch
        tw = ""
        if l >= 3:
            tw = f'<animate attributeName="opacity" values="1;0.45;1" dur="{3+(k%4)}s" begin="{(k%7)*0.6:.1f}s" repeatCount="indefinite"/>'
            k += 1
        rects += f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="3" fill="{colors[l]}">{tw}<title>{n} contributions on {d}</title></rect>\n    '
        if r == 0:
            m = int(d[5:7])
            if m != last:
                labels += f'<text x="{x}" y="{y0-10}" {F} font-size="10" fill="#5b6785">{months[m-1]}</text>\n    '
                last = m
    legend = "".join(f'<rect x="{30+i*16}" y="0" width="11" height="11" rx="3" fill="{c}"/>' for i, c in enumerate(colors))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="GitHub contribution heatmap: {total} contributions in the last year">
  <defs>
    <clipPath id="card"><rect x="1" y="1" width="{W-2}" height="{H-2}" rx="16"/></clipPath>
    <linearGradient id="shade" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#0b0f1a" stop-opacity="0.8"/>
      <stop offset="1" stop-color="#0b0f1a" stop-opacity="0.9"/>
    </linearGradient>
  </defs>
  <g clip-path="url(#card)">
    <rect width="{W}" height="{H}" fill="#0b0f1a"/>
    <image href="data:image/jpeg;base64,{img_b64("still-heatmap.jpg")}" x="0" y="0" width="{W}" height="{H}" preserveAspectRatio="xMidYMid slice" opacity="0.9"/>
    <rect width="{W}" height="{H}" fill="url(#shade)"/>
    <rect x="0" y="0" width="{W}" height="3" fill="#ff3b4e" opacity="0.8"/>
  </g>
  <rect x="1" y="1" width="{W-2}" height="{H-2}" rx="16" fill="none" stroke="#1d2744" stroke-width="2"/>
  <text x="50" y="58" {F} font-size="11" letter-spacing="4" fill="#ff3b4e">CONTRIBUTION ENERGY</text>
  <text x="50" y="90" {F} font-size="24" font-weight="700" fill="#e8ecf8">Every day leaves a trace</text>
  <g>
    {labels}{rects}</g>
  <text x="50" y="{H-24}" {F} font-size="11" fill="#8fa0c8">{total} contributions in the last year · brighter cells mark busier days</text>
  <g transform="translate({W-210} {H-35})">
    <text x="0" y="9" {F} font-size="10" fill="#5b6785">less</text>
    {legend}
    <text x="118" y="9" {F} font-size="10" fill="#5b6785">more</text>
  </g>
</svg>'''


def main():
    try:
        repos, stars, followers = fetch_numbers()
        data = fetch_contributions()
    except Exception as e:  # leave the existing SVGs untouched on any failure
        print(f"Fetch failed, keeping old files: {e}", file=sys.stderr)
        sys.exit(1)
    total = sum(x[4] for x in data)
    with open(os.path.join(ROOT, "stats.svg"), "w", encoding="utf-8") as f:
        f.write(build_stats(repos, stars, total, followers))
    with open(os.path.join(ROOT, "heatmap.svg"), "w", encoding="utf-8") as f:
        f.write(build_heatmap(data))
    print(f"repos={repos} stars={stars} contributions={total} followers={followers}")


if __name__ == "__main__":
    main()
