import { adapters } from './adapters.mjs';
import { parseUniqueJson } from './mcp-config-editor.mjs';

export const mcpManifestPath = '.pbai4devs/mcp/servers.json';
export const mcpManifestMaxBytes = 1024 * 1024;

const clients = new Set(adapters.map(adapter => adapter.id));
const fields = new Set(['type', 'url', 'command', 'args', 'env', 'headers', 'clients', 'tools']);
const dangerousKeys = new Set(['__proto__', 'constructor', 'prototype']);
const environmentName = /^[A-Za-z_][A-Za-z0-9_]*$/;
const headerName = /^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/;
const authHeader = /auth|token|api[-_]?key|access[-_]?key|secret|password|credentials?|cookie/i;
const envReference = /^\$\{[A-Za-z_][A-Za-z0-9_]*\}$/;
const secretReference = /^(?:Bearer )?\$\{[A-Za-z_][A-Za-z0-9_]*\}$/;
const validString = value => typeof value === 'string' && !/[\x00\p{Cs}]/u.test(value);
const nonemptyString = value => validString(value) && value.trim().length > 0;
const plainObject = value => value !== null && typeof value === 'object' && Object.getPrototypeOf(value) === Object.prototype;

function configError(detail) {
  throw Object.assign(new Error(`${mcpManifestPath}: ${detail}`), { code: 'E_MCP_CONFIG' });
}

export const isMcpServerId = id => typeof id === 'string' && /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(id)
  && !dangerousKeys.has(id);

function parseJsonInput(content) {
  if (typeof content !== 'string' && !Buffer.isBuffer(content)) configError('Expected a UTF-8 JSON file.');
  if (Buffer.byteLength(content) > mcpManifestMaxBytes) configError('JSON file exceeds the MCP configuration size limit.');
  try {
    const text = typeof content === 'string' ? content : new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(content);
    return parseUniqueJson(text);
  } catch {
    configError('Expected valid UTF-8 JSON with unique keys.');
  }
}

function validUrl(value) {
  if (typeof value !== 'string' || !/^https?:\/\//i.test(value) || /[\s\\\p{Cc}\p{Cs}]/u.test(value)) return false;
  try {
    const url = new URL(value);
    return Boolean(url.hostname) && !url.username && !url.password && !url.hash
      && ![...url.searchParams.keys()].some(name => authHeader.test(name));
  } catch { return false; }
}

function validateNames(value, valid, detail) {
  if (!Array.isArray(value) || !value.every(valid) || new Set(value).size !== value.length) configError(detail);
}

export function validateMcpServer(server) {
  if (!plainObject(server) || Object.keys(server).some(key => !fields.has(key))) configError('Invalid server fields.');
  if (server.type === 'http') {
    if (!validUrl(server.url) || ['command', 'args', 'env'].some(key => Object.hasOwn(server, key))) {
      configError('HTTP servers need a valid HTTP(S) URL without embedded credentials.');
    }
    if (Object.hasOwn(server, 'headers')) {
      if (!plainObject(server.headers)) configError('HTTP headers must be an object.');
      const names = new Set();
      for (const [name, value] of Object.entries(server.headers)) {
        const normalized = name.toLowerCase();
        if (!headerName.test(name) || dangerousKeys.has(name) || !validString(value) || /[\r\n]/.test(value)
          || names.has(normalized)) configError('Invalid or duplicate HTTP header.');
        if (authHeader.test(name) && !secretReference.test(value)) {
          configError('Authentication headers must use an environment variable reference.');
        }
        names.add(normalized);
      }
    }
  } else if (server.type === 'stdio') {
    if (!nonemptyString(server.command) || /[\p{Cc}]/u.test(server.command)
      || ['url', 'headers'].some(key => Object.hasOwn(server, key))) {
      configError('Stdio servers need an executable command.');
    }
    if (Object.hasOwn(server, 'args') && (!Array.isArray(server.args) || !server.args.every(validString))) {
      configError('Stdio arguments must be an array of strings.');
    }
    if (Object.hasOwn(server, 'env') && (!plainObject(server.env)
      || Object.entries(server.env).some(([name, value]) => !environmentName.test(name) || dangerousKeys.has(name) || !validString(value)))) {
      configError('Stdio environment must map variable names to strings.');
    }
    if (Object.entries(server.env ?? {}).some(([name, value]) => authHeader.test(name) && !envReference.test(value))) {
      configError('Sensitive environment variables must use an environment variable reference.');
    }
  } else configError('Expected an HTTP or stdio server.');
  if (Object.hasOwn(server, 'clients')) {
    validateNames(server.clients, client => clients.has(client), 'Server clients must use unique supported client IDs.');
  }
  if (Object.hasOwn(server, 'tools')) {
    validateNames(server.tools, nonemptyString, 'Server tools must use unique nonempty names.');
    if (server.tools.includes('*') && server.tools.length !== 1) configError('A wildcard tool filter must be used by itself.');
    if (server.tools.some(tool => /[\p{Cc}]/u.test(tool))) configError('Server tool names must not contain control characters.');
  }
  return server;
}

export function parseMcpServerDefinition(content) {
  return validateMcpServer(parseJsonInput(content));
}

export function parseMcpManifest(content) {
  if (content === null) return { schemaVersion: 1, servers: {} };
  const manifest = parseJsonInput(content);
  if (!plainObject(manifest) || manifest.schemaVersion !== 1 || Object.keys(manifest).length !== 2
    || !plainObject(manifest.servers)) {
    configError('Expected schemaVersion 1 and a servers object.');
  }
  for (const [id, server] of Object.entries(manifest.servers)) {
    if (!isMcpServerId(id)) configError('Invalid server ID.');
    validateMcpServer(server);
  }
  return manifest;
}
