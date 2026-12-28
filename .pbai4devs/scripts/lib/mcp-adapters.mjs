// Each project file has one format and one server map. Alternate OpenCode
// paths are ordered by increasing priority.
export const mcpDestinations = Object.freeze([
  { id: 'claude', path: '.mcp.json', format: 'json', key: ['mcpServers'], clients: ['claude', 'minimax'] },
  { id: 'codex', path: '.codex/config.toml', format: 'toml', key: ['mcp_servers'], clients: ['codex'] },
  { id: 'cursor', path: '.cursor/mcp.json', format: 'jsonc', key: ['mcpServers'], clients: ['cursor'] },
  {
    id: 'copilot', path: '.github/mcp.json', format: 'json', key: ['mcpServers'], clients: ['copilot'],
    allowBare: true, precedence: [{ path: '.mcp.json', format: 'json', key: ['mcpServers'], allowBare: true }],
  },
  { id: 'vscode', path: '.vscode/mcp.json', format: 'jsonc', key: ['servers'], clients: ['copilot'] },
  {
    id: 'opencode', path: 'opencode.json', format: 'jsonc', key: ['mcp', 'servers'], clients: ['opencode'],
    alternatives: ['opencode.jsonc', '.opencode/opencode.json', '.opencode/opencode.jsonc'],
  },
  { id: 'antigravity', path: '.agents/mcp_config.json', format: 'json', key: ['mcpServers'], clients: ['antigravity'] },
  {
    id: 'zcode', path: '.zcode/config.json', format: 'json', key: ['mcp', 'servers'], clients: ['zcode'],
    shadowed: [{ path: '.agents/mcp.json', key: ['mcpServers'] }],
  },
  { id: 'kimi', path: '.kimi-code/mcp.json', format: 'json', key: ['mcpServers'], clients: ['kimi'] },
  {
    id: 'mimo', path: '.mimocode/mimocode.json', format: 'jsonc', key: ['mcp'], clients: ['mimo'],
    alternatives: ['.mimocode/mimocode.jsonc'],
  },
]);

const reference = /^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$/;
const bearer = /^Bearer \$\{([A-Za-z_][A-Za-z0-9_]*)\}$/i;
const interpolations = {
  claude: name => '${' + name + '}',
  copilot: name => '${' + name + '}',
  cursor: name => '${env:' + name + '}',
  vscode: name => '${env:' + name + '}',
  opencode: name => '{env:' + name + '}',
  mimo: name => '{env:' + name + '}',
};
const toolFields = { codex: 'enabled_tools', antigravity: 'enabledTools', kimi: 'enabledTools', copilot: 'tools' };

function unsupported(field) {
  throw Object.assign(new Error(`MCP field cannot be represented by this client: ${field}.`), { code: 'E_MCP_UNSUPPORTED' });
}

function interpolate(value, dialect, field) {
  const variables = /\$\{([A-Za-z_][A-Za-z0-9_]*)\}/g;
  if (/\{(?:env|file):/.test(value) || value.replace(variables, '').includes('${')) unsupported(field);
  return value.replace(variables, (_match, name) => {
    if (!dialect) unsupported(field);
    return dialect(name);
  });
}

function mappedVariables(values, dialect, field) {
  return Object.fromEntries(Object.entries(values || {}).map(([key, value]) => [key, interpolate(value, dialect, field)]));
}

function processVariables(server, id) {
  const argumentsList = (server.args || []).map(value => interpolate(value, interpolations[id], 'args'));
  const result = { command: interpolate(server.command, interpolations[id], 'command') };
  if (argumentsList.length) result.args = argumentsList;
  return result;
}

function renderStdio(server, id) {
  const process = processVariables(server, id);
  const entries = Object.entries(server.env || {});
  if (id === 'codex') {
    const inherited = [], explicit = [];
    for (const [key, value] of entries) {
      const variable = reference.exec(value)?.[1];
      if (!variable) explicit.push([key, interpolate(value, undefined, 'env')]);
      else if (key === variable) inherited.push(variable);
      else unsupported('env');
    }
    if (explicit.length) process.env = Object.fromEntries(explicit);
    if (inherited.length) process.env_vars = inherited;
    return process;
  }
  const env = mappedVariables(server.env, interpolations[id], 'env');
  if (id === 'opencode' || id === 'mimo') {
    return { type: 'local', command: [process.command, ...(process.args || [])], ...(entries.length ? { environment: env } : {}) };
  }
  if (entries.length) process.env = env;
  return ['claude', 'copilot', 'cursor', 'vscode'].includes(id) ? { type: 'stdio', ...process } : process;
}

function renderHttp(server, id) {
  const result = id === 'antigravity' ? { serverUrl: server.url } : { url: server.url };
  const headers = [], inherited = [];
  for (const [key, value] of Object.entries(server.headers || {})) {
    const authorization = key.toLowerCase() === 'authorization';
    const bearerVariable = authorization ? bearer.exec(value)?.[1] : undefined;
    const variable = id === 'codex' ? reference.exec(value)?.[1] : undefined;
    if (bearerVariable && (id === 'codex' || id === 'kimi')) {
      result[id === 'codex' ? 'bearer_token_env_var' : 'bearerTokenEnvVar'] = bearerVariable;
    } else if (variable) inherited.push([key, variable]);
    else headers.push([key, interpolate(value, interpolations[id], 'headers')]);
  }
  if (headers.length) result[id === 'codex' ? 'http_headers' : 'headers'] = Object.fromEntries(headers);
  if (inherited.length) result.env_http_headers = Object.fromEntries(inherited);
  if (id === 'opencode' || id === 'mimo') return { type: 'remote', ...result };
  return ['claude', 'copilot', 'vscode'].includes(id) ? { type: 'http', ...result } : result;
}

// Receives a validated server declaration. References remain placeholders
// or variable names in every output.
export function renderMcpServer(destination, server) {
  const { id } = destination;
  if (!mcpDestinations.some(item => item.id === id)) unsupported('client');
  if (server.type !== 'stdio' && server.type !== 'http') unsupported('type');
  const result = server.type === 'stdio' ? renderStdio(server, id) : renderHttp(server, id);
  const tools = server.tools;
  if (id === 'copilot') result.tools = tools ? [...tools] : ['*'];
  else if (tools && !(tools.length === 1 && tools[0] === '*')) {
    if (!Object.hasOwn(toolFields, id)) unsupported('tools');
    result[toolFields[id]] = [...tools];
  }
  return result;
}
