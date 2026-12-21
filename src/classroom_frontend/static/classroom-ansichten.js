// Der Server rendert Vorschau und veröffentlichte Ansicht mit denselben Regeln.
const editor = document.getElementById('view-rules');
if (editor) {
  editor.addEventListener('change', () => editor.requestSubmit());
}
