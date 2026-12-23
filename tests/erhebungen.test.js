const assert = require("node:assert/strict");
const test = require("node:test");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

test("Excel-Zeile bleibt lokal und übernimmt ausschließlich die fünf Punktspalten", () => {
  let paste;
  const status = {};
  const form = {addEventListener: (type, callback) => { paste = callback; }};
  const document = {querySelector: id => id === "#erhebung" ? form : status};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,
    "../src/classroom_frontend/static/classroom-erhebungen.js"), "utf8"), {document});
  const fields = [4, 4, 4, 14, 14].map(max => ({max, value: ""}));
  const row = {querySelectorAll: () => fields, querySelector: () => ({textContent: "Igel"})};
  const target = {matches: () => true, closest: () => row};
  function insert(text) {
    let prevented = false;
    paste({target, clipboardData: {getData: () => text}, preventDefault() { prevented = true; }});
    return prevented;
  }
  assert.equal(insert("4"), false);
  const line = "0\tText\t1\t\t3\t\t\t14\t\t\t8";
  assert.ok(insert(line + "\r\n"));
  assert.match(status.textContent, /Igel/);
  assert.doesNotMatch(status.textContent, /Text/);
  for (const bad of [line + "\n" + line, "0\t2", "\tLücken\t\tLücken\t\tLücken\t\t\tStufe 1a\t\t", line.replace("14", "15"),
                     line.replace("14", ""), line.replace("14", "=3+4")]) {
    assert.ok(insert(bad));
    assert.deepEqual(fields.map(f => f.value), ["0", "1", "3", "14", "8"]);
    assert.doesNotMatch(status.textContent, /für Igel/);
  }
});
