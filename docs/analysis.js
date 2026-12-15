/* Auswertungslogik für das Mensa-Archiv. Keine DOM-Zugriffe -> auch in Node testbar. */
(function (root) {
  "use strict";

  /** Minimaler CSV-Parser (Anführungszeichen, Kommas und Zeilenumbrüche in Feldern). */
  function parseCSV(text) {
    var rows = [], row = [], field = "", inQuotes = false, i = 0;
    text = text.replace(/^\uFEFF/, "");
    while (i < text.length) {
      var c = text[i];
      if (inQuotes) {
        if (c === '"') {
          if (text[i + 1] === '"') { field += '"'; i += 2; continue; }
          inQuotes = false; i++; continue;
        }
        field += c; i++; continue;
      }
      if (c === '"') { inQuotes = true; i++; continue; }
      if (c === ",") { row.push(field); field = ""; i++; continue; }
      if (c === "\r") { i++; continue; }
      if (c === "\n") { row.push(field); rows.push(row); row = []; field = ""; i++; continue; }
      field += c; i++;
    }
    if (field.length || row.length) { row.push(field); rows.push(row); }
    if (!rows.length) return [];
    var header = rows[0];
    return rows.slice(1).filter(function (r) { return r.length > 1; }).map(function (r) {
      var o = {};
      header.forEach(function (h, idx) { o[h] = r[idx] === undefined ? "" : r[idx]; });
      return o;
    });
  }

  function toDayNumber(iso) { // YYYY-MM-DD -> Tage seit 1970 (zeitzonenunabhängig)
    var p = iso.split("-");
    return Math.round(Date.UTC(+p[0], +p[1] - 1, +p[2]) / 86400000);
  }

  function weekdayIndex(iso) { // Montag = 0 ... Sonntag = 6
    var p = iso.split("-");
    return (new Date(Date.UTC(+p[0], +p[1] - 1, +p[2])).getUTCDay() + 6) % 7;
  }

  /** Begriffe: Komma trennt Alternativen ("schnitzel, cordon bleu" = ODER). */
  function parseTerms(input) {
    return String(input || "").split(",")
      .map(function (t) { return t.trim().toLowerCase(); })
      .filter(Boolean);
  }

  /** Grundmenge: Filter ohne Suchbegriff (Restaurant, Kategorie, Dauerangebote). */
  function scopeRows(rows, opts) {
    opts = opts || {};
    return rows.filter(function (r) {
      if (!opts.includeStatic && r.static === "1") return false;
      if (opts.category && r.category !== opts.category) return false;
      if (opts.restaurant && r.restaurant !== opts.restaurant) return false;
      return true;
    });
  }

  function matchRows(scoped, terms) {
    if (!terms.length) return [];
    return scoped.filter(function (r) {
      var name = (r.name_de || "").toLowerCase();
      return terms.some(function (t) { return name.indexOf(t) !== -1; });
    });
  }

  function countBy(items, keyFn) {
    var m = {};
    items.forEach(function (x) { var k = keyFn(x); m[k] = (m[k] || 0) + 1; });
    return m;
  }

  function unique(arr) {
    return Array.from(new Set(arr)).sort();
  }

  /**
   * Haupt-Auswertung.
   * dataDays = Tage, an denen es im Datenbestand (gleicher Filter) überhaupt Einträge gibt.
   * Damit sind Quoten ("an x % der Montage") nicht durch Ferien/Datenlücken verzerrt.
   */
  function analyze(rows, opts, termInput) {
    var scoped = scopeRows(rows, opts);
    var terms = parseTerms(termInput);
    var matched = matchRows(scoped, terms);

    var dataDates = unique(scoped.map(function (r) { return r.date; }));
    var matchDates = unique(matched.map(function (r) { return r.date; }));

    // pro Jahr
    var dataPerYear = countBy(dataDates, function (d) { return d.slice(0, 4); });
    var matchPerYear = countBy(matchDates, function (d) { return d.slice(0, 4); });
    var perYear = Object.keys(dataPerYear).sort().map(function (y) {
      return { year: y, matchDays: matchPerYear[y] || 0, dataDays: dataPerYear[y] };
    });

    // pro Wochentag
    var dataPerWd = countBy(dataDates, weekdayIndex);
    var matchPerWd = countBy(matchDates, weekdayIndex);
    var perWeekday = [0, 1, 2, 3, 4, 5, 6].map(function (w) {
      return { weekday: w, matchDays: matchPerWd[w] || 0, dataDays: dataPerWd[w] || 0 };
    }).filter(function (x) { return x.dataDays > 0; });

    // Abstände zwischen aufeinanderfolgenden Vorkommen (Kalendertage)
    var gaps = [];
    for (var i = 1; i < matchDates.length; i++) {
      gaps.push(toDayNumber(matchDates[i]) - toDayNumber(matchDates[i - 1]));
    }
    var gapCounts = countBy(gaps, function (g) { return g; });
    var gapTable = Object.keys(gapCounts).map(Number).sort(function (a, b) { return a - b; })
      .map(function (g) { return { days: g, count: gapCounts[g] }; });
    var avgGap = gaps.length ? gaps.reduce(function (a, b) { return a + b; }, 0) / gaps.length : null;

    // welche Gerichtsnamen sind gemeint? (zur Kontrolle der Suche)
    var nameCounts = countBy(matched, function (r) { return r.name_de; });
    var names = Object.keys(nameCounts)
      .map(function (n) { return { name: n, count: nameCounts[n] }; })
      .sort(function (a, b) { return b.count - a.count || a.name.localeCompare(b.name); });

    return {
      dataDays: dataDates.length,
      firstDate: dataDates[0] || null,
      lastDate: dataDates[dataDates.length - 1] || null,
      matchDates: matchDates,
      perYear: perYear,
      perWeekday: perWeekday,
      gapTable: gapTable,
      avgGap: avgGap,
      names: names
    };
  }

  var api = {
    parseCSV: parseCSV, parseTerms: parseTerms, scopeRows: scopeRows,
    matchRows: matchRows, analyze: analyze, weekdayIndex: weekdayIndex, toDayNumber: toDayNumber
  };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.MensaAnalysis = api;
})(typeof self !== "undefined" ? self : this);
