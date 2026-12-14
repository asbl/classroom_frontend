const tasks = [[7, 5], [6, 9], [8, 3]];
const entries = [];
const form = document.querySelector('form');
const answer = form.querySelector('input');
const message = document.querySelector('[role=status]');
let reporter;
window.LA = { ext: { register(extension) { reporter = extension; } } };

function showTask() {
  const [left, right] = tasks[entries.length];
  document.querySelector('#frage').textContent = `${left} + ${right} =`;
  answer.value = '';
  answer.focus();
}

form.onsubmit = event => {
  event.preventDefault();
  const [left, right] = tasks[entries.length];
  const ok = answer.valueAsNumber === left + right;
  entries.push({ok, err: ok ? [] : ['SUMME_FALSCH']});
  message.textContent = ok ? 'Richtig!' : `Die Lösung ist ${left + right}.`;
  if (entries.length < tasks.length) return showTask();
  form.hidden = true;
  const correct = entries.filter(entry => entry.ok).length;
  message.textContent += ` ${correct} von ${tasks.length} richtig.`;
  reporter?.round({total: tasks.length, correct}, {round: {entries}});
};
showTask();
