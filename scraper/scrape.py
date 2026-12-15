#!/usr/bin/env python3
"""
Holt den Mensa-Speiseplan über die Neuland-GraphQL-API und pflegt damit
ein dauerhaftes Archiv:

  docs/meals.csv              <- eine Zeile pro Gericht und Tag (Hauptdatenbestand)
  data/raw/YYYY-MM-DD.json.gz <- unveränderte API-Antwort des Abruftags (zum späteren Neu-Auswerten)

Aufruf:
  python3 scraper/scrape.py                 # normaler Lauf
  python3 scraper/scrape.py --dump          # nur Antwort anzeigen, nichts speichern
  python3 scraper/scrape.py --introspect    # Schema der API anzeigen (Fehlersuche)
  python3 scraper/scrape.py --from-file x.json   # Antwort aus Datei statt aus dem Netz (Tests)

Nur Standardbibliothek, keine Installation nötig.
"""
import argparse
import csv
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

API_URL = os.environ.get("MENSA_API_URL", "https://api.neuland.app/graphql")
LOCATIONS = [s.strip() for s in os.environ.get("MENSA_LOCATIONS", "IngolstadtMensa").split(",") if s.strip()]

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "docs" / "meals.csv"
RAW_DIR = ROOT / "data" / "raw"
TZ = ZoneInfo("Europe/Berlin")

def build_query(with_nutrition: bool = True, with_static: bool = True) -> str:
    """Baut die GraphQL-Abfrage. Bei Schema-Änderungen wird auf einfachere Varianten ausgewichen."""
    meal_fields = [
        "id", "name { de en }", "category",
        "prices { student employee guest }", "allergens", "flags", "restaurant",
    ]
    if with_static:
        meal_fields.append("static")
    if with_nutrition:
        meal_fields.append("nutrition { kcal }")
    body = "\n        ".join(meal_fields)
    return (
        "query Food($locations: [String!]) {\n"
        "  food(locations: $locations) {\n"
        "    foodData {\n      timestamp\n      meals {\n        " + body + "\n      }\n    }\n"
        "    errors { location message }\n"
        "  }\n}\n"
    )


# Reihenfolge: vollständig -> ohne Nährwerte -> ohne Nährwerte und ohne 'static'
QUERY_VARIANTS = [
    ("vollständig", build_query(True, True)),
    ("ohne Nährwerte", build_query(False, True)),
    ("minimal", build_query(False, False)),
]

FIELDS = [
    "date", "restaurant", "category", "name_de", "name_en",
    "price_student", "price_employee", "price_guest",
    "allergens", "flags", "static", "kcal", "first_seen", "last_seen",
]
KEY_FIELDS = ("date", "restaurant", "category", "name_de")


def today_berlin() -> str:
    return datetime.now(TZ).date().isoformat()


def normalize_date(ts) -> str:
    """Macht aus dem 'timestamp'-Feld der API ein Datum YYYY-MM-DD (Zeitzone Berlin)."""
    s = str(ts).strip()
    if s.isdigit():  # Unix-Zeit (Sekunden oder Millisekunden)
        n = int(s)
        if n > 10 ** 11:
            n //= 1000
        return datetime.fromtimestamp(n, TZ).date().isoformat()
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return s
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(TZ)
    return dt.date().isoformat()


def post_graphql(query: str, variables: dict | None = None) -> dict:
    """Schickt eine GraphQL-Anfrage. Bei HTTP-Fehlern wird die Antwort des Servers mit ausgegeben."""
    payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    req = urllib.request.Request(
        API_URL,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "mensa-archiv/1.0 (privates, nicht-kommerzielles Hobbyprojekt)",
        },
    )
    last_err = None
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:2000]
            if 400 <= e.code < 500:
                # Client-Fehler (z. B. ungültige Abfrage) ändern sich beim Wiederholen nicht
                raise QueryRejected(e.code, body)
            last_err = f"HTTP {e.code}: {body}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_err = str(e)
        print(f"Abruf-Versuch {attempt}/3 fehlgeschlagen: {last_err}", file=sys.stderr)
        time.sleep(5 * attempt)
    raise SystemExit(f"API nicht erreichbar: {last_err}")


class QueryRejected(Exception):
    def __init__(self, code: int, body: str):
        super().__init__(f"HTTP {code}")
        self.code, self.body = code, body


def fetch_from_api() -> dict:
    last = None
    for label, query in QUERY_VARIANTS:
        try:
            resp = post_graphql(query, {"locations": LOCATIONS})
        except QueryRejected as e:
            print(f"Abfrage-Variante '{label}' abgelehnt (HTTP {e.code}). Antwort des Servers:\n{e.body}\n",
                  file=sys.stderr)
            last = e
            continue
        if resp.get("errors") and not resp.get("data"):
            print(f"Abfrage-Variante '{label}' mit GraphQL-Fehler: "
                  f"{json.dumps(resp['errors'], ensure_ascii=False)[:2000]}\n", file=sys.stderr)
            last = resp
            continue
        if label != "vollständig":
            print(f"Hinweis: Es wurde die Variante '{label}' verwendet. Das Schema hat sich wohl geändert.",
                  file=sys.stderr)
        return resp
    raise SystemExit("Keine Abfrage-Variante wurde akzeptiert. Details stehen oben; "
                     "mit `python3 scraper/scrape.py --introspect` lässt sich das aktuelle Schema ansehen.")


def introspect() -> None:
    """Gibt die Felder der relevanten Typen aus, um die Abfrage an das echte Schema anzupassen."""
    q = """{ food: __type(name: "Query") { fields { name args { name type { name kind ofType { name kind } } } } }
             meal: __type(name: "Meal") { fields { name } }
             day: __type(name: "Food") { fields { name } } }"""
    try:
        print(json.dumps(post_graphql(q), indent=2, ensure_ascii=False))
    except QueryRejected as e:
        print(f"Introspektion abgelehnt (HTTP {e.code}):\n{e.body}")


def num(x):
    return "" if x is None else f"{float(x):.2f}".rstrip("0").rstrip(".")


def rows_from_response(resp: dict, fetched_on: str) -> list[dict]:
    if resp.get("errors") and not resp.get("data"):
        raise SystemExit(f"GraphQL-Fehler: {json.dumps(resp['errors'], ensure_ascii=False)}")
    food = (resp.get("data") or {}).get("food") or {}
    if food.get("errors"):
        raise SystemExit(f"Fehler der Essens-Abfrage: {json.dumps(food['errors'], ensure_ascii=False)}")

    rows = []
    for day in food.get("foodData") or []:
        day_date = normalize_date(day["timestamp"])
        for m in day.get("meals") or []:
            name = m.get("name") or {}
            prices = m.get("prices") or {}
            nutrition = m.get("nutrition") or {}
            rows.append({
                "date": day_date,
                "restaurant": m.get("restaurant") or "",
                "category": m.get("category") or "",
                "name_de": (name.get("de") or "").strip(),
                "name_en": (name.get("en") or "").strip(),
                "price_student": num(prices.get("student")),
                "price_employee": num(prices.get("employee")),
                "price_guest": num(prices.get("guest")),
                "allergens": "|".join(m.get("allergens") or []),
                "flags": "|".join(m.get("flags") or []),
                "static": "1" if m.get("static") else "0",
                "kcal": num(nutrition.get("kcal")),
                "first_seen": fetched_on,
                "last_seen": fetched_on,
            })
    return rows


def key_of(row: dict) -> tuple:
    return tuple(row[k] for k in KEY_FIELDS)


def load_csv() -> dict:
    if not CSV_PATH.exists():
        return {}
    with CSV_PATH.open(newline="", encoding="utf-8") as f:
        return {key_of(r): r for r in csv.DictReader(f)}


def merge(existing: dict, incoming: list[dict], today: str) -> dict:
    """
    - Neue Gerichte werden ergänzt.
    - Bekannte Gerichte werden aktualisiert (first_seen bleibt erhalten).
    - Vergangene Tage werden nie angefasst (die API liefert sie ohnehin nicht mehr).
    - Für heutige/künftige Tage, die in der Antwort vorkommen, werden Gerichte entfernt,
      die der Plan inzwischen nicht mehr enthält (Planänderungen).
    """
    incoming_keys = {key_of(r) for r in incoming}
    days_returned = {(r["date"], r["restaurant"]) for r in incoming}

    result = dict(existing)
    for k in list(result):
        date, restaurant = k[0], k[1]
        if date >= today and (date, restaurant) in days_returned and k not in incoming_keys:
            del result[k]

    for r in incoming:
        k = key_of(r)
        if k in result:
            r = {**r, "first_seen": result[k].get("first_seen") or r["first_seen"]}
        result[k] = r
    return result


def save_csv(data: dict) -> None:
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(data.values(), key=lambda r: key_of(r))
    with CSV_PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def save_raw(resp: dict, fetched_on: str) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    # mtime=0 -> identische Antwort ergibt identische Datei -> kein unnötiger Commit
    with (RAW_DIR / f"{fetched_on}.json.gz").open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
            gz.write(json.dumps(resp, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true", help="Antwort ausgeben, nichts speichern")
    ap.add_argument("--from-file", help="Antwort aus JSON-Datei lesen (Tests)")
    ap.add_argument("--today", help="Datum überschreiben (Tests), Format YYYY-MM-DD")
    ap.add_argument("--introspect", action="store_true", help="Schema-Felder der API ausgeben (Fehlersuche)")
    args = ap.parse_args()

    if args.introspect:
        introspect()
        return

    today = args.today or today_berlin()

    if args.from_file:
        resp = json.loads(Path(args.from_file).read_text(encoding="utf-8"))
    else:
        resp = fetch_from_api()

    if args.dump:
        print(json.dumps(resp, indent=2, ensure_ascii=False))
        return

    incoming = rows_from_response(resp, today)
    save_raw(resp, today)

    if not incoming:
        print("Warnung: Die API hat keine Gerichte geliefert (Ferien/Schließzeit oder Schema geändert?).")
        return

    existing = load_csv()
    merged = merge(existing, incoming, today)
    save_csv(merged)

    dates = sorted({r["date"] for r in incoming})
    print(f"{len(incoming)} Gerichte für {len(dates)} Tage ({dates[0]} bis {dates[-1]}); "
          f"Archiv enthält jetzt {len(merged)} Zeilen.")


if __name__ == "__main__":
    main()
