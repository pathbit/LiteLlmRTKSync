import { createHash } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';
import { mcpDestinations, renderMcpServer } from './mcp-adapters.mjs';
import { openMcpConfig, parseUniqueJson } from './mcp-config-editor.mjs';
import { isMcpServerId, mcpManifestPath, parseMcpManifest } from './mcp-manifest.mjs';

export const mcpStatePath = '.pbai4devs/mcp/managed.local.json';

const digest = text => createHash('sha256').update(text).digest('hex');
const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const pathsFor = destination => [destination.path, ...(destination.alternatives ?? [])];

function parseState(bytes) {
  const files = new Map();
  if (bytes === null) return files;
  function invalid() {
    throw Object.assign(new Error('Invalid MCP ownership state.'), { code: 'E_MCP_STATE' });
  }
  let json;
  try { json = parseUniqueJson(decoder.decode(bytes)); } catch { invalid(); }
  if (json?.schemaVersion !== 1 || !object(json.files) || Object.keys(json).length !== 2) invalid();
  const allowed = new Set(mcpDestinations.flatMap(pathsFor));
  for (const [path, record] of Object.entries(json.files)) {
    if (!allowed.has(path) || !object(record)) invalid();
    const entries = new Map();
    for (const [id, hash] of Object.entries(record)) {
      if (!isMcpServerId(id) || typeof hash !== 'string' || !/^[a-f0-9]{64}$/.test(hash)) invalid();
      entries.set(id, hash);
    }
    files.set(path, entries);
  }
  return files;
}

function sameServer(client, actual, desired) {
  if (!object(actual) || !object(desired)) return false;
  if (!['claude', 'copilot'].includes(client)) return isDeepStrictEqual(actual, desired);
  function normalize(server) {
    const value = { ...server };
    if (server.command && (server.type === undefined || client === 'copilot' && server.type === 'local')) value.type = 'stdio';
    if (client === 'copilot') value.tools = server.tools ?? ['*'];
    if (Array.isArray(value.args) && !value.args.length) delete value.args;
    for (const key of ['headers', 'env']) {
      if (object(value[key]) && !Object.keys(value[key]).length) delete value[key];
    }
    return value;
  }
  return isDeepStrictEqual(normalize(actual), normalize(desired));
}

// Both installation and direct sync use this planner. Only the surrounding
// transaction reads the project, checks file/index changes and publishes writes.
export function planMcpSync({ read, clients }) {
  const inputs = new Map();
  const writes = new Map();
  const registrations = [];
  const conflicts = new Set();
  const issues = [];
  const cache = new Map();
  const observe = path => {
    if (!inputs.has(path)) inputs.set(path, read(path));
    return inputs.get(path);
  };
  const note = (code, path, id, client, blocking = false) => {
    issues.push({ code, path, ...(id ? { id } : {}), ...(client ? { client } : {}) });
    if (blocking) conflicts.add(path);
  };
  const manifest = parseMcpManifest(observe(mcpManifestPath));
  const initialState = observe(mcpStatePath);
  const previous = parseState(initialState);
  const next = new Map();
  const configured = Object.entries(manifest.servers);
  if (!configured.length && !previous.size) return { writes, inputs, conflicts, issues, registrations };
  const active = new Set(typeof clients === 'function' ? clients() : clients);
  const supported = new Set(mcpDestinations.flatMap(destination => destination.clients));
  const selectedFor = (server, client) => active.has(client) && (!server.clients || server.clients.includes(client));
  for (const [id, server] of configured) {
    for (const client of active) if (selectedFor(server, client) && !supported.has(client)) {
      note('mcp-client-unsupported', mcpManifestPath, id, client);
    }
  }

  function load(path, format, key, allowBare = false) {
    const cacheKey = JSON.stringify([path, format, key, allowBare, writes.has(path)]);
    if (cache.has(cacheKey)) return cache.get(cacheKey);
    let editor = null;
    try {
      const bytes = writes.get(path) ?? observe(path);
      editor = openMcpConfig(bytes === null ? null : decoder.decode(bytes), format, key, { allowBare });
    } catch (error) {
      if (!['E_MCP_CONFIG', 'ERR_ENCODING_INVALID_ENCODED_DATA'].includes(error.code)) throw error;
      note('mcp-config-invalid', path, null, null, true);
    }
    cache.set(cacheKey, editor);
    return editor;
  }

  // Resolve the shared root configuration before clients for which it acts
  // as an overlay, including a root entry added by this very plan.
  const destinations = [...mcpDestinations].sort((left, right) => Number(Boolean(left.precedence)) - Number(Boolean(right.precedence)));
  const copilot = destinations.find(destination => destination.id === 'copilot');
  const shared = destinations.find(destination => destination.id === 'claude');
  const sharedConsumers = [...shared.clients, 'copilot'];
  const needsSharedRoot = configured.some(([, server]) => shared.clients.some(client => selectedFor(server, client)));
  const copilotUsesRoot = configured.some(([, server]) => selectedFor(server, 'copilot'))
    && (needsSharedRoot || observe(shared.path) !== null);
  for (const destination of destinations) {
    const candidates = pathsFor(destination);
    const desired = new Map();
    for (const [id, server] of configured) {
      const client = destination.clients.find(client => selectedFor(server, client))
        ?? (destination === shared && copilotUsesRoot && selectedFor(server, 'copilot')
          && (!server.clients || shared.clients.every(id => server.clients.includes(id))) ? 'copilot' : null);
      if (!client) continue;
      if (destination === shared && server.clients) {
        const excluded = sharedConsumers.find(id => active.has(id) && !server.clients.includes(id));
        if (excluded) {
          note('mcp-scope-shared', destination.path, id, excluded, true);
          continue;
        }
      }
      try { desired.set(id, renderMcpServer(destination, server, client)); }
      catch (error) {
        if (error.code !== 'E_MCP_UNSUPPORTED') throw error;
        if (destination.id === 'vscode') {
          // The editor is an additional Copilot surface. Keep the native CLI
          // projection when a setting cannot be represented by the editor.
          const editor = observe(destination.path) === null ? null : load(destination.path, destination.format, destination.key);
          const existing = editor?.entryText(id);
          const humanEntry = existing != null && digest(existing) !== previous.get(destination.path)?.get(id);
          note('mcp-server-unsupported', destination.path, id, client, humanEntry);
        } else note('mcp-server-unsupported', destination.path, id, client, true);
      }
    }
    if (!desired.size && !candidates.some(path => previous.has(path))) continue;
    const existing = candidates.filter(path => observe(path) !== null);
    const preferred = existing.at(-1) ?? destination.path;
    const editors = new Map(candidates.filter(path => path === preferred || existing.includes(path))
      .map(path => [path, load(path, destination.format, destination.key, destination.allowBare)]));
    if ([...editors.values()].some(value => !value)) continue;
    if (destination === shared && desired.size && existing.length) {
      const editor = editors.get(shared.path);
      const bare = load(shared.path, shared.format, shared.key, true);
      if (!bare) continue;
      if ([...bare.entries.keys()].some(id => !editor.entries.has(id))) {
        // Adding the named map would make the flat Copilot map invisible.
        note('mcp-config-shadowed', shared.path, null, 'copilot', true);
        continue;
      }
    }
    if (destination.id === 'opencode' && desired.size) {
      for (const path of existing) {
        const legacy = load(path, destination.format, ['mcp']);
        for (const id of desired.keys()) {
          if (id !== 'servers' && id !== 'timeout' && legacy?.entries.has(id)) {
            note('mcp-entry-shadowed', path, id, 'opencode', true);
            desired.delete(id);
          }
        }
      }
    }

    for (const shadow of destination.shadowed ?? []) {
      if (!desired.size || editors.get(preferred).entries.size) continue;
      if (observe(shadow.path) === null) continue;
      const other = load(shadow.path, shadow.format ?? 'json', shadow.key);
      if (other?.entries.size) note('mcp-config-shadowed', shadow.path, null, destination.clients[0], true);
    }
    const choices = new Map();
    const overlay = destination.precedence?.find(({ path }) => writes.has(path) || observe(path) !== null);
    for (const [id, proposed] of desired) {
      if (overlay) {
        const other = load(overlay.path, overlay.format, overlay.key, overlay.allowBare);
        const scope = manifest.servers[id].clients;
        if (scope && shared.clients.some(client => active.has(client) && !scope.includes(client))) {
          note('mcp-scope-shared', overlay.path, id, destination.clients[0], true);
        } else if (other && !sameServer('copilot', other.entries.get(id), proposed)) {
          note('mcp-entry-shadowed', overlay.path, id, destination.clients[0], true);
        }
        continue;
      }
      const containing = [...editors].filter(([, editor]) => editor.entries.has(id));
      const effective = containing.at(-1)?.[0] ?? preferred;
      if (containing.length > 1 && containing.some(([, editor]) => !sameServer(destination.id, editor.entries.get(id), proposed))) {
        note('mcp-entry-shadowed', effective, id, destination.clients[0], true);
        continue;
      }
      choices.set(id, effective);
    }

    for (const [path, editor] of editors) {
      const owned = previous.get(path) ?? new Map();
      const changes = new Map();
      const retained = new Map();
      for (const [id, hash] of owned) {
        const lexeme = editor.entryText(id);
        if (lexeme === null) continue;
        if (digest(lexeme) !== hash) {
          note('mcp-entry-edited', path, id, null, choices.get(id) === path && !sameServer(destination.id, editor.entries.get(id), desired.get(id)));
        } else if (choices.get(id) !== path) {
          changes.set(id, null);
        } else {
          retained.set(id, hash);
        }
      }
      for (const [id, selectedPath] of choices) {
        if (selectedPath !== path) continue;
        const proposed = desired.get(id);
        if (sameServer(destination.id, editor.entries.get(id), proposed)) continue;
        if (editor.entries.has(id) && !retained.has(id)) {
          note('mcp-entry-conflict', path, id, null, true);
          continue;
        }
        changes.set(id, proposed);
      }
      if (changes.size) {
        try {
          const content = editor.update(changes);
          const check = openMcpConfig(content, destination.format, destination.key, { allowBare: destination.allowBare });
          for (const [id, value] of changes) {
            if (value === null) retained.delete(id);
            else {
              retained.set(id, digest(check.entryText(id)));
              if (['claude', 'opencode'].includes(destination.id) && selectedFor(manifest.servers[id], destination.id)) {
                registrations.push({ client: destination.id, id, entry: value });
              }
            }
          }
          writes.set(path, Buffer.from(content));
        } catch (error) {
          if (error.code !== 'E_MCP_CONFIG') throw error;
          note('mcp-config-edit-unverified', path, null, null, true);
        }
      }
      if (retained.size) next.set(path, retained);
    }
  }
  // Copilot uses the entire root file in place of .github/mcp.json.
  // Keep unrelated user entries usable before introducing that precedence.
  if (writes.has(shared.path) && observe(shared.path) === null && observe(copilot.path) !== null) {
    const root = load(shared.path, shared.format, shared.key);
    const lower = load(copilot.path, copilot.format, copilot.key, copilot.allowBare);
    for (const [id, entry] of lower?.entries ?? []) {
      if (digest(lower.entryText(id)) === previous.get(copilot.path)?.get(id)) continue;
      if (!sameServer('copilot', root?.entries.get(id), entry)) note('mcp-entry-shadowed', copilot.path, id, 'copilot', true);
    }
    if (conflicts.has(copilot.path)) {
      writes.delete(shared.path);
      next.delete(shared.path);
    }
  }
  if (initialState || next.size) {
    const content = Buffer.from(JSON.stringify({
      schemaVersion: 1,
      files: Object.fromEntries([...next].sort(([a], [b]) => a.localeCompare(b)).map(([path, entries]) =>
        [path, Object.fromEntries([...entries].sort(([a], [b]) => a.localeCompare(b)))])),
    }, null, 2) + '\n');
    if (!initialState?.equals(content)) writes.set(mcpStatePath, content);
  }
  return { writes, inputs, conflicts, issues, registrations };
}
