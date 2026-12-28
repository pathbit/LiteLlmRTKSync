async (page) => {
  page.__agentsRequest = {
    fixtureHtml: '<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Agent check</title></head><body><main><h1>Agent check</h1><form><label>Name<input name="person" required></label><button type="submit">Confirm</button></form><p role="status" data-testid="result"></p></main><script>document.querySelector("form").onsubmit=e=>{e.preventDefault();document.querySelector("[role=status]").textContent="Hello, "+e.target.person.value}</script></body></html>',
    title: 'Agent check',
    steps: [
      { action: 'visible', role: 'heading', name: 'Agent check' },
      { action: 'fill', label: 'Name', value: 'Agent' },
      { action: 'click', role: 'button', name: 'Confirm' },
      { action: 'text', testId: 'result', value: 'Hello, Agent' }
    ]
  };
  return { fixture: 'ready', next: '.pbai4devs/scripts/test-browser/SCRIPT.js' };
}
