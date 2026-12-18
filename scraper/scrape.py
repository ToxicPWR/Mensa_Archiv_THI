#!/usr/bin/env python3
"""
Holt den Speiseplan der Mensa direkt aus dem XML-Feed des Studierendenwerks Erlangen-Nürnberg
(die Quelle hinter werkswelt.de) und pflegt damit ein dauerhaftes Archiv:

  docs/meals.csv              <- eine Zeile pro Gericht und Tag (Hauptdatenbestand)
  data/raw/YYYY-MM-DD.xml.gz  <- unveränderte Feed-Datei des Abruftags (zum späteren Neu-Auswerten)

Aufruf:
  python3 scraper/scrape.py                      # normaler Lauf
  python3 scraper/scrape.py --dump               # Feed anzeigen, nichts speichern
  python3 scraper/scrape.py --from-file x.xml    # Feed aus Datei statt aus dem Netz (Tests)

Einstellungen über Umgebungsvariablen (alle optional):
  MENSA_FEED       Name des Feeds ohne ".xml" (Standard: mensa-ingolstadt)
  MENSA_FEED_URL   komplette URL, überschreibt alles andere

Nur Standardbibliothek, keine Installation nötig.
"""
import argparse
import csv
import gzip
import os
import re
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

FEED_BASE = os.environ.get("MENSA_FEED_BASE", "https://www.max-manager.de/daten-extern/sw-erlangen-nuernberg/xml")
FEED = os.environ.get("MENSA_FEED", "mensa-ingolstadt")
FEED_URL = os.environ.get("MENSA_FEED_URL", f"{FEED_BASE}/{FEED}.xml")

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "docs" / "meals.csv"
RAW_DIR = ROOT / "data" / "raw"
TZ = ZoneInfo("Europe/Berlin")

FIELDS = [
    "date", "restaurant", "slot", "category", "name_de",
    "price_student", "price_employee", "price_guest",
    "allergens", "flags", "kcal", "first_seen", "last_seen",
]
KEY_FIELDS = ("date", "restaurant", "slot", "name_de")

# Kürzel in Klammern hinter Gerichtsnamen, z. B. "(Wz,Ei)" oder "(1,7,9,Sen,Su)".
# Nur Klammern, die AUSSCHLIESSLICH aus diesen Kürzeln bestehen, werden aus dem Namen entfernt.
ALLERGEN_CODES = {
    "Wz", "Ro", "Ge", "Hf", "Kr", "Ei", "Er", "So", "Mi", "Man", "Hs", "Wa", "Ka", "Pe", "Pa",
    "Pi", "Mac", "Sel", "Sen", "Ses", "Su", "Lu", "We", "Fi", "Gf", "Veg", "MiV",
}


def today_berlin() -> str:
    return datetime.now(TZ).date().isoformat()


def normalize_date(ts) -> str:
    """Unix-Zeit (Sekunden) oder ISO-Datum -> YYYY-MM-DD in deutscher Zeit."""
    s = str(ts).strip()
    if s.isdigit():
        n = int(s)
        if n > 10 ** 11:  # Millisekunden
            n //= 1000
        return datetime.fromtimestamp(n, TZ).date().isoformat()
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return s
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is not None:
        dt = dt.astimezone(TZ)
    return dt.date().isoformat()


def fetch_feed() -> bytes:
    req = urllib.request.Request(
        FEED_URL,
        headers={
            "Accept": "application/xml,text/xml,*/*",
            "User-Agent": "mensa-archiv/1.0 (privates, nicht-kommerzielles Hobbyprojekt)",
        },
    )
    last_err = None
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500:
                raise SystemExit(
                    f"Feed nicht abrufbar (HTTP {e.code}): {FEED_URL}\n"
                    "Falls sich die Adresse geändert hat, MENSA_FEED_URL setzen (siehe README)."
                )
            last_err = f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError) as e:
            last_err = str(e)
        print(f"Abruf-Versuch {attempt}/3 fehlgeschlagen: {last_err}", file=sys.stderr)
        time.sleep(5 * attempt)
    raise SystemExit(f"Feed nicht erreichbar: {last_err}")


def clean_title(title: str) -> tuple[str, list[str]]:
    """Entfernt Allergen-/Zusatzstoff-Kürzel aus dem Namen und gibt sie getrennt zurück."""
    found: list[str] = []

    def repl(m: re.Match) -> str:
        tokens = [t.strip() for t in m.group(1).split(",")]
        ok = tokens and all(
            (t.isdigit() and 1 <= int(t) <= 40) or t in ALLERGEN_CODES for t in tokens
        )
        if not ok:
            return m.group(0)
        found.extend(tokens)
        return ""

    name = re.sub(r"\(([^()]*)\)", repl, title)
    name = re.sub(r"\s+", " ", name).strip()
    name = re.sub(r"\s+([,.;:])", r"\1", name)
    return name, list(dict.fromkeys(found))


def num(text: str | None) -> str:
    """'3,79' -> '3.79'; '-', leer oder unlesbar -> ''."""
    s = (text or "").strip().replace(",", ".")
    try:
        return f"{float(s):.2f}".rstrip("0").rstrip(".")
    except ValueError:
        return ""


def normalize_category(slot: str) -> str:
    s = slot.strip()
    if s.lower().startswith("essen"):
        return "Hauptgericht"
    return s


def rows_from_feed(xml_bytes: bytes, fetched_on: str) -> list[dict]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise SystemExit(f"Feed ist kein gültiges XML: {e}")
    if root.tag != "speiseplan":
        raise SystemExit(f"Unerwartetes Format: Wurzelelement '{root.tag}' statt 'speiseplan'.")

    rows = []
    for tag in root.findall("tag"):
        day = normalize_date(tag.get("timestamp", ""))
        for item in tag.findall("item"):
            title = (item.findtext("title") or "").strip()
            if not title:       # leere Platzhalter-Einträge überspringen
                continue
            slot = (item.findtext("category") or "").strip()
            name, allergens = clean_title(title)
            icons = re.findall(r"infomax-food-icon\s+([A-Za-z0-9_-]+)", item.findtext("piktogramme") or "")
            kcal = num(item.findtext("kcal"))
            rows.append({
                "date": day,
                "restaurant": FEED,
                "slot": slot,
                "category": normalize_category(slot),
                "name_de": name,
                "price_student": num(item.findtext("preis1")),
                "price_employee": num(item.findtext("preis2")),
                "price_guest": num(item.findtext("preis3")),
                "allergens": "|".join(allergens),
                "flags": "|".join(dict.fromkeys(icons)),
                "kcal": "" if kcal in ("", "0") else kcal,   # 0 kcal bedeutet hier "unbekannt"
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
        reader = csv.DictReader(f)
        return {key_of(r): r for r in reader if all(k in r for k in KEY_FIELDS)}


def merge(existing: dict, incoming: list[dict], today: str) -> dict:
    """
    - Neue Gerichte werden ergänzt, bekannte aktualisiert (first_seen bleibt erhalten).
    - Vergangene Tage, die der Feed nicht mehr liefert, bleiben unangetastet.
    - Für heutige/künftige Tage, die im Feed vorkommen, werden Gerichte entfernt, die der Plan
      inzwischen nicht mehr enthält (Planänderungen).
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
        w = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def save_raw(xml_bytes: bytes, fetched_on: str) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    # mtime=0 -> identische Datei ergibt identische Ausgabe -> kein unnötiger Commit
    with (RAW_DIR / f"{fetched_on}.xml.gz").open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
            gz.write(xml_bytes)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", action="store_true", help="Feed ausgeben, nichts speichern")
    ap.add_argument("--from-file", help="Feed aus XML-Datei lesen (Tests)")
    ap.add_argument("--today", help="Datum überschreiben (Tests), Format YYYY-MM-DD")
    args = ap.parse_args()

    today = args.today or today_berlin()
    xml_bytes = Path(args.from_file).read_bytes() if args.from_file else fetch_feed()

    if args.dump:
        sys.stdout.write(xml_bytes.decode("utf-8", errors="replace"))
        return

    incoming = rows_from_feed(xml_bytes, today)
    save_raw(xml_bytes, today)

    if not incoming:
        print("Warnung: Der Feed enthält keine Gerichte (Ferien/Schließzeit oder Format geändert?).")
        return

    merged = merge(load_csv(), incoming, today)
    save_csv(merged)

    dates = sorted({r["date"] for r in incoming})
    print(f"{len(incoming)} Gerichte für {len(dates)} Tage ({dates[0]} bis {dates[-1]}); "
          f"Archiv enthält jetzt {len(merged)} Zeilen. Quelle: {FEED_URL}")


if __name__ == "__main__":
    main()
