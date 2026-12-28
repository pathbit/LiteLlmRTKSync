import { spawnSync } from 'node:child_process';
import { accessSync, constants, lstatSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, statSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { delimiter, dirname, isAbsolute, join, relative, sep } from 'node:path';
import { isDeepStrictEqual } from 'node:util';
import { openMcpConfig } from './mcp-config-editor.mjs';
import { isMcpServerId } from './mcp-manifest.mjs';
import { createPrivateRecoveryDirectory } from './recovery-privacy.mjs';

const drivers = new Map([
  ['claude', {
    path: '.mcp.json', key: ['mcpServers'],
    args: (id, entry) => ['mcp', 'add-json', '--scope', 'project', id, JSON.stringify(entry)],
  }],
  ['opencode', {
    path: 'opencode.json', key: ['mcp', 'servers'],
    args(id, entry) {
      const args = ['mcp', 'add'];
      if (entry.type === 'remote') {
        args.push('--url', entry.url);
        for (const [name, value] of Object.entries(entry.headers ?? {})) args.push('--header', `${name}=${value}`);
        return [...args, id];
      }
      for (const [name, value] of Object.entries(entry.environment ?? {})) args.push('--env', `${name}=${value}`);
      return [...args, id, '--', ...entry.command];
    },
  }],
]);

function within(root, candidate) {
  const difference = relative(root, candidate);
  return !isAbsolute(difference) && difference !== '..' && !difference.startsWith(`..${sep}`);
}

function* ancestors(directory) {
  while (true) {
    yield directory;
    const parent = dirname(directory);
    if (parent === directory) return;
    directory = parent;
  }
}

function projectRoots(target) {
  const roots = new Set([realpathSync(target), realpathSync(process.cwd())]);
  for (const directory of [...roots]) {
    for (const ancestor of ancestors(directory)) {
      if (lstatSync(join(ancestor, '.git'), { throwIfNoEntry: false })) {
        roots.add(ancestor);
        break;
      }
    }
  }
  return [...roots];
}

function outsideProjects(roots, path) {
  return roots.every(root => !within(root, path));
}

function hasDependencies(path) {
  return path.toLowerCase().split(sep).includes('node_modules');
}

function executableFolders(roots) {
  const folders = new Set();
  for (const path of (process.env.PATH ?? '').split(delimiter)) {
    if (!isAbsolute(path) || hasDependencies(path) || !outsideProjects(roots, path)) continue;
    try {
      const directory = realpathSync(path);
      if (!hasDependencies(directory) && outsideProjects(roots, directory) && statSync(directory).isDirectory()) folders.add(directory);
    } catch { /* Only existing, verified directories participate in the search. */ }
  }
  return [...folders];
}

function findExecutable(name, folders, roots) {
  const filenames = process.platform === 'win32' ? [`${name}.exe`] : [name];
  for (const folder of folders) for (const filename of filenames) {
    try {
      const entry = join(folder, filename);
      const executable = realpathSync(entry);
      if (!outsideProjects(roots, executable) || !statSync(executable).isFile()) continue;
      // Allow a symlink from a global npm prefix but not a project dependency.
      const globalModules = join(dirname(folder), 'lib', 'node_modules');
      if (hasDependencies(executable) && !within(globalModules, executable)) continue;
      accessSync(executable, constants.X_OK);
      return executable;
    } catch { /* Missing or unverifiable executable. */ }
  }
}

function stagingBase(roots) {
  try {
    const base = realpathSync(tmpdir());
    if (!outsideProjects(roots, base)) return null;
    for (const directory of ancestors(base)) {
      for (const config of ['.git', '.mcp.json', '.claude', '.claude.json', 'opencode.json', 'opencode.jsonc', '.opencode']) {
        if (lstatSync(join(directory, config), { throwIfNoEntry: false })) return null;
      }
    }
    return base;
  } catch { return null; }
}

function stageEnvironment(profile, folders) {
  const env = {
    PATH: folders.join(delimiter),
    CLAUDE_CONFIG_DIR: join(profile, 'claude'),
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: '1',
    OPENCODE_DISABLE_AUTOUPDATE: 'true',
    OPENCODE_DISABLE_CLAUDE_CODE: 'true',
    OPENCODE_DISABLE_CLAUDE_CODE_PROMPT: 'true',
    OPENCODE_DISABLE_DEFAULT_PLUGINS: 'true',
  };
  for (const name of ['SystemRoot', 'SystemDrive', 'WINDIR', 'LANG', 'LC_ALL']) {
    if (process.env[name]) env[name] = process.env[name];
  }
  for (const name of ['CONFIG', 'DATA', 'STATE', 'CACHE']) env[`XDG_${name}_HOME`] = join(profile, name.toLowerCase());
  if (process.platform === 'win32') {
    env.APPDATA = join(profile, 'roaming');
    env.LOCALAPPDATA = join(profile, 'local');
  }
  return env;
}

function stagedEntry(file, key, id) {
  try {
    const info = lstatSync(file);
    if (!info.isFile() || info.size > 2 * 1024 * 1024) return undefined;
    return openMcpConfig(readFileSync(file, 'utf8'), 'json', key).entries.get(id);
  } catch (error) {
    if (!['ENOENT', 'ENOTDIR', 'E_MCP_CONFIG'].includes(error.code)) throw error;
    return undefined;
  }
}

// Build registrations in disposable projects before publishing the merged
// configuration. Only compare the entry written by the client. Its whole
// output file, user settings and stdout never enter the installation.
export function stageMcpRegistrations(registrations = [], target) {
  if (!registrations.length) return [];
  const asFile = ({ client, id }) => ({ client, id, method: 'file' });
  const roots = projectRoots(target);
  const base = stagingBase(roots);
  if (!base) return registrations.map(asFile);
  const folders = executableFolders(roots);
  const executables = new Map([...drivers.keys()].map(client => [client, findExecutable(client, folders, roots)]));
  if (registrations.every(({ client }) => !executables.get(client))) return registrations.map(asFile);
  const stage = mkdtempSync(join(base, 'agentdevkit-native-mcp-'));
  const privateStage = join(stage, 'isolated');
  const projects = new Map();
  try {
    try { createPrivateRecoveryDirectory(privateStage); }
    catch { return registrations.map(asFile); }
    return registrations.map(({ client, id, entry }) => {
      const driver = drivers.get(client);
      if (!driver || !isMcpServerId(id)) throw new Error('Invalid staged MCP registration.');
      const executable = executables.get(client);
      if (!executable) return asFile({ client, id });
      if (!projects.has(client)) {
        const cwd = join(privateStage, client, 'project');
        const profile = join(privateStage, client, 'profile');
        mkdirSync(cwd, { recursive: true });
        mkdirSync(join(profile, 'claude'), { recursive: true });
        projects.set(client, { cwd, env: stageEnvironment(profile, folders) });
      }
      const { cwd, env } = projects.get(client);
      const result = spawnSync(executable, driver.args(id, entry), {
        cwd, env, shell: false, windowsHide: true, timeout: 10000, killSignal: 'SIGKILL', stdio: 'ignore',
      });
      if (result.error || result.status !== 0) {
        executables.delete(client);
        return asFile({ client, id });
      }
      const actual = stagedEntry(join(cwd, driver.path), driver.key, id);
      return { client, id, method: isDeepStrictEqual(actual, entry) ? 'native' : 'file' };
    });
  } finally {
    rmSync(stage, { recursive: true, force: true });
  }
}
