// Der Server prüft die Auswahl beim Vergeben erneut. Keine Testwerte im Browserspeicher.
(() => {
  const root = document.querySelector(".ls");
  const matrix = root.querySelector("#ls-matrix");
  if (matrix) {
    const button = root.querySelector("#ls-switch");
    button.hidden = false;
    matrix.querySelector("summary").hidden = true;
    const toggle = () => {
      button.textContent = matrix.open ? "Balken anzeigen" : "Kürzel anzeigen";
      root.querySelector("#ls-chart").hidden = matrix.open;
    };
    button.onclick = () => { matrix.open = !matrix.open; toggle(); };
    toggle();
  }

  const filter = root.querySelector("#ls-filter");
  if (filter) {
    const area = filter.querySelector("#ls-area");
    const level = filter.querySelector("#ls-level");
    const groups = [...root.querySelectorAll(".ls-group")];
    const query = new URLSearchParams(location.search);
    const names = new Map(groups.map(g => [g.dataset.index, g.dataset.name]));
    for (const [index, title] of names) area.add(new Option(title, index));
    if (names.has(query.get("bereich"))) area.value = query.get("bereich");
    function selectGroup() {
      for (const g of groups) {
        g.hidden = g.dataset.index !== area.value || g.dataset.stage !== level.value;
        g.open = !g.hidden;
        g.querySelector("summary").hidden = true;
      }
    }
    function selectArea(stage) {
      level.replaceChildren();
      for (const {dataset} of groups) {
        if (dataset.index === area.value) {
          level.add(new Option(dataset.label, dataset.stage, false, dataset.stage === stage));
        }
      }
      selectGroup();
    }
    function remember() {
      const url = new URL(location.href);
      url.searchParams.set("bereich", area.value);
      url.searchParams.set("stufe", level.value);
      history.replaceState(null, "", url);
    }
    area.onchange = () => { selectArea(); remember(); };
    level.onchange = () => { selectGroup(); remember(); };
    selectArea(query.get("stufe"));
    root.querySelectorAll(".ls-area").forEach(h => { h.hidden = true; });
    filter.hidden = false;
  }

  const dialog = root.querySelector("dialog");
  for (const form of root.querySelectorAll(".ls-plan")) {
    const submit = form.querySelector('[type="submit"]');
    if (!submit) continue;
    const retention = form.querySelector('input[name="verlauf"]');
    const daily = form.querySelector('input[name="tageswerte"]');
    function updateRetention() {
      daily.disabled = !retention.checked;
      if (daily.disabled) daily.checked = false;
      daily.closest("label").hidden = daily.disabled;
    }
    retention.addEventListener("change", updateRetention);
    updateRetention();
    const all = form.querySelector(".ls-all");
    const people = [...form.querySelectorAll('input[name="ziel"]')];
    const unassigned = people.filter(i => !i.dataset.vergeben);
    const onlyUnassigned = () => people.every(i => i.checked === !i.dataset.vergeben);
    const exercises = [...form.querySelectorAll('input[name="pos"]')];
    function update() {
      const n = form.dataset.alias ? 1 : people.filter(i => i.checked).length;
      const m = exercises.filter(i => i.checked).length;
      form.querySelector("output").textContent =
        n + (n === 1 ? " Kind" : " Kinder") + " · " + m + (m === 1 ? " Übung" : " Übungen");
      submit.disabled = !n || !m;
      if (all) {
        all.hidden = !n && !unassigned.length;
        all.textContent = !unassigned.length || onlyUnassigned() ? "Alle abwählen" :
          unassigned.length === people.length ? "Alle auswählen" : "Nur offene auswählen";
      }
    }
    if (typeof dialog.showModal !== "function") continue;
    if (all) {
      all.onclick = () => {
        const check = !onlyUnassigned();
        people.forEach(i => { i.checked = check && !i.dataset.vergeben; });
        update();
      };
    }
    const action = submit.textContent;
    submit.textContent = "Auftrag prüfen →";
    form.onchange = update;
    update();
    form.onsubmit = event => {
      event.preventDefault();
      update();
      if (submit.disabled) return;
      const alias = i => i.closest("label").querySelector("b").textContent;
      const selected = people.filter(i => i.checked).map(alias);
      const repeated = people.filter(i => i.checked && i.dataset.vergeben).map(alias);
      const repeat = dialog.querySelector(".ls-repeat");
      repeat.hidden = !repeated.length;
      repeat.textContent = repeated.length ? "Erneuter Auftrag für " + repeated.join(", ") : "";
      dialog.querySelector(".ls-recipients").textContent = form.dataset.alias || selected.join(", ");
      dialog.querySelector("h3").textContent = form.dataset.title;
      dialog.querySelector("ol").replaceChildren(...exercises.filter(i => i.checked).map(i => {
        const item = document.createElement("li");
        item.textContent = i.closest("label").querySelector("span").textContent;
        return item;
      }));
      const note = dialog.querySelector(".ls-retention");
      note.hidden = !retention?.checked;
      note.textContent = [retention, daily].filter(input => input.checked)
        .map(input => input.closest("label").textContent.trim()).join(". ");
      const confirm = dialog.querySelector(".ls-primary");
      confirm.textContent = action;
      confirm.disabled = false;
      confirm.onclick = () => {
        confirm.disabled = true;
        form.submit();
      };
      dialog.querySelector(".ls-edit").onclick = () => dialog.close();
      dialog.showModal();
    };
    form.querySelector(".ls-fallback").remove();
  }
})();
