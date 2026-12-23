const form = document.querySelector("#erhebung");
const dialog = document.querySelector("#ls-import");

function readScores(line, fields) {
  const cells = line.split("\t");
  if (cells.length !== 11 || /[\r\n]/.test(line)) return null;
  const scores = [0, 2, 4, 7, 10].map(i => cells[i].trim());
  // Die Vorlage berechnet auch für Abwesende „Lücken“ und „Stufe 1a“.
  if (scores.every(value => value === "")) return [];
  return scores.every((v, i) => /^[0-9]{1,2}$/.test(v) && Number(v) <= Number(fields[i].max))
    ? scores : null;
}

function fillScores(fields, scores) {
  fields.forEach((field, i) => { field.value = scores[i]; });
}

// Eine Zeile direkt in das gewählte Punktefeld einfügen.
form.addEventListener("paste", event => {
  if (!event.target.matches('input[type="number"]')) return;
  const text = event.clipboardData.getData("text/plain");
  if (!/[\t\r\n]/.test(text)) return;
  event.preventDefault();
  const status = document.querySelector("#einsetzen");
  const row = event.target.closest("tr");
  const fields = [...row.querySelectorAll("input")];
  const line = text.replace(/\r?\n$/, "");
  if (/[\r\n]/.test(line)) {
    status.textContent = "Bitte genau eine Zeile von C bis M kopieren.";
    return;
  }
  const scores = readScores(line, fields);
  if (!scores?.length) {
    status.textContent = "Eine Zeile C bis M kopieren und Punkte in C, E, G, J und M prüfen.";
    return;
  }
  fillScores(fields, scores);
  status.textContent = "Punkte für " + row.querySelector("th").textContent +
    " eingefügt. Bitte vor dem Speichern prüfen.";
});

if (dialog?.showModal) {
  const open = document.querySelector("#ls-import-open");
  const input = dialog.querySelector("textarea");
  const table = dialog.querySelector("table");
  const body = table.tBodies[0];
  const status = dialog.querySelector("[role=status]");
  const apply = dialog.querySelector(".ls-primary");
  const targets = [...form.querySelectorAll("tbody tr")].map(row => ({
    alias: row.querySelector("th").textContent,
    fields: [...row.querySelectorAll("input")]
  }));
  const occupied = target => target.fields.some(field => field.value !== "" || field.validity.badInput);
  let entries = [];

  function reset() {
    entries = [];
    body.replaceChildren();
    table.hidden = true;
    input.value = "";
    input.hidden = false;
    apply.disabled = true;
    status.textContent = "";
    status.classList.remove("fehler");
  }

  function check() {
    const chosen = entries.map(entry => entry.select.value).filter(Boolean);
    let conflict = false;
    for (const {select} of entries) {
      const key = select.value;
      const invalid = key !== "" && (chosen.indexOf(key) !== chosen.lastIndexOf(key) ||
        occupied(targets[key]));
      select.setAttribute("aria-invalid", String(invalid));
      conflict ||= invalid;
    }
    apply.disabled = conflict || !chosen.length || chosen.length !== entries.length;
    status.classList.toggle("fehler", conflict);
    status.textContent = conflict ? "Jedes freie Kürzel nur einmal auswählen." :
      chosen.length + " von " + entries.length + " zugeordnet. Gespeichert wird erst im Formular.";
  }

  open.hidden = false;
  open.onclick = () => dialog.showModal();
  dialog.querySelector("button").onclick = () => dialog.close();
  dialog.onclose = reset;
  dialog.onchange = check;
  input.oninput = () => { input.value = ""; };
  input.onpaste = event => {
    event.preventDefault();
    reset();
    const lines = event.clipboardData.getData("text/plain").split(/\r\n?|\n/);
    const free = targets.filter(target => !occupied(target)).length;
    const parsed = [];
    for (const [index, line] of lines.entries()) {
      if (!line.trim()) continue;
      const scores = readScores(line, targets[0].fields);
      if (scores?.length === 0) continue;
      if (!scores || parsed.length >= free) {
        status.classList.add("fehler");
        status.textContent = !scores
          ? "Zeile " + (index + 1) + ": Bereich C bis M und alle fünf Punkte prüfen. Bitte erneut einfügen."
          : "Zu viele Zeilen. Freie Kürzel im Formular: " + free + ".";
        return;
      }
      parsed.push({number: index + 1, scores});
    }
    if (!parsed.length) {
      status.textContent = "Keine Punkte gefunden.";
      return;
    }
    for (const {number, scores} of parsed) {
      const row = body.insertRow();
      const heading = document.createElement("th");
      heading.scope = "row";
      heading.textContent = "Zeile " + number;
      row.append(heading);
      scores.forEach((value, i) => {
        const cell = row.insertCell();
        cell.dataset.label = table.tHead.rows[0].cells[i + 1].textContent;
        cell.textContent = value;
      });
      const select = document.createElement("select");
      select.setAttribute("aria-label", "Kürzel für Zeile " + number);
      select.add(new Option("Kürzel wählen", ""));
      targets.forEach((target, i) => {
        const option = new Option(target.alias, String(i));
        option.disabled = occupied(target);
        select.add(option);
      });
      row.insertCell().append(select);
      entries.push({scores, select});
    }
    input.hidden = true;
    table.hidden = false;
    check();
    entries[0].select.focus();
  };
  apply.onclick = () => {
    check();
    if (apply.disabled) return;
    for (const {scores, select} of entries) fillScores(targets[select.value].fields, scores);
    document.querySelector("#einsetzen").textContent =
      entries.length + " Zeilen übernommen. Testdatum und Zuordnung vor dem Speichern prüfen.";
    dialog.close();
  };
}
