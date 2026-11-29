import argparse
import base64
import io
import json
import os
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

from icons import FLAME

HERE = Path(__file__).parent
TZ = timezone(timedelta(hours=7))
FONTS = {w: HERE / "fonts" / f"inter-latin-{w}-normal.woff2" for w in (400, 700)}
_tt = {w: TTFont(p) for w, p in FONTS.items()}

THEMES = {
    "dark": dict(text="#cdd6f4", dim="#6c7086", ring="#cba6f7", icon="#f9e2af", page="#0d1117"),
    "light": dict(text="#4c4f69", dim="#8c8fa1", ring="#8839ef", icon="#df8e1d", page="#ffffff"),
}

USER_QUERY = """
query($login: String!) {
  user(login: $login) { createdAt }
}"""

CAL_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar { weeks { contributionDays { date contributionCount } } }
    }
  }
}"""


def gql(query, variables, token):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        body = json.load(r)
    if body.get("errors"):
        raise RuntimeError(body["errors"])
    return body["data"]["user"]


def fetch(login, token):
    u = gql(USER_QUERY, {"login": login}, token)
    today = datetime.now(TZ).date()
    days = {}
    for year in range(int(u["createdAt"][:4]), today.year + 1):
        start = datetime(year, 1, 1, tzinfo=timezone.utc)
        end = min(datetime(year, 12, 31, 23, 59, 59, tzinfo=timezone.utc), datetime.now(timezone.utc))
        cal = gql(CAL_QUERY, {"login": login, "from": start.isoformat(), "to": end.isoformat()}, token)
        for week in cal["contributionsCollection"]["contributionCalendar"]["weeks"]:
            for d in week["contributionDays"]:
                days[date.fromisoformat(d["date"])] = d["contributionCount"]

    return dict(days=days, today=today)


def mock():
    today = datetime.now(TZ).date()
    days, d, seed = {}, date(2024, 9, 1), 7
    while d <= today:
        seed = (seed * 1103515245 + 12345) % 2**31
        days[d] = 0 if seed % 5 == 0 else seed % 9
        d += timedelta(days=1)
    for k in range(6):
        days[today - timedelta(days=k)] = 3
    return dict(days=days, today=today)


def streaks(days, today):
    active = sorted(d for d, c in days.items() if c > 0 and d <= today)
    longest, run, best = (None, None), 0, 0
    prev = start = None
    for d in active:
        if prev and d - prev == timedelta(days=1):
            run += 1
        else:
            run, start = 1, d
        if run > best:
            best, longest = run, (start, d)
        prev = d
    cur, cur_range = 0, (None, None)
    d = today if days.get(today, 0) > 0 else today - timedelta(days=1)
    end = d
    while days.get(d, 0) > 0:
        cur += 1
        d -= timedelta(days=1)
    if cur:
        cur_range = (d + timedelta(days=1), end)
    return dict(
        total=sum(c for dd, c in days.items() if dd <= today),
        first=active[0] if active else today,
        current=cur, current_range=cur_range,
        longest=best, longest_range=longest,
    )


class Svg:
    def __init__(self, w, h, title):
        self.w, self.h, self.title = w, h, title
        self.parts, self.used = [], {k: set() for k in FONTS}

    def text(self, x, y, s, weight, size, fill, anchor="start", extra=""):
        self.used[weight].update(s)
        s = s.replace("&", "&amp;").replace("<", "&lt;")
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="SInter" font-weight="{weight}" '
                          f'font-size="{size}" fill="{fill}" text-anchor="{anchor}" {extra}>{s}</text>')

    def add(self, s):
        self.parts.append(s)

    def render(self):
        css = []
        for w, chars in self.used.items():
            if not chars:
                continue
            f = TTFont(FONTS[w])
            opts = subset.Options()
            opts.flavor = "woff2"
            sub = subset.Subsetter(opts)
            sub.populate(text="".join(chars) + " ")
            sub.subset(f)
            buf = io.BytesIO()
            f.flavor = "woff2"
            f.save(buf)
            css.append(f"@font-face{{font-family:SInter;font-weight:{w};"
                       f"src:url(data:font/woff2;base64,{base64.b64encode(buf.getvalue()).decode()})}}")
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{self.title}"><title>{self.title}</title>'
                f'<style>{"".join(css)}</style>{"".join(self.parts)}</svg>')


def fmt_range(a, b, today):
    if not a:
        return "—"
    f = lambda d: d.strftime("%b %-d") + ("" if d.year == today.year else d.strftime(", %Y"))
    return f(a) if a == b else f"{f(a)} - {f(b)}"


def streak_card(s_info, today, mode):
    t = THEMES[mode]
    s = Svg(1000, 250, f"Total contributions {s_info['total']:,}, current streak {s_info['current']} days, "
                       f"longest streak {s_info['longest']} days")
    cols = [167, 500, 833]
    for x in (333, 667):
        s.add(f'<line x1="{x}" x2="{x}" y1="20" y2="230" stroke="{t["ring"]}" stroke-width="1.5"/>')

    s.text(cols[0], 112, f"{s_info['total']:,}", 700, 44, t["text"], anchor="middle")
    s.text(cols[0], 160, "Total Contributions", 400, 19, t["text"], anchor="middle")
    s.text(cols[0], 200, f"{s_info['first'].strftime('%b %-d, %Y')} - Present", 400, 15.5, t["dim"], anchor="middle")

    cx, cy, r = cols[1], 92, 60
    s.add(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{t["ring"]}" stroke-width="6"/>')
    s.add(f'<g transform="translate({cx - 14} {cy - r - 18}) scale(1.75)">'
          f'<circle cx="8" cy="9" r="10" fill="{t["page"]}"/></g>')
    s.add(f'<g transform="translate({cx - 13} {cy - r - 17}) scale(1.625)" fill="{t["icon"]}">{FLAME}</g>')
    s.text(cx, cy + 15, str(s_info["current"]), 700, 44, t["text"], anchor="middle")
    s.text(cx, cy + r + 42, "Current Streak", 700, 19, t["ring"], anchor="middle")
    s.text(cx, cy + r + 78, fmt_range(*s_info["current_range"], today), 400, 15.5, t["dim"], anchor="middle")

    s.text(cols[2], 112, str(s_info["longest"]), 700, 44, t["text"], anchor="middle")
    s.text(cols[2], 160, "Longest Streak", 400, 19, t["text"], anchor="middle")
    s.text(cols[2], 200, fmt_range(*s_info["longest_range"], today), 400, 15.5, t["dim"], anchor="middle")
    return s.render()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--out", default=str(HERE.parent.parent / "assets" / "stats"))
    args = ap.parse_args()

    data = mock() if args.mock else fetch(os.environ.get("GH_LOGIN", "OverCatX"), os.environ["GITHUB_TOKEN"])
    s_info = streaks(data["days"], data["today"])
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for mode in THEMES:
        (out / f"streak-{mode}.svg").write_text(streak_card(s_info, data["today"], mode))


if __name__ == "__main__":
    main()
