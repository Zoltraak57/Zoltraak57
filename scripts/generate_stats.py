#!/usr/bin/env python3
"""Generate the red GitHub statistics panel for the profile README."""

from __future__ import annotations

import html
import json
import math
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

API_URL = "https://api.github.com/graphql"
ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "assets" / "stats-card.svg"
MAX_LANGUAGES = 5

USER_QUERY = """
query($login: String!) {
  user(login: $login) {
    followers { totalCount }
    repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name }
          }
        }
      }
    }
  }
}
"""

CONTRIBUTIONS_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""

ICONS = {
    "stars": "M8 .25a.75.75 0 0 1 .673.418l1.882 3.815 4.21.612a.75.75 0 0 1 .416 1.279l-3.046 2.97.719 4.192a.75.75 0 0 1-1.088.791L8 12.347l-3.766 1.98a.75.75 0 0 1-1.088-.79l.72-4.194L.818 6.374a.75.75 0 0 1 .416-1.28l4.21-.611L7.327.668A.75.75 0 0 1 8 .25Z",
    "repos": "M2 2.5A2.5 2.5 0 0 1 4.5 0h8.75a.75.75 0 0 1 .75.75v12.5a.75.75 0 0 1-.75.75h-2.5a.75.75 0 0 1 0-1.5h1.75v-2h-8a1 1 0 0 0-.714 1.7.75.75 0 1 1-1.072 1.05A2.495 2.495 0 0 1 2 11.5Zm10.5-1h-8a1 1 0 0 0-1 1v6.708A2.486 2.486 0 0 1 4.5 9h8ZM5 12.25a.25.25 0 0 1 .25-.25h3.5a.25.25 0 0 1 .25.25v3.25a.25.25 0 0 1-.4.2l-1.45-1.087a.249.249 0 0 0-.3 0L5.4 15.7a.25.25 0 0 1-.4-.2Z",
    "followers": "M5.5 3.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5ZM2 12.25A2.25 2.25 0 0 1 4.25 10h2.5A2.25 2.25 0 0 1 9 12.25v.5a.75.75 0 0 1-1.5 0v-.5a.75.75 0 0 0-.75-.75h-2.5a.75.75 0 0 0-.75.75v.5a.75.75 0 0 1-1.5 0v-.5Zm8.5-9a2 2 0 1 0 0 4 2 2 0 0 0 0-4Zm-1.75 8.25A2.25 2.25 0 0 1 11 9.25h1.25A2.25 2.25 0 0 1 14.5 11.5v.25a.75.75 0 0 1-1.5 0v-.25a.75.75 0 0 0-.75-.75H11a.75.75 0 0 0-.75.75v.25a.75.75 0 0 1-1.5 0v-.25Z",
    "contributions": "M9.504.43a.75.75 0 0 1 .55.75v3.07h2.446a.75.75 0 0 1 .56 1.25l-7.5 8.5a.75.75 0 0 1-1.31-.5V9.75H2.25a.75.75 0 0 1-.56-1.25l7.5-8.5a.75.75 0 0 1 .314-.204Z",
}


def request_json(token: str, query: str, login: str) -> dict:
    payload = json.dumps({"query": query, "variables": {"login": login}}).encode()
    request = urllib.request.Request(
        API_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "Zoltraak57-profile-stats",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {exc.read().decode(errors='replace')}") from exc
    if body.get("errors"):
        raise RuntimeError(f"GitHub GraphQL error: {body['errors']}")
    return body["data"]


def fetch_contributions_from_html(login: str) -> tuple[int, list[tuple[str, int]]]:
    url = f"https://github.com/users/{login}/contributions"
    request = urllib.request.Request(url, headers={"User-Agent": "Zoltraak57-profile-stats"})
    with urllib.request.urlopen(request, timeout=30) as response:
        page = response.read().decode("utf-8", errors="replace")
    match = re.search(
        r'id="js-contribution-activity-description"[^>]*>(.*?)</h2>',
        page,
        flags=re.DOTALL,
    )
    if not match:
        raise RuntimeError("Could not find the contribution total on the public profile page")
    text = re.sub(r"<[^>]+>", " ", match.group(1))
    number = re.search(r"[0-9][0-9,]*", text)
    if not number:
        raise RuntimeError("Could not parse the contribution total")
    total = int(number.group(0).replace(",", ""))

    tooltip_counts: dict[str, int] = {}
    for tooltip_id, tooltip_text in re.findall(
        r'<tool-tip[^>]*\bfor="([^"]+)"[^>]*>([^<]*)</tool-tip>', page
    ):
        count_match = re.search(r"([0-9][0-9,]*)\s+contributions?", tooltip_text)
        tooltip_counts[tooltip_id] = (
            int(count_match.group(1).replace(",", "")) if count_match else 0
        )

    days: list[tuple[str, int]] = []
    for tag in re.findall(r"<td\b[^>]*>", page):
        date_match = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', tag)
        id_match = re.search(r'id="([^"]+)"', tag)
        if date_match and id_match:
            days.append((date_match.group(1), tooltip_counts.get(id_match.group(1), 0)))
    if not days:
        raise RuntimeError("Could not find contribution calendar days on the public profile page")
    return total, days


def calculate_streaks(days: list[tuple[str, int]]) -> tuple[int, int]:
    ordered = sorted((date.fromisoformat(day), count) for day, count in days)
    if not ordered:
        return 0, 0

    by_date = dict(ordered)
    longest = 0
    run = 0
    previous: date | None = None
    for day, count in ordered:
        if count > 0:
            run = run + 1 if previous is not None and (day - previous).days == 1 else 1
            longest = max(longest, run)
        else:
            run = 0
        previous = day

    cursor = ordered[-1][0]
    if by_date.get(cursor, 0) == 0:
        cursor -= timedelta(days=1)
    current = 0
    while by_date.get(cursor, 0) > 0:
        current += 1
        cursor -= timedelta(days=1)
    return current, longest


def round_percentages(sizes: list[int]) -> list[int]:
    total = sum(sizes)
    if total == 0:
        return [0 for _ in sizes]
    raw = [size / total * 100 for size in sizes]
    rounded = [math.floor(value) for value in raw]
    missing = 100 - sum(rounded)
    order = sorted(range(len(raw)), key=lambda index: raw[index] - rounded[index], reverse=True)
    for index in order[:missing]:
        rounded[index] += 1
    return rounded


def render_svg(login: str, stats: dict, languages: list[tuple[str, int]]) -> str:
    percentages = round_percentages([size for _, size in languages])
    total_language_size = sum(size for _, size in languages)
    if not languages:
        languages = [("Other", 0)]
        percentages = [0]
        total_language_size = 0

    height = 380 + (len(languages) - 1) * 42
    esc = lambda value: html.escape(str(value), quote=True)

    stat_items = [
        ("stars", f"{stats['stars']:,}", "STARS"),
        ("repos", f"{stats['repos']:,}", "REPOS"),
        ("followers", f"{stats['followers']:,}", "FOLLOWERS"),
        ("contributions", f"{stats['contributions']:,}", "CONTRIBUTIONS"),
    ]
    centers = [110, 330, 550, 770]
    desc = (
        f"{login} GitHub statistics: {stats['stars']} stars, {stats['repos']} repositories, "
        f"{stats['followers']} followers, {stats['contributions']} contributions in the last year, "
        f"{stats['current_streak']} day current streak, {stats['longest_streak']} day longest streak. "
        "Top languages: "
        + ", ".join(f"{name} {percent}%" for (name, _), percent in zip(languages, percentages))
        + "."
    )

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="880" height="{height}" '
        f'viewBox="0 0 880 {height}" role="img" aria-labelledby="stats-title stats-desc">',
        f'  <title id="stats-title">GitHub statistics for {esc(login)}</title>',
        f'  <desc id="stats-desc">{esc(desc)}</desc>',
        "  <style>",
        '    text { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }',
        "    .number { font-size: 42px; font-weight: 700; fill: #ffffff; letter-spacing: -1.5px; font-variant-numeric: tabular-nums; }",
        "    .caption { font-size: 11px; font-weight: 600; fill: #fecaca; letter-spacing: 2.5px; }",
        "    .section { font-size: 11px; font-weight: 600; fill: #fecaca; letter-spacing: 2.2px; }",
        "    .lang { font-size: 14px; font-weight: 500; fill: #ffffff; }",
        "    .percent { font-size: 13px; font-weight: 500; fill: #fecaca; }",
        "    .unit { font-size: 14px; font-weight: 600; fill: #fecaca; letter-spacing: 0; }",
        "    .icon { fill: #fecaca; }",
        "  </style>",
        f'  <rect x="1" y="1" width="878" height="{height - 2}" rx="18" fill="#991b1b" stroke="#b91c1c" stroke-width="1.5"/>',
    ]

    for (icon, value, caption), center in zip(stat_items, centers):
        lines.extend(
            [
                f'  <g transform="translate({center - 12} 42) scale(1.5)" class="icon" aria-hidden="true">',
                f'    <path d="{ICONS[icon]}"/>',
                "  </g>",
                f'  <text x="{center}" y="108" text-anchor="middle" class="number">{value}</text>',
                f'  <text x="{center}" y="134" text-anchor="middle" class="caption">{caption}</text>',
            ]
        )

    lines.extend(
        [
            '  <line x1="40" y1="160" x2="840" y2="160" stroke="#7f1d1d" stroke-width="1"/>',
            '  <text x="440" y="190" text-anchor="middle" class="section">CONTRIBUTION STREAK</text>',
            '  <line x1="440" y1="202" x2="440" y2="264" stroke="#7f1d1d" stroke-width="1"/>',
            f'  <text x="220" y="238" text-anchor="middle" class="number">{stats["current_streak"]}<tspan class="unit" dx="4">days</tspan></text>',
            '  <text x="220" y="262" text-anchor="middle" class="caption">CURRENT STREAK</text>',
            f'  <text x="660" y="238" text-anchor="middle" class="number">{stats["longest_streak"]}<tspan class="unit" dx="4">days</tspan></text>',
            '  <text x="660" y="262" text-anchor="middle" class="caption">LONGEST STREAK</text>',
            '  <line x1="40" y1="286" x2="840" y2="286" stroke="#7f1d1d" stroke-width="1"/>',
            '  <text x="42" y="316" class="section">LANGUAGES</text>',
        ]
    )

    bar_x = 184
    bar_width = 600
    for index, ((name, size), percent) in enumerate(zip(languages, percentages)):
        center_y = 348 + index * 42
        share = size / total_language_size if total_language_size else 0
        fill_width = min(bar_width, max(0.0, share * bar_width))
        if percent > 0 and fill_width < 3:
            fill_width = 3
        lines.extend(
            [
                f'  <text x="42" y="{center_y + 5}" class="lang">{esc(name)}</text>',
                f'  <rect x="{bar_x}" y="{center_y - 6}" width="{bar_width}" height="12" rx="6" fill="#5f1010"/>',
                f'  <rect x="{bar_x}" y="{center_y - 6}" width="{fill_width:.1f}" height="12" rx="6" fill="#ffffff"/>',
                f'  <text x="842" y="{center_y + 5}" text-anchor="end" class="percent">{percent}%</text>',
            ]
        )

    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main() -> int:
    login = os.environ.get("GITHUB_LOGIN") or (sys.argv[1] if len(sys.argv) > 1 else "Zoltraak57")
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("GITHUB_TOKEN or GH_TOKEN is required", file=sys.stderr)
        return 1

    user_data = request_json(token, USER_QUERY, login)
    user = user_data.get("user")
    if not user:
        print(f"GitHub user not found: {login}", file=sys.stderr)
        return 1

    repositories = user["repositories"]
    stats = {
        "stars": sum(repo["stargazerCount"] for repo in repositories["nodes"]),
        "repos": repositories["totalCount"],
        "followers": user["followers"]["totalCount"],
        "contributions": 0,
    }

    days: list[tuple[str, int]] = []
    try:
        contribution_data = request_json(token, CONTRIBUTIONS_QUERY, login)
        calendar = contribution_data["user"]["contributionsCollection"]["contributionCalendar"]
        stats["contributions"] = calendar["totalContributions"]
        days = [
            (day["date"], day["contributionCount"])
            for week in calendar["weeks"]
            for day in week["contributionDays"]
        ]
        if not days:
            raise RuntimeError("Contribution calendar returned no days")
    except (KeyError, TypeError, RuntimeError) as exc:
        print(f"GraphQL contributions failed ({exc}); using public profile page", file=sys.stderr)
        stats["contributions"], days = fetch_contributions_from_html(login)
    stats["current_streak"], stats["longest_streak"] = calculate_streaks(days)

    language_sizes: dict[str, int] = {}
    for repo in repositories["nodes"]:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            language_sizes[name] = language_sizes.get(name, 0) + edge["size"]

    languages = sorted(language_sizes.items(), key=lambda item: (-item[1], item[0]))[:MAX_LANGUAGES]
    svg = render_svg(login, stats, languages)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    if OUTPUT.exists() and OUTPUT.read_text(encoding="utf-8") == svg:
        print(f"{OUTPUT} is already up to date")
        return 0
    OUTPUT.write_text(svg, encoding="utf-8")
    print(f"Wrote {OUTPUT} ({stats['stars']} stars, {stats['repos']} repos, "
          f"{stats['followers']} followers, {stats['contributions']} contributions, "
          f"{stats['current_streak']} day current streak, {stats['longest_streak']} day longest streak)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
