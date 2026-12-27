"use strict";
// Čiste funkcije panela (bez DOM-a), da mogu da se testiraju u node-u.

// Claudeov odgovor po redovima: naslov (# ...) bez taraba, podebljani delovi (**...**).
function richLines(text) {
  return String(text || "").split("\n").map((line) => {
    const heading = /^\s{0,3}#{1,6}\s+(.*)$/.exec(line);
    if (heading) {
      const title = heading[1].replace(/\*\*/g, "").replace(/\s+#+\s*$/, "").trim();
      return { heading: true, parts: title ? [{ bold: false, text: title }] : [] };
    }
    const parts = [];
    line.split(/\*\*(.+?)\*\*/g).forEach((part, i) => {
      if (part) parts.push({ bold: i % 2 === 1, text: part });
    });
    return { heading: false, parts };
  });
}

// Šta iz /api/health korisnik treba da zna pre i tokom poziva.
function healthProblems(health) {
  const problems = [];
  if (health.vexa === false) problems.push("Vexa ne radi: beležnik ne može da se pošalje.");
  if (health.transcription === false) {
    problems.push("Transkripcija ne radi: beležnik bi ušao u poziv, ali tekst ne bi stizao.");
  }
  const days = health.claude_days_left;
  if (typeof days === "number" && days <= 5) {
    const when = days <= 0 ? "danas" : "za " + days + (days === 1 ? " dan" : " dana");
    problems.push("Prijava na Claude ističe " + when + ". Na računaru pokrenite: claude auth login");
  }
  return problems;
}

if (typeof module !== "undefined") module.exports = { richLines, healthProblems };
