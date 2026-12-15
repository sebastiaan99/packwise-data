"""Direct flights from the departure airports, read from the "Airlines and destinations" section of each airport's
English Wikipedia article (CC BY-SA 4.0). Airport and airline links are turned into IATA codes through Wikidata.

Wikipedia is a lead, not the last word: from phase P5 the agent confirms additions and removals on the airport or
airline site (task T2) before they are trusted.
"""
from __future__ import annotations

import re
import urllib.parse
from datetime import datetime

from ..core import Context
from ..base import Built, Current

# Departure airports, decided 15 December 2026 (sources.yaml, wikipedia-airport-destinations).
DEPARTURES = ["BRU", "CRL", "ANR", "LGG", "OST", "AMS", "EIN", "RTM", "LIL", "CDG", "ORY", "BVA", "DUS", "CGN", "LUX", "JNB", "CPT"]
API = "https://en.wikipedia.org/w/api.php?format=json&formatversion=2&"
# Wikidata: P238 IATA airport code, P229 IATA airline designator.
ARTICLES_QUERY = """
SELECT ?iata ?article WHERE {
  VALUES ?iata { %s }
  ?item wdt:P238 ?iata . ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> .
}"""
CODES_QUERY = """
SELECT ?item ?airport ?airline WHERE {
  VALUES ?item { %s }
  OPTIONAL { ?item wdt:P238 ?airport }
  OPTIONAL { ?item wdt:P229 ?airline }
}"""
LINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")
MARKER = re.compile(r"'''\s*([^']+?)\s*:?\s*'''\s*:?")
NOTE = re.compile(r"^\s*\(([^)]*)\)")
DATE_FORMATS = ["%d %B %Y", "%B %d, %Y", "%d %b %Y", "%B %Y", "%Y-%m-%d"]


def clean(text: str) -> str:
    """Without comments, references and small templates; {{nowrap|x}} keeps x."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<ref[^>]*/>", "", text)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    text = re.sub(r"\{\{\s*(?:nowrap|nobr|small)\s*\|([^{}]*)\}\}", r"\1", text, flags=re.I)
    return text


# Wikipedia uses both {{Airport-dest-list}} and {{Airport destination list}}.
DEST_LIST = r"Airport[-_ ]dest(?:ination)?[-_ ]list"


def template_body(text: str, name: str) -> list[str]:
    """The inside of every {{name …}} in text (name is a regular expression), with nested templates kept intact."""
    bodies = []
    for match in re.finditer(r"\{\{\s*" + name, text, re.I):
        depth, i = 0, match.start()
        while i < len(text) - 1:
            pair = text[i:i + 2]
            if pair == "{{":
                depth += 1
                i += 2
                continue
            if pair == "}}":
                depth -= 1
                i += 2
                if depth == 0:
                    bodies.append(text[match.end():i - 2])
                    break
                continue
            i += 1
    return bodies


def split_params(body: str) -> list[str]:
    params, depth, start = [], 0, 0
    i = 0
    while i < len(body):
        pair = body[i:i + 2]
        if pair in ("[[", "{{"):
            depth += 1
            i += 2
            continue
        if pair in ("]]", "}}"):
            depth -= 1
            i += 2
            continue
        if body[i] == "|" and depth == 0:
            params.append(body[start:i])
            start = i + 1
        i += 1
    params.append(body[start:])
    return params[1:]  # the first part is the rest of the template name


def rows(section: str) -> list[tuple[str, str]]:
    """(airline cell, destinations cell) pairs from {{Airport-dest-list}} or from a wikitable."""
    text = clean(re.split(r"\n===\s*Cargo", section, maxsplit=1, flags=re.I)[0])
    found = []
    for body in template_body(text, DEST_LIST):
        params = split_params(body)
        named = [p for p in params if re.match(r"\s*[\w-]+\s*=", p) and "[[" not in p.split("=", 1)[0]]
        positional = [p for p in params if p not in named]
        width = 3 if any(p.strip().startswith("3rdcol") for p in named) else 2
        for i in range(0, len(positional) - 1, width):
            found.append((positional[i], positional[i + 1]))
    if not found:
        for row in re.split(r"\n\|-", text):
            cells = [c for c in re.split(r"\n\||\|\|", row) if c.strip() and not c.strip().startswith(("{|", "!", "class="))]
            if len(cells) >= 2 and "[[" in cells[0]:
                found.append((cells[0], cells[1]))
    return found


def when(note: str) -> tuple[str | None, str | None]:
    """'begins 15 June 2027' → ('startsOn', '2027-06-15')."""
    match = re.match(r"\s*(begins|resumes|ends|starts)\s+(.+)", note, re.I)
    if not match:
        return None, None
    for pattern in DATE_FORMATS:
        try:
            day = datetime.strptime(match.group(2).strip().rstrip("."), pattern).date().isoformat()
            return ("endsOn" if match.group(1).lower() == "ends" else "startsOn"), day
        except ValueError:
            continue
    return None, None


def destinations(cell: str) -> list[dict]:
    """Every linked airport in a destinations cell, with the mode it is listed under (seasonal, charter) and dates."""
    result = []
    mode = ""
    position = 0
    markers = [(m.start(), m.end(), m.group(1).lower()) for m in MARKER.finditer(cell)]
    for match in LINK.finditer(cell):
        while markers and markers[0][0] < match.start():
            mode = markers.pop(0)[2]
        entry = {"article": match.group(1).strip(), "seasonal": "seasonal" in mode, "charter": "charter" in mode}
        note = NOTE.match(cell[match.end():])
        if note:
            key, day = when(note.group(1))
            if key:
                entry[key] = day
        result.append(entry)
        position = match.end()
    return result


def resolve(ctx: Context, titles: list[str]) -> dict[str, str]:
    """Article title → Wikidata id, following redirects (50 titles per request)."""
    found = {}
    for i in range(0, len(titles), 50):
        batch = titles[i:i + 50]
        answer = ctx.json(API + urllib.parse.urlencode({"action": "query", "redirects": 1, "prop": "pageprops", "ppprop": "wikibase_item",
                                                        "titles": "|".join(batch)}))["query"]
        alias = {}
        for kind in ("normalized", "redirects"):
            for item in answer.get(kind, []):
                alias[item["from"]] = item["to"]
        items = {page["title"]: page.get("pageprops", {}).get("wikibase_item") for page in answer.get("pages", [])}
        for title in batch:
            target = title
            for _ in range(3):
                target = alias.get(target, target)
            if items.get(target):
                found[title] = items[target]
        ctx.pause(0.5)
    return found


def codes(ctx: Context, items: list[str]) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for i in range(0, len(items), 200):
        values = " ".join(f"wd:{q}" for q in items[i:i + 200])
        for row in ctx.sparql(CODES_QUERY % values):
            q = row["item"].rsplit("/", 1)[-1]
            entry = found.setdefault(q, {})
            if row.get("airport"):
                entry.setdefault("airport", row["airport"])
            if row.get("airline"):
                entry.setdefault("airline", row["airline"])
    return found


def build(ctx: Context, current: Current, previous) -> Built:
    airports = {a["iata"] for a in current.get("airports") or []}
    airline_codes = {a["iata"] for a in current.get("airlines") or []}
    articles = {}
    for row in ctx.sparql(ARTICLES_QUERY % " ".join(f'"{code}"' for code in DEPARTURES)):
        title = urllib.parse.unquote(row["article"].rsplit("/wiki/", 1)[-1]).replace("_", " ")
        articles.setdefault(row["iata"], title)
    listed = []
    notes = []
    for origin in DEPARTURES:
        title = articles.get(origin)
        if not title:
            notes.append(f"{origin}: no English Wikipedia article found")
            continue
        sections = ctx.json(API + urllib.parse.urlencode({"action": "parse", "page": title, "prop": "sections", "redirects": 1}))["parse"]["sections"]
        index = next((s["index"] for s in sections if s["line"].strip().lower() == "airlines and destinations"), None)
        if index is None:
            notes.append(f"{origin}: no 'Airlines and destinations' section")
            continue
        text = ctx.json(API + urllib.parse.urlencode({"action": "parse", "page": title, "prop": "wikitext", "section": index, "redirects": 1}))["parse"]["wikitext"]
        for airline_cell, cell in rows(text):
            airline = LINK.search(airline_cell)
            if not airline:
                continue
            for destination in destinations(cell):
                listed.append({"origin": origin, "airlineArticle": airline.group(1).strip(), "airlineName": (airline.group(2) or airline.group(1)).strip(), **destination})
        ctx.pause(1)
    titles = sorted({r["article"] for r in listed} | {r["airlineArticle"] for r in listed})
    items = resolve(ctx, titles)
    found = codes(ctx, sorted(set(items.values())))
    records, unresolved = {}, set()
    for row in listed:
        destination = found.get(items.get(row["article"], ""), {}).get("airport")
        airline = found.get(items.get(row["airlineArticle"], ""), {}).get("airline")
        if not destination or destination not in airports or destination == row["origin"]:
            unresolved.add(row["article"])
            continue
        airline = airline if airline in airline_codes else None
        key = f"{row['origin']}-{destination}-{airline or re.sub(r'[^A-Za-z0-9]+', '', row['airlineName'])[:20]}"
        record = records.setdefault(key, {"id": key, "origin": row["origin"], "destination": destination, "airline": airline,
                                          "airlineName": row["airlineName"], "seasonal": row["seasonal"], "charter": row["charter"],
                                          "startsOn": row.get("startsOn"), "endsOn": row.get("endsOn"), "confirmedBy": None})
        # Listed both all year and seasonally: all year wins.
        record["seasonal"] = record["seasonal"] and row["seasonal"]
        record["charter"] = record["charter"] and row["charter"]
    if unresolved:
        notes.append(f"{len(unresolved)} destination links without a known airport, e.g. {', '.join(sorted(unresolved)[:5])}")
    today = ctx.today.isoformat()
    return Built(sorted(records.values(), key=lambda r: r["id"]), {"sourceDates": {"wikipedia-airport-destinations": today, "wikidata": today}, "notes": notes})
