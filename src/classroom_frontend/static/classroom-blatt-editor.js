// Seite „Meine Arbeitsblätter“: bindet den gemeinsamen Editor aus dem Paket `material-editor` ein.
const finde = (auswahl) => document.querySelector(auswahl);

function bundleLaden(adresse) {
  return new Promise((fertig, fehler) => {
    const script = document.createElement("script");
    script.src = adresse;
    script.onload = () => fertig(window.MaterialEditor);
    script.onerror = () => fehler(new Error("Datei nicht erreichbar"));
    document.head.append(script);
  });
}

function escapeHtml(wert) {
  const zeichen = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(wert ?? "").replace(/[&<>"']/g, (z) => zeichen[z]);
}

async function editorStarten(daten) {
  const adresse = `/classroom/blaetter/${daten.id}`;
  const status = finde("#blatt-status");
  const host = finde("#blatt-editor");
  const vorschau = finde("#blatt-vorschau");
  const vorschauKnopf = finde("[data-blatt-vorschau]");
  const dialog = finde("#blatt-shortcuts");
  const suche = finde("[data-shortcuts-suche]");
  let gespeichert = daten.inhalt;
  let stand = daten.stand;
  let laufend = null;
  let editor;

  function melden(text, fehler = false) {
    status.textContent = text;
    status.classList.toggle("fehler", fehler);
  }
  const geaendert = () => editor.getText() !== gespeichert;

  async function senden() {
    const inhalt = editor.getText();
    try {
      const antwort = await fetch(adresse, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ inhalt, stand })
      });
      const ergebnis = await antwort.json().catch(() => ({}));
      if (!antwort.ok || !ergebnis.stand) {
        melden(ergebnis.detail || "Nicht gespeichert. Bist du noch angemeldet?", true);
        return false;
      }
      gespeichert = inhalt;
      stand = ergebnis.stand;
      melden(geaendert() ? "Ungespeicherte Änderungen" : "Gespeichert.");
      return true;
    } catch {
      melden("Nicht gespeichert: Classroom ist nicht erreichbar.", true);
      return false;
    }
  }

  // Nacheinander speichern: Jede Anfrage braucht den Stand der vorherigen.
  async function speichern() {
    while (laufend) await laufend;
    laufend = senden();
    try { return await laufend; } finally { laufend = null; }
  }

  function vorschauZeigen(sichtbar) {
    host.hidden = sichtbar;
    vorschau.hidden = !sichtbar;
    vorschauKnopf.textContent = sichtbar ? "Zurück zum Text" : "Vorschau";
  }

  async function vorschauOeffnen() {
    if (geaendert() && !await speichern()) return;
    vorschau.querySelector("iframe").src = `${adresse}/vorschau?stand=${stand}`;
    vorschauZeigen(true);
  }

  const Bundle = await bundleLaden(daten.bundle);
  const shortcuts = Bundle.createShortcutController({
    state: { shortcutFilter: "alle", course: { kursMode: false } },
    elements: {
      shortcutsModal: dialog,
      shortcutsSearch: suche,
      shortcutsChips: finde("[data-shortcuts-chips]"),
      shortcutsList: finde("[data-shortcuts-liste]")
    },
    escapeHtml,
    normalizeSearch: (wert) => wert.toLowerCase(),
    openModal: (modal, fokus) => { modal.showModal(); fokus.focus(); },
    closeModal: (modal) => modal.close(),
    insertTemplate: (code) => editor.insertTemplate(code),
    insertText: (code) => editor.insertText(code),
    focusEditor: () => editor.focus(),
    scheduleAutoUpdate: () => {}
  });
  editor = Bundle.create(host, {
    isolated: true,
    shortcuts: Bundle.SHORTCUTS.filter((eintrag) => !eintrag.tags.includes("kurs")),
    onShortcut: shortcuts.openShortcutFromEditor,
    onInput: () => melden("Ungespeicherte Änderungen"),
    onSave: speichern,
    onRender: vorschauOeffnen,
    onStats: ({ lines, words }) => { finde("#blatt-statistik").textContent = `${lines} Zeilen · ${words} Wörter`; }
  });
  editor.setAriaLabel("Arbeitsblatt-Quelltext");
  editor.setText(daten.inhalt);
  gespeichert = editor.getText();      // CodeMirror vereinheitlicht Zeilenenden

  suche.addEventListener("input", shortcuts.renderShortcutsList);
  finde("[data-blatt-shortcuts]").addEventListener("click", shortcuts.openShortcutsModal);
  finde("[data-shortcuts-schliessen]").addEventListener("click", shortcuts.closeShortcutsModal);
  finde("[data-blatt-speichern]").addEventListener("click", speichern);
  vorschauKnopf.addEventListener("click", () => vorschau.hidden ? vorschauOeffnen() : vorschauZeigen(false));
  window.addEventListener("beforeunload", (ereignis) => { if (geaendert()) ereignis.preventDefault(); });
  melden("Bereit.");
}

const daten = finde("#blatt-daten");
finde("[data-blatt-drucken]")?.addEventListener("click", () => window.print());
if (daten) {
  editorStarten(JSON.parse(daten.textContent)).catch((fehler) => {
    finde("#blatt-status").textContent = `Editor nicht geladen: ${fehler.message}`;
    finde("#blatt-status").classList.add("fehler");
  });
}
