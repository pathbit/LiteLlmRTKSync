import { spawnSync } from 'node:child_process';
import { lstatSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { findNpmCli, npmPackEntries } from '../lib/npm.mjs';

const packageName = '@pathbit/agentdevkit';
const hubPrefix = '.pbai4devs/';
// legacy-name: espelhos.conf and estado/ are local files of earlier versions.
const localHubPaths = /^(?:(?:mirrors\.conf|espelhos\.conf|(?:catalog|skills|agents|rules)\.json)$|estado\/|state\/(?!README\.md$))/i;

export function listPackageHubFiles(root) {
  const manifest = join(root, 'package.json');
  if (!lstatSync(manifest).isFile()) throw new Error('The package manifest must be a regular file.');
  const metadata = JSON.parse(readFileSync(manifest, 'utf8'));
  if (metadata?.name !== packageName) throw new Error('--source-only requires the AgentDevKit package sources.');
  const npm = findNpmCli();
  if (!npm) throw new Error('--source-only requires npm.');
  const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => !/^(?:npm_|node_options$|node_test_context$)/i.test(key)));
  const result = spawnSync(process.execPath, [npm, 'pack', '--dry-run', '--json', '--offline',
    '--ignore-scripts', '--workspaces=false', '--logs-max=0', '--no-update-notifier'], {
    cwd: root, env, encoding: 'utf8', timeout: 120000, maxBuffer: 16 * 1024 * 1024, windowsHide: true,
  });
  if (result.error || result.status !== 0) {
    throw new Error('Could not list the publishable sources.', { cause: result.error });
  }
  const entries = npmPackEntries(result.stdout);
  if (entries.length !== 1 || entries[0]?.name !== packageName || !Array.isArray(entries[0].files)) {
    throw new Error('Invalid package inventory.');
  }
  const files = new Set();
  for (const entry of entries[0].files) {
    const path = entry?.path;
    if (typeof path !== 'string' || /[\\\x00-\x1f:]/.test(path) || path.split('/').some(part => !part || part === '.' || part === '..')) {
      throw new Error('Invalid path in the package inventory.');
    }
    if (path.startsWith(hubPrefix) && !localHubPaths.test(path.slice(hubPrefix.length))) files.add(path);
  }
  if (!files.size) throw new Error('The package inventory has no hub sources.');
  return [...files].sort();
}
