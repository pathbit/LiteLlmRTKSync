// The one SCRIPT.conf contract for the selector and the catalog.
export function parseScriptConfig(text) {
  const entries = text.split(/\r?\n/).map(line => line.trim()).filter(line => line && !line.startsWith('#'));
  if (entries.length !== 1 || !/^executor\s*=\s*(node|playwright-mcp)$/.test(entries[0])) {
    throw new Error('SCRIPT.conf needs exactly one entry: executor=node or executor=playwright-mcp.');
  }
  return entries[0].split('=')[1].trim();
}
