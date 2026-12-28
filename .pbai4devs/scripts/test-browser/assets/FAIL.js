async (page) => {
  page.__agentsRequest = {
    fixtureHtml: '<!doctype html><html><body><h1>Expected failure</h1><script>console.error("test error")</script></body></html>',
    viewports: [{ width: 1280, height: 800 }],
    steps: [{ action: 'visible', role: 'heading', name: 'Expected failure' }]
  };
  return { fixture: 'failure-ready', expected: 'passed=false', next: '.pbai4devs/scripts/test-browser/SCRIPT.js' };
}
