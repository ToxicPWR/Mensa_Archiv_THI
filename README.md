# Mensa-Archiv (THI Ingolstadt)

Holt jeden Tag den Speiseplan der Mensa Ingolstadt über die Neuland-API, archiviert ihn dauerhaft
im Repository und stellt eine Webseite bereit, auf der man nach Gerichten suchen und auswerten kann
(wie oft pro Jahr, an welchem Wochentag, in welchem Rhythmus).

Alles läuft kostenlos auf GitHub: **GitHub Actions** sammelt die Daten, **GitHub Pages** zeigt die Seite.
Es gibt keinen Server, den man betreiben oder absichern müsste.

## Einrichtung (ca. 30 Minuten, einmalig)

1. **Repository anlegen:** github.com → *New repository* → Name z. B. `mensa-archiv`, Sichtbarkeit **Public**
   (GitHub Pages ist in der kostenlosen Variante nur für öffentliche Repos verfügbar).
2. **Dateien hochladen:** Den Inhalt dieses Ordners ins Repo bringen.
   - Per Browser: im leeren Repo *uploading an existing file* → alle Dateien und Ordner per Drag & Drop hineinziehen
     (wichtig: auch der versteckte Ordner `.github`). Falls dein Betriebssystem versteckte Ordner nicht anzeigt:
     im Finder `Cmd+Shift+.`, im Windows-Explorer *Ansicht → Ausgeblendete Elemente*.
   - Oder per Git:
     ```
     cd mensa-archiv
     git init -b main
     git add .
     git commit -m "Erster Stand"
     git remote add origin https://github.com/DEIN-NAME/mensa-archiv.git
     git push -u origin main
     ```
3. **Ersten Abruf starten:** Reiter *Actions* → links *Mensa-Plan abrufen* → *Run workflow*.
   Falls GitHub Workflows erst freischalten will: den grünen Button *I understand my workflows, go ahead and enable them* klicken.
   Nach ca. 20 Sekunden sollte der Lauf grün sein und in `docs/meals.csv` stehen die ersten Gerichte.
4. **Webseite aktivieren:** *Settings → Pages → Build and deployment → Source: Deploy from a branch →*
   Branch `main`, Ordner `/docs` → *Save*.
5. Nach ein bis zwei Minuten ist die Seite erreichbar unter
   `https://DEIN-NAME.github.io/mensa-archiv/`. Diesen Link kannst du beliebig teilen.

Ab jetzt läuft der Abruf täglich automatisch (ca. 5–6 Uhr morgens deutscher Zeit).

## Bedienung der Webseite

- Suchbegriff eingeben, z. B. `schnitzel`. Mehrere Begriffe mit Komma (ODER): `cordon bleu, currywurst`.
- *Kategorie* (Hauptgericht, Suppe, Salat) und *Dauerangebote mitzählen* schränken die Auswertung ein.
- Angezeigt werden: Treffer pro Jahr, pro Wochentag, die Abstände zwischen zwei Terminen
  (Ausschlag bei 14 Tagen = „jeden zweiten Montag“) und alle Termine.
- Prozentwerte beziehen sich immer auf die **Tage, für die Plandaten vorliegen**, nicht auf Kalendertage.
  So verfälschen Ferien oder Datenlücken die Quote nicht.

## Wichtig zu wissen

- **Das Archiv beginnt mit dem ersten Abruf.** Die API liefert nur aktuelle und kommende Tage. Aussagen wie
  „wie oft pro Jahr“ werden erst nach Monaten belastbar.
- **Neuland-API:** frei nutzbar für nicht-kommerzielle Zwecke, aber ohne Garantie und jederzeit änderbar.
  Bitte nicht öfter als einmal täglich abfragen. Eine kurze Mail an Neuland (Adresse steht in deren API-Doku)
  ist ein netter Zug.
- **Rohdaten:** Jede API-Antwort wird zusätzlich als `data/raw/DATUM.json.gz` abgelegt. Falls sich die Struktur
  ändert oder du später besser auswerten willst, kannst du die Daten daraus neu aufbauen.
- **Ändert sich die API,** schlägt der Workflow fehl und GitHub schickt dir eine E-Mail. Mit
  `python3 scraper/scrape.py --dump` siehst du lokal die aktuelle Antwort.
- **Inaktive Repos:** GitHub kann geplante Workflows in Repos ohne Aktivität pausieren. Kommt eine entsprechende
  Mail, einfach im Actions-Reiter wieder aktivieren.
- Andere Standorte (`NeuburgMensa`, `Reimanns`, `Canisius`): in `.github/workflows/scrape.yml` unter dem Schritt
  *Speiseplan abrufen* `env: MENSA_LOCATIONS: "IngolstadtMensa,Reimanns"` ergänzen.

## Lokal testen

```
python3 scraper/scrape.py --from-file tests/mock_day1.json   # Beispieldaten statt Netz (schreibt Testzeilen
                                                              # in docs/meals.csv: danach mit
                                                              # `git checkout docs/meals.csv data/raw` zurücksetzen!)
node tests/analysis.test.js                                   # Tests der Auswertung
python3 -m http.server -d docs 8000                           # Seite auf http://localhost:8000
```

## Aufbau

```
.github/workflows/scrape.yml   täglicher Abruf + Commit
scraper/scrape.py              API-Abruf, Archiv-Pflege (nur Standardbibliothek)
docs/index.html, analysis.js   Webseite und Auswertungslogik
docs/meals.csv                 das Archiv (eine Zeile pro Gericht und Tag)
data/raw/                      unveränderte API-Antworten
tests/                         Tests und Beispieldaten
```
