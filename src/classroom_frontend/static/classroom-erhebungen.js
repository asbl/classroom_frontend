// Pro Einfügevorgang genau ein manuell gewähltes Kürzel. Nur C, E, G, J und M
// der Lernstand21-Vorlage übernehmen, nie eine Zuordnung nach Zeilennummer.
document.querySelector("#erhebung").addEventListener("paste", event => {
  if (!event.target.matches('input[type="number"]')) return;
  const text = event.clipboardData.getData("text/plain");
  if (!/[\t\r\n]/.test(text)) return;
  event.preventDefault();
  const status = document.querySelector("#einsetzen");
  const row = event.target.closest("tr");
  const fields = [...row.querySelectorAll("input")];
  const line = text.replace(/\r?\n$/, "");
  const cells = line.split("\t");
  if (cells.length !== 11 || /[\r\n]/.test(line)) {
    status.textContent = "Bitte genau eine Zeile von C bis M kopieren.";
    return;
  }
  const scores = [0, 2, 4, 7, 10].map(i => cells[i].trim());
  if (scores.some((v, i) => !/^[0-9]{1,2}$/.test(v) || Number(v) > Number(fields[i].max))) {
    status.textContent = "Punkte in C, E, G, J und M prüfen. Keine Werte eingefügt.";
    return;
  }
  fields.forEach((field, i) => { field.value = scores[i]; });
  status.textContent = "Punkte für " + row.querySelector("th").textContent +
    " eingefügt. Bitte vor dem Speichern prüfen.";
});
