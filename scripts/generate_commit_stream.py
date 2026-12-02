#!/usr/bin/env python3
"""Generate a dark & soft-pink GitHub commit stream SVG for alzahraramadhani."""

from __future__ import annotations

import json
import math
import os
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

USERNAME = os.environ.get("GITHUB_USERNAME", "alzahraramadhani")
DAYS_WINDOW = 30
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "assets" / "commit-stream.svg"

WIDTH = 860
HEIGHT = 280
PLOT_LEFT = 64.0
PLOT_RIGHT = 824.0
PLOT_TOP = 58.0
PLOT_BOTTOM = 224.0


def fetch_via_graphql(username: str, start_date: date, end_date: date, token: str) -> Dict[str, int]:
    """Fetch daily contribution counts via GitHub GraphQL API."""
    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          contributionCalendar {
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
    payload = json.dumps(
        {
            "query": query,
            "variables": {
                "login": username,
                "from": f"{start_date.isoformat()}T00:00:00Z",
                "to": f"{end_date.isoformat()}T23:59:59Z",
            },
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "commit-stream-generator",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    if "errors" in data:
        raise RuntimeError(f"GraphQL error: {data['errors']}")

    user_data = (data.get("data") or {}).get("user")
    if not user_data:
        raise RuntimeError(f"User '{username}' not found in GraphQL response")

    counts: Dict[str, int] = {}
    weeks = user_data["contributionsCollection"]["contributionCalendar"]["weeks"]
    for week in weeks:
        for day in week.get("contributionDays", []):
            counts[day["date"]] = int(day["contributionCount"])
    return counts


def fetch_via_public_api(username: str) -> Dict[str, int]:
    """Fallback to public GitHub contributions JSON API when no token is available."""
    url = f"https://github-contributions-api.jogruber.de/v4/{username}?y=last"
    req = urllib.request.Request(url, headers={"User-Agent": "commit-stream-generator"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    counts: Dict[str, int] = {}
    for entry in data.get("contributions", []):
        counts[entry["date"]] = int(entry["count"])
    return counts


def get_daily_series(username: str, days: int = DAYS_WINDOW) -> List[Tuple[date, int]]:
    """Return an ordered list of (date, count) for the last `days` days ending today (UTC)."""
    end_date = datetime.now(timezone.utc).date()
    start_date = end_date - timedelta(days=days - 1)

    counts: Dict[str, int] | None = None
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        try:
            counts = fetch_via_graphql(username, start_date, end_date, token)
        except Exception as exc:
            print(f"[warn] GraphQL fetch failed ({exc}); falling back to public API", file=sys.stderr)

    if counts is None:
        counts = fetch_via_public_api(username)

    series: List[Tuple[date, int]] = []
    for offset in range(days):
        d = start_date + timedelta(days=offset)
        series.append((d, counts.get(d.isoformat(), 0)))
    return series


def nice_y_axis(max_count: int) -> Tuple[int, List[int]]:
    """Compute a clean integer Y-axis ceiling and tick list."""
    target = max(4, max_count)
    raw_step = max(1, math.ceil(target / 4))
    # Snap step to nice numbers (1, 2, 3, 4, 5, 10, ...)
    if raw_step <= 5:
        step = raw_step
    else:
        magnitude = 10 ** int(math.floor(math.log10(raw_step)))
        for mult in (1, 2, 5, 10):
            if mult * magnitude >= raw_step:
                step = mult * magnitude
                break
        else:
            step = raw_step

    y_max = step * 4
    while y_max < max_count:
        y_max += step
    ticks = list(range(0, y_max + 1, step))
    return y_max, ticks


def build_smooth_path(points: List[Tuple[float, float]]) -> str:
    """Build a smooth cubic Bezier SVG path with control points clamped inside the plot area."""
    if not points:
        return ""
    if len(points) == 1:
        return f"M {points[0][0]:.2f} {points[0][1]:.2f}"

    parts = [f"M {points[0][0]:.2f} {points[0][1]:.2f}"]
    n = len(points)
    tension = 6.0

    for i in range(n - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1 = points[i]
        p2 = points[i + 1]
        p3 = points[i + 2] if i + 2 < n else points[i + 1]

        c1x = p1[0] + (p2[0] - p0[0]) / tension
        c1y = p1[1] + (p2[1] - p0[1]) / tension
        c2x = p2[0] - (p3[0] - p1[0]) / tension
        c2y = p2[1] - (p3[1] - p1[1]) / tension

        # Clamp Y control points strictly so curves never overshoot below y=0 or above plot top.
        c1y = max(PLOT_TOP, min(PLOT_BOTTOM, c1y))
        c2y = max(PLOT_TOP, min(PLOT_BOTTOM, c2y))

        parts.append(
            f"C {c1x:.2f} {c1y:.2f}, {c2x:.2f} {c2y:.2f}, {p2[0]:.2f} {p2[1]:.2f}"
        )
    return " ".join(parts)


def render_svg(series: List[Tuple[date, int]]) -> str:
    """Render the commit stream chart SVG."""
    counts = [c for _, c in series]
    total_contribs = sum(counts)
    max_count = max(counts) if counts else 0
    y_max, y_ticks = nice_y_axis(max_count)

    plot_w = PLOT_RIGHT - PLOT_LEFT
    plot_h = PLOT_BOTTOM - PLOT_TOP
    n = len(series)

    coords: List[Tuple[float, float, date, int]] = []
    for idx, (d, c) in enumerate(series):
        x = PLOT_LEFT + (idx / max(1, n - 1)) * plot_w
        y = PLOT_BOTTOM - (c / max(1, y_max)) * plot_h
        coords.append((x, y, d, c))

    pts = [(x, y) for x, y, _, _ in coords]
    line_path = build_smooth_path(pts)
    area_path = (
        f"{line_path} L {pts[-1][0]:.2f} {PLOT_BOTTOM:.2f} L {pts[0][0]:.2f} {PLOT_BOTTOM:.2f} Z"
        if pts
        else ""
    )

    font_stack = "'Space Mono', ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"

    grid_lines: List[str] = []
    for tick in y_ticks:
        ty = PLOT_BOTTOM - (tick / max(1, y_max)) * plot_h
        dash = "" if tick == 0 else ' stroke-dasharray="3,4"'
        stroke_col = "#3f3f46" if tick == 0 else "#27272a"
        grid_lines.append(
            f'  <line x1="{PLOT_LEFT:.1f}" y1="{ty:.2f}" x2="{PLOT_RIGHT:.1f}" y2="{ty:.2f}" '
            f'stroke="{stroke_col}" stroke-width="1"{dash} />'
        )
        grid_lines.append(
            f'  <text x="{PLOT_LEFT - 12:.1f}" y="{ty + 4:.2f}" text-anchor="end" '
            f'fill="#FFB3DE" fill-opacity="0.82" font-family="{font_stack}" font-size="11">{tick}</text>'
        )

    # X-axis labels every 5 days plus the final day if spaced out enough
    x_indices = list(range(0, n, 5))
    if (n - 1) - x_indices[-1] >= 3:
        x_indices.append(n - 1)
    elif x_indices[-1] != n - 1:
        x_indices[-1] = n - 1

    x_labels: List[str] = []
    for idx in x_indices:
        x, _, d, _ = coords[idx]
        label = d.strftime("%b %d")
        anchor = "middle"
        if idx == 0:
            anchor = "start"
        elif idx == n - 1:
            anchor = "end"
        x_labels.append(
            f'  <text x="{x:.2f}" y="{PLOT_BOTTOM + 22:.1f}" text-anchor="{anchor}" '
            f'fill="#FFB3DE" fill-opacity="0.82" font-family="{font_stack}" font-size="10.5">{label}</text>'
        )

    dots: List[str] = []
    for x, y, d, c in coords:
        dots.append(
            f'  <circle cx="{x:.2f}" cy="{y:.2f}" r="3.6" fill="#FF2E97" stroke="#000000" stroke-width="1.2">'
            f"<title>{d.isoformat()}: {c} contributions</title></circle>"
        )

    svg_parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="commit stream for {USERNAME}">',
        "  <defs>",
        '    <linearGradient id="areaGrad" x1="0" y1="0" x2="0" y2="1">',
        '      <stop offset="0%" stop-color="#00F0FF" stop-opacity="0.24" />',
        '      <stop offset="100%" stop-color="#000000" stop-opacity="0.02" />',
        "    </linearGradient>",
        '    <filter id="cyanGlow" x="-10%" y="-20%" width="120%" height="140%">',
        '      <feGaussianBlur stdDeviation="2.2" result="blur" />',
        "      <feMerge>",
        '        <feMergeNode in="blur" />',
        '        <feMergeNode in="SourceGraphic" />',
        "      </feMerge>",
        "    </filter>",
        "  </defs>",
        f'  <rect x="1" y="1" width="{WIDTH - 2}" height="{HEIGHT - 2}" rx="16" fill="#000000" stroke="#FFB3DE" stroke-width="1.5" />',
        f'  <text x="{WIDTH / 2:.1f}" y="34" text-anchor="middle" fill="#FFB3DE" font-family="{font_stack}" font-size="16" font-weight="700" letter-spacing="0.5">commit stream</text>',
        *grid_lines,
        *x_labels,
        f'  <path d="{area_path}" fill="url(#areaGrad)" />',
        f'  <path d="{line_path}" fill="none" stroke="#00F0FF" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" filter="url(#cyanGlow)" />',
        *dots,
        f'  <text x="{PLOT_RIGHT:.1f}" y="{HEIGHT - 12}" text-anchor="end" fill="#FFB3DE" fill-opacity="0.6" font-family="{font_stack}" font-size="10">last {DAYS_WINDOW} days · {total_contribs} contributions</text>',
        "</svg>",
        "",
    ]
    return "\n".join(svg_parts)


def main() -> int:
    series = get_daily_series(USERNAME, DAYS_WINDOW)
    svg_content = render_svg(series)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(svg_content, encoding="utf-8")
    total = sum(c for _, c in series)
    print(f"Generated {OUTPUT_PATH} ({len(svg_content)} bytes, {total} contributions over {len(series)} days)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
