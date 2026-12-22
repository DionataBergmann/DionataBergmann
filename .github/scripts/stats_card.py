"""Gera os cards de estatísticas do perfil (stats-dark.svg e stats-light.svg).

Roda no GitHub Actions com o secret METRICS_TOKEN. Sem dependências externas.
Para testar o desenho localmente: python stats_card.py --mock
"""
import datetime as dt
import json
import os
import sys
import urllib.request
from xml.sax.saxutils import escape

USER = os.environ.get("GH_USER", "DionataBergmann")
EXCLUDE_LANGS = {s.strip().lower() for s in os.environ.get("EXCLUDE_LANGS", "").split(",") if s.strip()}
API = "https://api.github.com/graphql"


def gql(query, variables):
    token = os.environ["METRICS_TOKEN"]
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        body = json.load(r)
    if body.get("errors"):
        raise SystemExit(f"GraphQL error: {body['errors']}")
    return body["data"]


MAIN_Q = """
query($login: String!) {
  user(login: $login) {
    name
    createdAt
    pullRequests { totalCount }
    repositories(ownerAffiliations: OWNER, isFork: false, first: 100) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""

YEAR_Q = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      restrictedContributionsCount
    }
  }
}
"""


def fetch():
    u = gql(MAIN_Q, {"login": USER})["user"]
    created = dt.datetime.fromisoformat(u["createdAt"].replace("Z", "+00:00"))
    now = dt.datetime.now(dt.timezone.utc)
    commits = 0
    for year in range(created.year, now.year + 1):
        start = max(created, dt.datetime(year, 1, 1, tzinfo=dt.timezone.utc))
        end = min(now, dt.datetime(year, 12, 31, 23, 59, 59, tzinfo=dt.timezone.utc))
        c = gql(YEAR_Q, {"login": USER, "from": start.isoformat(), "to": end.isoformat()})
        cc = c["user"]["contributionsCollection"]
        commits += cc["totalCommitContributions"] + cc["restrictedContributionsCount"]

    langs = {}
    stars = 0
    for repo in u["repositories"]["nodes"]:
        stars += repo["stargazerCount"]
        for e in repo["languages"]["edges"]:
            name = e["node"]["name"]
            if name.lower() in EXCLUDE_LANGS:
                continue
            color = e["node"]["color"] or "#8b949e"
            prev = langs.get(name, (0, color))
            langs[name] = (prev[0] + e["size"], color)

    cal = u["contributionsCollection"]["contributionCalendar"]
    days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    return {
        "name": u["name"] or USER,
        "commits": commits,
        "prs": u["pullRequests"]["totalCount"],
        "repos": u["repositories"]["totalCount"],
        "stars": stars,
        "year_total": cal["totalContributions"],
        "weeks": [[d["contributionCount"] for d in w["contributionDays"]] for w in cal["weeks"]],
        "first_weekday": dt.date.fromisoformat(days[0]["date"]).isoweekday() % 7 if days else 0,
        "days": [d["contributionCount"] for d in days],
        "langs": sorted(langs.items(), key=lambda kv: -kv[1][0]),
    }


def streaks(days):
    longest = cur = 0
    for c in days:
        cur = cur + 1 if c > 0 else 0
        longest = max(longest, cur)
    current = 0
    for c in reversed(days):
        if c > 0:
            current += 1
        elif current == 0:
            continue  # hoje ainda sem commit não zera a sequência
        else:
            break
    return current, longest


THEMES = {
    "dark": dict(bg="#0d1117", border="#30363d", title="#e6edf3", text="#c9d1d9", muted="#8b949e",
                 accent="#58a6ff", tile="#161b22", levels=["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"]),
    "light": dict(bg="#ffffff", border="#d0d7de", title="#1f2328", text="#24292f", muted="#57606a",
                  accent="#0969da", tile="#f6f8fa", levels=["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"]),
}
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"


def fmt(n):
    return f"{n:,}".replace(",", ".")


def render(d, theme):
    t = THEMES[theme]
    W, pad = 820, 28
    out = []
    a = out.append

    # tiles
    tiles = [
        (fmt(d["commits"]), "Total commits"),
        (fmt(d["year_total"]), "Contributions (last year)"),
        (fmt(d["prs"]), "Pull requests"),
        (fmt(d["repos"]), "Repositories"),
    ]
    tw, th, tgap = (W - 2 * pad - 3 * 14) / 4, 84, 14
    y = 70
    for i, (num, label) in enumerate(tiles):
        x = pad + i * (tw + tgap)
        a(f'<rect x="{x:.1f}" y="{y}" width="{tw:.1f}" height="{th}" rx="10" fill="{t["tile"]}" stroke="{t["border"]}"/>')
        a(f'<text x="{x + tw / 2:.1f}" y="{y + 44}" text-anchor="middle" font-size="30" font-weight="700" fill="{t["title"]}">{num}</text>')
        a(f'<text x="{x + tw / 2:.1f}" y="{y + 68}" text-anchor="middle" font-size="13" fill="{t["muted"]}">{escape(label)}</text>')

    # languages
    y = 186
    a(f'<text x="{pad}" y="{y}" font-size="15" font-weight="600" fill="{t["text"]}">Most used languages</text>')
    langs = d["langs"][:6]
    total = sum(v[0] for _, v in langs) or 1
    bx, bw, by = pad, W - 2 * pad, y + 14
    a(f'<clipPath id="bar"><rect x="{bx}" y="{by}" width="{bw}" height="10" rx="5"/></clipPath><g clip-path="url(#bar)">')
    cx = bx
    for name, (size, color) in langs:
        w = bw * size / total
        a(f'<rect x="{cx:.1f}" y="{by}" width="{w + 0.5:.1f}" height="10" fill="{color}"/>')
        cx += w
    a("</g>")
    lx, ly = pad, by + 34
    col_w = (W - 2 * pad) / 6
    for i, (name, (size, color)) in enumerate(langs):
        x = lx + i * col_w
        a(f'<circle cx="{x + 5}" cy="{ly - 4}" r="5" fill="{color}"/>')
        a(f'<text x="{x + 16}" y="{ly}" font-size="13" fill="{t["text"]}">{escape(name)} <tspan fill="{t["muted"]}">{(f"{100 * size / total:.0f}%" if 100 * size / total >= 1 else "&lt;1%")}</tspan></text>')

    # contribution calendar
    y = ly + 40
    cur, longest = streaks(d["days"])
    a(f'<text x="{pad}" y="{y}" font-size="15" font-weight="600" fill="{t["text"]}">Contributions in the last year</text>')
    a(f'<text x="{W - pad}" y="{y}" text-anchor="end" font-size="13" fill="{t["muted"]}">Current streak <tspan fill="{t["text"]}" font-weight="600">{cur}</tspan> · Longest streak <tspan fill="{t["text"]}" font-weight="600">{longest}</tspan> days</text>')
    weeks = d["weeks"]
    cell, gap = 11, 3
    grid_w = len(weeks) * (cell + gap) - gap
    gx = pad + (W - 2 * pad - grid_w) / 2
    gy = y + 14
    nonzero = sorted(c for w in weeks for c in w if c > 0)

    def pct(p):
        return nonzero[min(len(nonzero) - 1, int(p * len(nonzero)))] if nonzero else 1

    q1, q2, q3 = pct(.25), pct(.5), pct(.75)

    def level(c):  # quartis dos dias com contribuição, como o GitHub faz
        if c == 0:
            return 0
        return 1 if c <= q1 else 2 if c <= q2 else 3 if c <= q3 else 4

    for wi, week in enumerate(weeks):
        offset = (7 - len(week)) if wi == 0 else 0
        for di, c in enumerate(week):
            x = gx + wi * (cell + gap)
            yy = gy + (di + offset) * (cell + gap)
            a(f'<rect x="{x:.1f}" y="{yy}" width="{cell}" height="{cell}" rx="2" fill="{t["levels"][level(c)]}"/>')
    H = gy + 7 * (cell + gap) + pad - 6

    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">'
            f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="14" fill="{t["bg"]}" stroke="{t["border"]}"/>'
            f'<text x="{pad}" y="44" font-size="20" font-weight="700" fill="{t["title"]}">GitHub stats</text>'
            f'<text x="{W - pad}" y="44" text-anchor="end" font-size="13" fill="{t["muted"]}">★ {fmt(d["stars"])} stars</text>')
    return head + "".join(out) + "</svg>"


def mock():
    import random
    random.seed(3)
    days = [random.choice([0, 0, 0, 0, 1, 2, 5, 9]) for _ in range(364)]
    weeks = [days[i:i + 7] for i in range(0, 364, 7)]
    return {"name": "Dionata Bergmann", "commits": 910, "prs": 63, "repos": 54, "stars": 2, "year_total": sum(days),
            "weeks": weeks, "days": days, "first_weekday": 0,
            "langs": [("TypeScript", (900, "#3178c6")), ("JavaScript", (120, "#f1e05a")), ("Vue", (20, "#41b883")),
                      ("CSS", (15, "#563d7c")), ("HTML", (10, "#e34c26")), ("Python", (8, "#3572A5"))]}


if __name__ == "__main__":
    data = mock() if "--mock" in sys.argv else fetch()
    outdir = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "."
    for theme in THEMES:
        svg = render(data, theme)
        import xml.dom.minidom
        xml.dom.minidom.parseString(svg)  # aborta se o SVG estiver malformado
        with open(os.path.join(outdir, f"stats-{theme}.svg"), "w") as f:
            f.write(svg)
    print(f"commits={data['commits']} year={data['year_total']} prs={data['prs']} repos={data['repos']}")
