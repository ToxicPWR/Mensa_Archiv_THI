// Ausführen: node tests/analysis.test.js
const assert = require("assert");
const A = require("../docs/analysis.js");

// --- CSV-Parser: Anführungszeichen, Kommas, doppelte Anführungszeichen
const csv = 'date,name_de,static\n2026-01-05,"Schnitzel ""Wiener Art"", mit Pommes",0\n2026-01-06,Suppe,1\n';
const parsed = A.parseCSV(csv);
assert.strictEqual(parsed.length, 2);
assert.strictEqual(parsed[0].name_de, 'Schnitzel "Wiener Art", mit Pommes');

// --- Synthetische Daten: Mo–Fr offen, Schnitzel jeden 2. Montag, Cordon bleu an 3 Tagen
function iso(d) { return d.toISOString().slice(0, 10); }
const rows = [];
let mondayIndex = 0;
for (let d = new Date(Date.UTC(2025, 0, 6)); d < new Date(Date.UTC(2026, 0, 1)); d = new Date(d.getTime() + 86400000)) {
  const wd = (d.getUTCDay() + 6) % 7;
  if (wd > 4) continue;
  const date = iso(d);
  rows.push({ date, restaurant: "IngolstadtMensa", category: "soup", name_de: "Tagessuppe", static: "0" });
  rows.push({ date, restaurant: "IngolstadtMensa", category: "salad", name_de: "Salatbuffet", static: "1" });
  if (wd === 0) { if (mondayIndex % 2 === 0) rows.push({ date, restaurant: "IngolstadtMensa", category: "main", name_de: "Schnitzel Wiener Art", static: "0" }); mondayIndex++; }
  if (["2025-03-12", "2025-06-18", "2025-11-05"].includes(date)) rows.push({ date, restaurant: "IngolstadtMensa", category: "main", name_de: "Cordon Bleu", static: "0" });
}

const r1 = A.analyze(rows, {}, "schnitzel");
assert.strictEqual(r1.matchDates.length, 26, "26 Montage in 52 Wochen");
assert.deepStrictEqual(r1.gapTable, [{ days: 14, count: 25 }], "immer 14 Tage Abstand");
assert.strictEqual(r1.avgGap, 14);
assert.strictEqual(r1.perWeekday.find(x => x.weekday === 0).matchDays, 26);
assert.strictEqual(r1.perWeekday.find(x => x.weekday === 1).matchDays, 0);

const r2 = A.analyze(rows, {}, "cordon bleu");
assert.strictEqual(r2.perYear.length, 1);
assert.strictEqual(r2.perYear[0].year, "2025");
assert.strictEqual(r2.perYear[0].matchDays, 3);

// Groß-/Kleinschreibung egal, ODER mit Komma
assert.strictEqual(A.analyze(rows, {}, "SCHNITZEL, cordon").matchDates.length, 29);

// Dauerangebote standardmäßig draußen (zählen weder als Treffer noch als Datentage-Basis)
assert.strictEqual(A.analyze(rows, {}, "salatbuffet").matchDates.length, 0);
assert.strictEqual(A.analyze(rows, { includeStatic: true }, "salatbuffet").matchDates.length, 258) // Werktage 6.1.–31.12.2025;

// Kategorie-Filter
assert.strictEqual(A.analyze(rows, { category: "soup" }, "schnitzel").matchDates.length, 0);

// Leere Suche
assert.strictEqual(A.analyze(rows, {}, "  ").matchDates.length, 0);

// Wochentag-Berechnung (2026-12-14 ist ein Montag)
assert.strictEqual(A.weekdayIndex("2026-12-14"), 0);

console.log("Alle Tests bestanden.");
