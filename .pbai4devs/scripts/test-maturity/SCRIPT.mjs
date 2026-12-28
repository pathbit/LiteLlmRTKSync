#!/usr/bin/env node
import { createHash, randomUUID } from 'node:crypto';
import { copyFileSync, existsSync, lstatSync, mkdirSync, readFileSync, readdirSync, realpathSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { basename, dirname, isAbsolute, join, parse, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync } from 'node:child_process';
import { gitPathsOverlap } from '../lib/git-environment.mjs';
import { isMain, projectRoot, requireNode } from '../lib/runtime.mjs';
import { isGeneratedOutput } from '../lib/gitignore.mjs';
import { resourcePath, synchronize } from '../sync-agents/SCRIPT.mjs';
import { clientResourcePath } from '../lib/resource-path.mjs';
import { buildCatalog } from '../lib/catalog.mjs';
import { adapterManifest } from '../lib/adapters.mjs';
import { adapterManifestPath, currentManifestRow } from '../lib/adapter-manifest.mjs';
import { legacyManifest, legacyScenarios } from '../lib/legacy-names.mjs';
import { stateDirectory, stateFile as configurationFile } from '../lib/state-path.mjs';
import { nativePathBoundary } from '../lib/native-paths.mjs';
import { listPackageHubFiles } from './package-source.mjs';

const assets = join(dirname(fileURLToPath(import.meta.url)), 'assets');
const owner = 'test-maturity';
const marker = '.maturity-case.json';
const suiteMarker = '.maturity-suite.json';
const exampleOutputMarker = '.agentdevkit-example-output.json';
const generatedCatalogs = new Set(['.pbai4devs/catalog.json', '.pbai4devs/skills.json', '.pbai4devs/agents.json', '.pbai4devs/rules.json']);
const outputIgnore = '# Generated examples stay local.\n*\n';
const prepareResources = root => {
  const result = synchronize({ root, localIgnores: false, output: () => {} });
  if (result.exitCode !== 0) fail('Could not prepare the pointers of the example.');
};
const portable = value => value.split(sep).join('/');
const digest = value => createHash('sha256').update(value).digest('hex');
const fail = message => { throw new Error(message); };
const document = (title, body, metadata = '') => `---\ndescription: Synthetic maturity scenario.\nfixture: true\n${metadata}---\n\n# ${title}\n\n${body.trim()}\n`;
const write = (root, file, content) => { const path = join(root, file); mkdirSync(dirname(path), { recursive: true }); writeFileSync(path, content); return path; };
const json = file => JSON.parse(readFileSync(file, 'utf8'));
const stat = file => { try { return lstatSync(file); } catch (error) { if (['ENOENT', 'ENOTDIR'].includes(error.code)) return null; throw error; } };

function noLinks(root, target) {
  let current = root;
  for (const part of ['', ...relative(root, target).split(sep).filter(Boolean)]) {
    if (part) current = join(current, part);
    if (stat(current)?.isSymbolicLink()) fail(`A managed path cannot be a link: ${current}`);
  }
}

// The child binds its cwd to the verified parent directory. A swapped parent
// changes the inode or real path before the child can create the new directory.
const createDirectoryScript = `const fs=require('node:fs');
const [name,expected,dev,ino]=process.argv.slice(1);
const info=fs.statSync('.');
if(fs.realpathSync('.')!==expected || String(info.dev)!==dev || String(info.ino)!==ino) process.exit(73);
try { fs.mkdirSync(name, { mode: 0o700 }); } catch(error) { if(error.code==='EEXIST') process.exit(17); throw error; }
`;
function createChild(root, parent, name, { allowExisting = false } = {}) {
  if (!name || name === '.' || name === '..' || basename(name) !== name) fail('Invalid directory name.');
  noLinks(root, parent);
  const info = stat(parent);
  if (!info?.isDirectory() || info.isSymbolicLink()) fail('Invalid ancestor directory.');
  const canonical = realpathSync(parent), inside = relative(root, canonical);
  if (isAbsolute(inside) || inside === '..' || inside.startsWith(`..${sep}`)) fail('The ancestor directory is outside the project.');
  const env = { ...process.env }; delete env.NODE_TEST_CONTEXT;
  const result = spawnSync(process.execPath, ['-e', createDirectoryScript, name, canonical, String(info.dev), String(info.ino)], { cwd: canonical, env, encoding: 'utf8', timeout: 30000, windowsHide: true, shell: false });
  if (result.error || result.status !== 0 && !(allowExisting && result.status === 17)) fail(`Could not create an exclusive directory: ${result.error?.message || result.stderr?.trim() || result.status}`);
  noLinks(root, join(parent, name));
  const output = stat(join(parent, name));
  if (!output?.isDirectory() || output.isSymbolicLink()) fail('Invalid output directory.');
  return output;
}
function pathWithin(parent, child) {
  const rel = relative(parent, child);
  return rel === '' || (!isAbsolute(rel) && rel !== '..' && !rel.startsWith(`..${sep}`));
}

// The standard Darwin /var and /tmp aliases are canonicalized. A user-defined
// TMPDIR or explicit directory symlink is not trusted and remains forbidden.
function canonicalTemporaryAlias(path) {
  const requested = resolve(path), aliases = process.platform === 'darwin' ? ['/tmp', '/var'] : [];
  for (const alias of aliases) {
    if (!pathWithin(alias, requested)) continue;
    if (realpathSync(alias) !== `/private${alias}`) continue;
    return join(realpathSync(alias), relative(alias, requested));
  }
  return requested;
}

function cleanGitEnvironment() {
  const env = { ...process.env };
  for (const key of Object.keys(env)) if (/^GIT_/i.test(key)) delete env[key];
  delete env.NODE_TEST_CONTEXT;
  env.GIT_OPTIONAL_LOCKS = '0';
  return env;
}

// Synthetic child processes must never inherit a user's externally bound Git
// directory, index, or injected Git configuration.
function isolatedEnvironment() {
  const env = cleanGitEnvironment();
  // Synthetic child projects must not invoke a user's global fsmonitor hook.
  env.GIT_CONFIG_COUNT = '1';
  env.GIT_CONFIG_KEY_0 = 'core.fsmonitor';
  env.GIT_CONFIG_VALUE_0 = 'false';
  return env;
}

function assertNoBareGit(path) {
  for (let current = path; ; current = dirname(current)) {
    // A bare repository has no .git entry. Recognize its on-disk structure
    // even if a broken or spoofed Git executable reports “not a repository”.
    if (stat(join(current, 'HEAD')) && (stat(join(current, 'objects')) || (stat(join(current, 'config')) && stat(join(current, 'refs'))))) {
      fail(`The output cannot be inside a Git repository: ${path}`);
    }
    if (dirname(current) === current) break;
  }
}

function runGit(path, args, { allowMissing = false, input } = {}) {
  const env = { ...cleanGitEnvironment(), LC_ALL: 'C', LANG: 'C' };
  // Read-only queries must evaluate the user's effective ignore configuration.
  // Do not restore variables that select a different repository or index.
  for (const [key, value] of Object.entries(process.env)) {
    if (/^GIT_CONFIG_(?:GLOBAL|SYSTEM|NOSYSTEM|COUNT|PARAMETERS|KEY_\d+|VALUE_\d+)$/i.test(key)) env[key] = value;
  }
  const result = spawnSync('git', ['-c', 'core.fsmonitor=false', '-C', path, ...args], { env, input, encoding: 'utf8', timeout: 30000, maxBuffer: 64 * 1024 * 1024, windowsHide: true, shell: false });
  if (allowMissing && result.error?.code === 'ENOENT') return null;
  if (result.error || result.signal) fail(`Could not check Git for the output: ${result.error?.message || result.signal}`);
  return result;
}

function assertOutsideGit(path, { allowMissing = false } = {}) {
  // Inspect ancestry directly as well: Git can otherwise be influenced by
  // environment variables, ceiling directories, or malformed .git markers.
  assertNoBareGit(path);
  for (let current = path; ; current = dirname(current)) {
    if (stat(join(current, '.git'))) fail(`The output cannot be inside a Git repository: ${path}`);
    if (dirname(current) === current) break;
  }
  const result = runGit(path, ['rev-parse', '--git-dir'], { allowMissing });
  // Without Git, ancestry checks above are the best available evidence. Refuse
  // an explicitly bound worktree, whose repository can be outside this path.
  if (!result) {
    if (Object.entries(process.env).some(([name, value]) => /^(?:GIT_DIR|GIT_WORK_TREE)$/i.test(name) && value)) fail('Could not check Git with an externally defined worktree.');
    return;
  }
  if (result.status === 0) fail(`The output cannot be inside a Git repository: ${path}`);
  if (result.status !== 128 || !/not a git repository/i.test(result.stderr || '')) fail(`Could not check Git for the output: ${result.stderr?.trim() || result.status}`);
}

export function mayAliasPath(left, right, { root, platform = process.platform } = {}) {
  const a = left.split('/'), b = right.split('/');
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    if (a[i].normalize('NFD').toLowerCase() === b[i].normalize('NFD').toLowerCase()) continue;
    // Only rule out a match for ordinary ASCII components. Unicode case folds,
    // filesystem aliases, and unusual characters are conservatively ambiguous.
    const ordinary = part => /^[a-z0-9_.-]+$/i.test(part) && !part.endsWith('.');
    // On Windows even an ordinary ASCII name may be an arbitrary 8.3 alias.
    // A missing entry is distinct from an existing one only when their shared
    // parent is verified. Check each destination prefix so the helper can
    // establish that fact for an intermediate component.
    if (ordinary(a[i]) && ordinary(b[i])) {
      if (platform !== 'win32') return false;
      for (let length = 1; length <= b.length; length++) {
        if (!gitPathsOverlap(left, b.slice(0, length).join('/'), { root, platform, allowMissingTarget: true })) return false;
      }
      return true;
    }
  }
  return true;
}

function assertIgnoredOutput(parent, sourceRoot, outputRoot, expectedTop) {
  if (Object.entries(process.env).some(([key, value]) => /^GIT_INDEX_FILE$/i.test(key) && value)) fail('Local output does not allow an alternate Git index.');
  if (Object.entries(process.env).some(([key, value]) => /^(?:GIT_DIR|GIT_WORK_TREE|GIT_COMMON_DIR|GIT_CEILING_DIRECTORIES)$/i.test(key) && value)) fail('Local output does not allow an externally defined Git repository.');
  assertNoBareGit(parent);
  const repository = runGit(parent, ['rev-parse', '--show-toplevel']);
  let topName = repository.stdout.endsWith('\n') ? repository.stdout.slice(0, -1) : repository.stdout;
  if (process.platform === 'win32' && topName.endsWith('\r')) topName = topName.slice(0, -1);
  if (repository.status !== 0 || !topName) fail('Local output requires a valid Git repository.');
  const top = realpathSync.native(topName), gitMarker = stat(join(top, '.git'));
  if (!gitMarker || gitMarker.isSymbolicLink() || !pathWithin(top, sourceRoot) || !pathWithin(top, outputRoot) || (expectedTop && expectedTop !== top)) fail('Local output must stay in the same repository as the source.');
  const target = portable(relative(top, outputRoot));
  // Git needs a trailing slash to recognize an absent directory. Once the
  // output exists, check the directory itself without the slash: otherwise
  // its own .gitignore can mask removal of the project's protection.
  const ignoredTarget = stat(outputRoot) ? target : `${target}/`;
  const ignored = runGit(top, ['check-ignore', '--no-index', '--verbose', '-z', '--stdin'], { input: `${ignoredTarget}\0` });
  if (ignored.status !== 0 && ignored.status !== 1) fail(`Could not check the Git ignore rules: ${ignored.stderr?.trim() || ignored.status}`);
  if (ignored.status !== 0) fail(`Local output must be ignored by Git: ${outputRoot}`);
  const match = ignored.stdout.split('\0');
  if (match.length !== 5 || match[4] !== '' || !match[0] || !/^[1-9]\d*$/.test(match[1]) || !match[2] || match[2].startsWith('!') || match[3] !== ignoredTarget) fail('Invalid Git response while checking the ignore rules.');
  // The permitted root is relative to the project, which may itself be a
  // subdirectory of the Git worktree. Keep the full worktree-relative target
  // for comparison, including its project prefix.
  const projectRootName = portable(relative(sourceRoot, outputRoot)).split('/')[0];
  if (!/^(?:tmp|temp|\.agent-tests|examples)$/i.test(projectRootName)) fail('Invalid local output root.');
  // Filtering pathspecs can hide filesystem-specific Unicode aliases. Inspect
  // the whole index and fail closed when segment equivalence cannot be proved.
  const indexed = runGit(top, ['ls-files', '--cached', '-z']);
  if (indexed.status !== 0) fail('Could not check the Git index.');
  if (indexed.stdout && !indexed.stdout.endsWith('\0')) fail('Invalid Git response while checking the index.');
  if (indexed.stdout.split('\0').filter(Boolean).some(name => mayAliasPath(name, target, { root: top }))) fail(`Local output has files or ambiguous paths in the Git index: ${outputRoot}`);
  return top;
}

export const SCENARIOS = [
  { id: 'agents-only', title: 'Agents only', expected: 'preparation', complete: false, app: false, planning: 'none', note: 'Shared resources, with no product or application.' },
  { id: 'discovery', title: 'Product discovery', expected: 'discovery', complete: false, app: false, planning: 'draft', note: 'Draft PRD; no stack is started.' },
  { id: 'planned', title: 'Planned product', expected: 'planned', complete: false, app: false, planning: 'ready', note: 'PRD and design approved in the scenario, UX not applicable; no code yet.' },
  { id: 'initial-app', title: 'Initial application', expected: 'implementation', complete: false, app: true, planning: 'none', note: 'Working API, but an incomplete structure contract.' },
  { id: 'configured-app', title: 'Configured application', expected: 'configured', complete: true, app: true, planning: 'ready', configured: true, note: 'Complete structure and planning; real API tests.' },
  { id: 'maintenance', title: 'Application maintenance', expected: 'maintenance', complete: true, app: true, planning: 'ready', configured: true, released: true, note: 'Configured application with a synthetic published release.' },
  { id: 'legacy', title: 'Legacy application', expected: 'implementation', complete: false, app: true, planning: 'none', layout: 'legacy', note: 'Old folders, commands, and settings are preserved.' },
  { id: 'monorepo', title: 'Monorepo with two modules', expected: 'implementation', complete: false, app: true, planning: 'ready', layout: 'monorepo', note: 'Two modules and paths with spaces and accents; no src folder is forced on the root.' },
];

function manifest(root) {
  const state = join(root, stateDirectory(root), 'agentdevkit.json');
  // A project installed by an earlier version keeps its manifest until it is updated.
  const file = [adapterManifestPath, legacyManifest.path].map(path => join(root, path)).find(path => existsSync(path));
  if (file) return readFileSync(file, 'utf8').replaceAll('\r\n', '\n').split('\n').map(currentManifestRow).join('\n');
  return adapterManifest(root, { clients: existsSync(state) ? json(state).clients : ['none'] });
}

export function registeredRoots(root) {
  const names = manifest(root).split(/\r?\n/)
    .filter(line => /^(?:agent|gitignore)\|/.test(line)).map(line => line.split('|')[1]);
  for (const name of names) if (!/^\.[a-z0-9][a-z0-9.-]*$/i.test(name) || ['.git', '.pbai4devs', '.agent-tests'].includes(name.toLowerCase())) fail(`Invalid agent root: ${name}`);
  return [...new Set(names)];
}

export function resourceTargets(root, source, kind = 'skills') {
  const geminiPath = value => /^\.gemini(?:[\\/]|$)/i.test(value);
  const rows = manifest(root).split(/\r?\n/)
    .filter(line => line && !line.startsWith('#'))
    .map(line => line.split('|'))
    .filter(([type, target, primary]) => !geminiPath(target) && !(type === 'fallback' && geminiPath(primary)));
  const targets = [], suppressed = new Set();
  const rule = kind === 'rules' ? buildCatalog(root).catalog.rules.find(entry => entry.path === source) : undefined;
  for (const [type, fallback, primary, resource] of rows) {
    if (type !== 'fallback' || resource !== kind) continue;
    const primaryRow = rows.find(([entry, target]) => entry === 'agent' && target === primary);
    const fallbackRow = rows.find(([entry, target]) => entry === 'agent' && target === fallback);
    if (!primaryRow || !fallbackRow) fail(`Fallback without a client: ${fallback}`);
    const primaryFormat = rows.find(([entry, target, scope]) => entry === 'format' && target === primary && scope === kind)?.[3] || primaryRow[2] || 'grouped';
    const primaryTarget = `${primary}/${resourcePath(source, kind, primaryFormat)}`;
    const boundary = nativePathBoundary(root, primaryTarget, [], { preserveRootAliases: true });
    const info = boundary ? null : stat(join(root, primaryTarget));
    if (boundary || (info && !info.isFile())) {
      suppressed.add(primaryTarget);
      targets.push(`${fallback}/${resourcePath(source, kind, fallbackRow[2] || 'grouped')}`);
    }
  }
  for (const [type, agent, layout = 'grouped'] of rows) {
    if (type !== 'agent') continue;
    const override = rows.find(([entry, target, resource]) => entry === 'format' && target === agent && resource === kind)?.[3];
    if (override === 'none') continue;
    const format = override || layout;
    const defaultTarget = `${agent}/${resourcePath(source, kind, format)}`;
    const explicitMetadata = rows.some(([entry, target, origin, metadata]) => entry === 'native' && target === defaultTarget && origin === source && metadata);
    const relativeTarget = clientResourcePath(source, kind, format, agent, rule, explicitMetadata);
    if (relativeTarget === null) continue;
    const target = `${agent}/${relativeTarget}`;
    if (!suppressed.has(target)) targets.push(target);
  }
  for (const [type, target, origin] of rows) if (type === 'native' && origin === source) targets.push(target);
  return [...new Set(targets)];
}

function copyAllowed(relativePath, directory = false) {
  const parts = portable(relativePath).split('/');
  const name = parts.at(-1);
  if (parts[0] === '.pbai4devs' && ['bin', 'src', 'release', 'tests', 'DEVELOPMENT.md'].includes(parts[1])) return false;
  if (isGeneratedOutput(relativePath, directory)) return false;
  if (parts.some(part => ['.git', '.local', '.cache', 'node_modules', 'logs', '.agent-tests', '__pycache__', '.ssh', '.gnupg'].includes(part.toLowerCase()))) return false;
  if (/^\.playwright/i.test(name) || /\.log$/i.test(name) || name === '.DS_Store') return false;
  if (/^\.env(?:\.|$)/i.test(name) && !/^\.env\.(?:.*\.)?(?:example|sample|template)$/i.test(name)) return false;
  if (/^(?:\.?auth|\.?credentials|secrets?)(?:\.(?:jsonc?|json5|ya?ml|toml|ini|conf))?$/i.test(name)) return false;
  if (/^(?:\.netrc|\.npmrc|\.pypirc|id_(?:rsa|dsa|ecdsa|ed25519)(?:\.pub)?)$/i.test(name)) return false;
  if (/\.(?:pem|p12|pfx|key|jks|keystore)$/i.test(name) || /\.local\.(?:jsonc?|json5|ya?ml|toml|ini|conf)$/i.test(name)) return false;
  if (parts[0] === '.pbai4devs' && parts[1] === 'tools') {
    if (parts.length === 2) return true;
    if (parts.length === 3) return parts[2] === 'README.md' || !['bin', 'npm-cache'].includes(parts[2]);
    return parts.length === 4 && ['TOOL.json', 'SCRIPT.mjs', 'README.md'].includes(parts[3]);
  }
  if (parts[0] === '.pbai4devs' && parts[1] === 'external-skills') return parts.length === 2 || (parts.length === 3 && ['README.md', 'CATALOG.json'].includes(parts[2]));
  return true;
}

export function copyAgentStructure(sourceRoot, destination, { archiveCatalogs = false, archiveOverrides = new Set(), archiveEntrypoints = false, packageFiles } = {}) {
  const roots = packageFiles ? ['.pbai4devs'] : ['.pbai4devs', ...registeredRoots(sourceRoot)];
  const stateFile = packageFiles ? null : join(sourceRoot, stateDirectory(sourceRoot), 'agentdevkit.json');
  const stateInfo = stateFile ? stat(stateFile) : null;
  if (stateInfo && (!stateInfo.isFile() || stateInfo.isSymbolicLink())) fail('The installation state must be a regular file.');
  const installation = stateInfo ? json(stateFile) : null;
  if (stateInfo && (!installation || !installation.blocks || typeof installation.blocks !== 'object' || Array.isArray(installation.blocks))) fail('The installation state must record the managed blocks.');
  function managedEntry(name) {
    if (!installation) return false;
    const expected = installation.blocks[name];
    if (typeof expected !== 'string') return false;
    const content = readFileSync(join(sourceRoot, name), 'utf8');
    const begin = '<!-- BEGIN AGENTDEVKIT -->', end = '<!-- END AGENTDEVKIT -->';
    if (content.split(begin).length !== 2 || content.split(end).length !== 2) return false;
    const start = content.indexOf(begin), finish = content.indexOf(end);
    return finish > start && digest(content.slice(start, finish + end.length)) === expected;
  }
  const files = []; const entrypoints = {}; const omittedEntrypoints = []; const catalogSnapshots = []; const overriddenSnapshots = []; const seenSources = new Set(); let skipped = 0;
  function copy(file, targetFile = file, inventoried = false) {
    const source = join(sourceRoot, file);
    const item = stat(source);
    if (inventoried && !item?.isFile()) fail('The package inventory changed during the copy.');
    if (!item) return;
    if (!copyAllowed(file, item.isDirectory())) { skipped++; return; }
    if (item.isSymbolicLink()) fail(`The copy refuses symbolic links: ${file}`);
    if (item.isDirectory()) {
      mkdirSync(join(destination, targetFile), { recursive: true });
      for (const name of readdirSync(source).sort()) copy(join(file, name), join(targetFile, name));
    } else if (item.isFile()) {
      seenSources.add(portable(file));
      if (archiveCatalogs && generatedCatalogs.has(portable(file))) {
        targetFile = `.agent-tests/test-maturity/original-catalogs/${basename(file)}`;
        catalogSnapshots.push({ source: portable(file), snapshot: targetFile });
      } else if (archiveOverrides.has(portable(file))) {
        targetFile = `.agent-tests/test-maturity/original-files/${portable(file)}`;
        overriddenSnapshots.push({ source: portable(file), snapshot: targetFile });
      }
      const target = join(destination, targetFile); mkdirSync(dirname(target), { recursive: true }); copyFileSync(source, target); files.push(portable(targetFile));
    } else fail(`Not a regular file in the source: ${file}`);
  }
  if (packageFiles) {
    for (const file of packageFiles) {
      noLinks(sourceRoot, join(sourceRoot, file));
      copy(file, file, true);
    }
  } else {
    for (const file of [...roots, 'README.md', '.gitignore', '.gitattributes', '.editorconfig', '.dockerignore', '.env.example', '.env.sample', '.env.template', 'Makefile']) copy(file);
  }
  for (const name of packageFiles ? [] : ['AGENTS.md', 'CLAUDE.md', 'GEMINI.md']) {
    const installed = stat(join(sourceRoot, name));
    if (!installed) continue;
    if (installed.isSymbolicLink()) { omittedEntrypoints.push(name); skipped++; continue; }
    if (!installed.isFile()) fail(`An agent entry file must be a regular file: ${name}`);
    const template = `.pbai4devs/templates/entrypoints/${name}`;
    const selected = managedEntry(name) && stat(join(sourceRoot, template)) ? template : name;
    const info = stat(join(sourceRoot, selected));
    if (info && !info.isFile()) fail(`An agent entry file must be a regular file: ${selected}`);
    if (archiveEntrypoints && selected !== name) {
      const snapshot = `.agent-tests/test-maturity/original-files/${name}`;
      copy(name, snapshot); overriddenSnapshots.push({ source: name, snapshot });
    }
    copy(selected, name);
    if (info) entrypoints[name] = selected;
  }
  // A fixture can create files belonging to an unselected client; archive
  // those source files as well, without traversing symbolic-link ancestors.
  for (const path of packageFiles ? [] : archiveOverrides) if (!seenSources.has(path)) {
    noLinks(sourceRoot, join(sourceRoot, path));
    copy(path);
  }
  const sourceDigest = digest(files.map(file => `${file}\0${digest(readFileSync(join(destination, file)))}`).join('\n'));
  return { roots, copiedFiles: files.length, skipped, files, sourceDigest, entrypoints, omittedEntrypoints, catalogSnapshots, overriddenSnapshots, toolDefinitions: files.filter(file => /^\.pbai4devs\/tools\/[^/]+\/TOOL\.json$/.test(file)).length };
}

function fixtureOverrides(scenario, nativeRoots) {
  // legacy-name: earlier versions kept the state under these paths.
  const paths = ['README.md', '.pbai4devs/.gitignore', ...nativeRoots.map(root => `${root}/.gitignore`), '.pbai4devs/state/configuration/STATE.md', '.pbai4devs/state/configuracao/ESTADO.md', '.pbai4devs/estado/configuracao/ESTADO.md'];
  // legacy-name: the earlier state index.
  if (scenario.planning !== 'none' || scenario.app) paths.push('.pbai4devs/state/README.md', '.pbai4devs/estado/README.md');
  if (scenario.configured) paths.push('.dockerignore', '.env.example', 'Makefile');
  if (scenario.layout === 'legacy') paths.push('Makefile', '.github/workflows/legacy.yml', '.vscode/settings.json');
  return new Set(paths);
}

function planning(root, scenario) {
  const stateRoot = stateDirectory(root);
  const state = configurationFile(root);
  rmSync(join(root, state), { force: true });
  if (scenario.planning === 'none' && !scenario.app) return;
  write(root, `${stateRoot}/README.md`, document('Example state', 'Synthetic data for this scenario, with no real product approval.'));
  let paths = { prd: null, ux_ui: null, design: null, releases: null, specs: null };
  if (scenario.planning !== 'none') {
    for (const folder of ['docs', 'docs/product', 'docs/design']) write(root, `${folder}/README.md`, document('Scenario documents', 'Synthetic inputs to test the maturity classification.'));
    paths.prd = 'docs/product/PRD.md';
    write(root, paths.prd, document('Example product', 'Synthetic problem and scope. The approval is test data, not a human decision.', `status: ${scenario.planning === 'ready' ? 'approved' : 'draft'}\n`));
    if (scenario.planning === 'ready') {
      paths.ux_ui = 'docs/product/UX.md'; paths.design = 'docs/design/DESIGN.md';
      write(root, paths.ux_ui, document('Scenario UX', 'API with no visual interface: not applicable, justified for this scenario only.', 'status: not-applicable\n'));
      write(root, paths.design, document('Scenario design', 'Node HTTP with no dependencies. A synthetic decision for the tests.', 'status: approved\n'));
    }
  }
  if (scenario.released) {
    paths.releases = 'docs/releases';
    write(root, 'docs/releases/README.md', document('Example releases', 'Synthetic history of the scenario.'));
    write(root, 'docs/releases/1.0.0/README.md', document('Release 1.0.0', 'Synthetic documents of this version.'));
    write(root, 'docs/releases/1.0.0/RELEASE.md', document('Release 1.0.0', 'Synthetic publication to classify maintenance.', 'status: published\n'));
  }
  if (scenario.configured) {
    paths.specs = 'docs/specs';
    write(root, 'docs/specs/README.md', document('Scenario specs', 'Synthetic increments, approved only as test data.'));
    write(root, 'docs/specs/http-api/README.md', document('Example API', 'Spec and proof of the synthetic increment.'));
    write(root, 'docs/specs/http-api/SPEC.md', document('Scenario HTTP API', '## Acceptance criteria\n\n| Criterion | Result |\n| --- | --- |\n| AC-001 | GET /health returns HTTP 200 and status ok. |\n| AC-002 | POST /sum computes values and rejects invalid input. |\n\n## Verification plan\n\nRun the Node API tests and keep the log in .agent-tests/.', 'status: approved\n'));
  }
  const values = Object.entries(paths).map(([key, value]) => `  ${key}: ${value ?? 'null'}`).join('\n');
  write(root, state, document('Scenario configuration', 'Fixture only; it does not certify configuration or production approval.', `preparation: done\ntechnical_setup: ${scenario.configured ? 'done' : 'pending'}\ndocuments:\n${values}\n`));
}

function application(root, scenario) {
  if (!scenario.app) return { tests: [], scope: [], protected: [], criteria: ['AC-001'] };
  const monorepo = scenario.layout === 'monorepo'; const legacy = scenario.layout === 'legacy';
  const server = monorepo ? 'apps/café dashboard/src/server.mjs' : legacy ? 'legacy/server.mjs' : 'src/server.mjs';
  const test = monorepo ? 'apps/café dashboard/tests/api.test.mjs' : legacy ? 'checks/legacy.test.mjs' : 'tests/api.test.mjs';
  let serverText = readFileSync(join(assets, 'server.mjs'), 'utf8');
  if (monorepo) serverText = serverText.replace('const add = (left, right) => left + right;', "import { add } from '../../../packages/naïve-math/src/index.mjs';");
  write(root, server, serverText);
  let imported = portable(relative(dirname(test), server)); if (!imported.startsWith('.')) imported = './' + imported;
  write(root, test, readFileSync(join(assets, 'http-api.test.mjs.template'), 'utf8').replace('__SERVER_IMPORT__', imported));
  const tests = [test]; const scope = [server, test]; const preserved = [];
  const scripts = legacy ? { 'dev:old': 'node legacy/server.mjs', 'test:legacy': 'node --test checks/legacy.test.mjs' } : { start: `node "${server}"`, test: `node --test "${test}"` };
  write(root, 'package.json', JSON.stringify({ name: `maturity-${scenario.id}`, version: '1.0.0', private: true, type: 'module', ...(monorepo ? { workspaces: ['apps/*', 'packages/*'] } : {}), scripts }, null, 2) + '\n');
  if (monorepo) {
    write(root, 'apps/café dashboard/package.json', JSON.stringify({ name: 'dashboard', private: true, type: 'module', scripts: { start: 'node src/server.mjs', test: 'node --test tests/api.test.mjs' } }, null, 2) + '\n');
    write(root, 'packages/naïve-math/package.json', JSON.stringify({ name: 'math', private: true, type: 'module', scripts: { test: 'node --test tests/index.test.mjs' } }, null, 2) + '\n');
    write(root, 'packages/naïve-math/src/index.mjs', readFileSync(join(assets, 'calculator.mjs')));
    const calculatorTest = 'packages/naïve-math/tests/index.test.mjs';
    write(root, calculatorTest, readFileSync(join(assets, 'calculator.test.mjs.template')));
    tests.push(calculatorTest); scope.push('packages/naïve-math/src/index.mjs', calculatorTest);
    const manifest = json(join(root, 'package.json'));
    manifest.scripts.test = `node --test ${tests.map(file => JSON.stringify(file)).join(' ')}`;
    write(root, 'package.json', JSON.stringify(manifest, null, 2) + '\n');
    preserved.push('package.json', 'apps/café dashboard/package.json', 'packages/naïve-math/package.json');
  }
  if (legacy) {
    write(root, 'config/legacy.json', '{"mode":"preserve-original-layout"}\n');
    write(root, '.github/workflows/legacy.yml', 'name: Legacy fixture\non: workflow_dispatch\njobs:\n  check:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo legacy-command-preserved\n');
    write(root, '.vscode/settings.json', '{"legacy.setting":"preserve"}\n');
    write(root, 'Makefile', 'legacy-test:\n\tnode --test checks/legacy.test.mjs\n');
    preserved.push(server, test, 'config/legacy.json', '.github/workflows/legacy.yml', '.vscode/settings.json', 'Makefile', 'package.json');
  }
  if (scenario.configured) {
    // Published packages and existing projects need not contain these files;
    // create only the missing synthetic fixtures, never replace copied content.
    for (const [file, content] of Object.entries({
      '.gitignore': '# Temporary files of the synthetic scenario.\nnode_modules/\n.agent-tests/\n',
      '.gitattributes': '* text=auto\n',
      '.editorconfig': 'root = true\n\n[*]\ncharset = utf-8\nend_of_line = lf\ninsert_final_newline = true\n',
    })) if (!stat(join(root, file))) write(root, file, content);
    write(root, '.dockerignore', '.git\n.agent-tests\nnode_modules\n');
    write(root, '.env.example', 'PORT=3000\n');
    write(root, 'Dockerfile', 'FROM node:24-alpine\nWORKDIR /app\nCOPY package.json ./\nCOPY src ./src\nEXPOSE 3000\nCMD ["node", "src/server.mjs"]\n');
    write(root, 'infra/compose/compose.local.yml', 'services:\n  app:\n    build: ../..\n    environment:\n      PORT: "3000"\n    ports:\n      - "127.0.0.1:39001:3000"\n    healthcheck:\n      test: ["CMD", "node", "-e", "fetch(\'http://127.0.0.1:3000/health\').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]\n      interval: 5s\n      timeout: 3s\n      retries: 5\n');
    write(root, 'Makefile', 'include .env.example\n.PHONY: help doctor setup up down logs test lint build\nhelp:\n\t@echo doctor setup up down logs test lint build\ndoctor:\n\tnode --version\n\tdocker compose -f infra/compose/compose.local.yml config --quiet\nsetup:\n\tnode --version\nup:\n\tdocker compose -f infra/compose/compose.local.yml up -d --wait\ndown:\n\tdocker compose -f infra/compose/compose.local.yml down\nlogs:\n\tdocker compose -f infra/compose/compose.local.yml logs --tail=100\ntest:\n\tnode --test tests/api.test.mjs\nlint:\n\tnode --check src/server.mjs\nbuild:\n\tnode --check src/server.mjs\n');
  }
  return { tests, scope, protected: preserved, criteria: monorepo ? ['AC-001', 'AC-002', 'AC-003'] : ['AC-001', 'AC-002'], spec: scenario.configured ? 'docs/specs/http-api/SPEC.md' : null };
}

function gitInit(root) {
  const result = spawnSync('git', ['-c', 'init.defaultBranch=main', 'init', '--template=', '-q', root], { env: isolatedEnvironment(), encoding: 'utf8' });
  if (result.error || result.status !== 0) fail(`Git init: ${result.error?.message || result.stderr}`);
  const gitDir = stat(join(root, '.git'));
  if (!gitDir?.isDirectory() || gitDir.isSymbolicLink()) fail('git init did not create a regular local repository in the example.');
}

export function createExampleOutput({ sourceRoot = projectRoot, outputRoot, prefix = 'agentdevkit-maturity-', allowMissingGit = false } = {}) {
  requireNode(); sourceRoot = realpathSync.native(resolve(sourceRoot));
  if (!/^[a-z0-9]+(?:-[a-z0-9]+)*-$/.test(prefix)) fail('Invalid output prefix.');
  let base = canonicalTemporaryAlias(outputRoot ?? tmpdir());
  // Check the spelling supplied by the caller before resolving existing
  // ancestors, so canonicalization cannot silently accept a symlink.
  noLinks(parse(base).root, base);
  let existingBase = base;
  while (!stat(existingBase) && dirname(existingBase) !== existingBase) existingBase = dirname(existingBase);
  const before = stat(existingBase), canonicalBase = realpathSync.native(existingBase);
  noLinks(parse(base).root, base);
  const after = stat(existingBase), canonicalInfo = stat(canonicalBase);
  if (!before || !after || !canonicalInfo || before.dev !== after.dev || before.ino !== after.ino || before.dev !== canonicalInfo.dev || before.ino !== canonicalInfo.ino) fail('An ancestor path changed during validation.');
  base = join(canonicalBase, relative(existingBase, base));
  const parent = outputRoot === undefined ? base : dirname(base);
  const guardRoot = parse(parent).root;
  noLinks(guardRoot, parent);
  const withinSource = pathWithin(sourceRoot, base);
  const localOutput = outputRoot !== undefined && withinSource;
  const localName = portable(relative(sourceRoot, base));
  if (withinSource && (!localOutput || !/^(?:tmp|temp|\.agent-tests)(?:\/|$)|^examples\/generated(?:\/|$)/i.test(localName))) fail('Local output is allowed only in tmp, temp, .agent-tests, or examples/generated.');
  let existingParent = parent;
  while (!stat(existingParent) && dirname(existingParent) !== existingParent) existingParent = dirname(existingParent);
  const existingInfo = stat(existingParent);
  if (!existingInfo?.isDirectory() || existingInfo.isSymbolicLink()) fail(`The parent folder of the output must be a directory: ${existingParent}`);
  if (!localOutput && existingParent !== parent) fail(`The parent folder of the output must exist: ${parent}`);
  const repository = localOutput ? assertIgnoredOutput(existingParent, sourceRoot, base) : (assertOutsideGit(parent, { allowMissing: allowMissingGit }), null);
  if (outputRoot !== undefined && stat(base)?.isSymbolicLink()) fail(`The output cannot be a symbolic link: ${base}`);
  if (outputRoot !== undefined && stat(base)) fail(`The output folder already exists; choose a new destination: ${base}`);
  for (let current = existingParent; ; current = dirname(current)) {
    if (stat(join(current, suiteMarker)) || stat(join(current, marker)) || stat(join(current, exampleOutputMarker))) fail('The output cannot be inside an earlier run.');
    if (dirname(current) === current) break;
  }
  // Create only absent local ancestors after the complete destination and
  // index have passed preflight; existing directories are never replaced.
  // Recheck the ignore and index around each creation. If a concurrent process
  // creates a component, createChild fails rather than adopting its contents.
  if (localOutput && existingParent !== parent) {
    let current = existingParent;
    for (const part of relative(existingParent, parent).split(sep).filter(Boolean)) {
      assertIgnoredOutput(current, sourceRoot, base, repository);
      createChild(guardRoot, current, part);
      current = join(current, part);
      assertIgnoredOutput(current, sourceRoot, base, repository);
    }
  }
  const name = outputRoot === undefined ? `${prefix}${randomUUID()}` : basename(base);
  const created = createChild(guardRoot, parent, name);
  outputRoot = join(parent, name);
  const canonicalOutput = realpathSync(outputRoot);
  const markerContent = JSON.stringify({ owner, version: 1 }, null, 2) + '\n';
  let protectedOutput = false;
  const verifyOutput = (path = outputRoot) => {
    noLinks(guardRoot, path);
    const current = stat(outputRoot);
    if (!current?.isDirectory() || current.dev !== created.dev || current.ino !== created.ino || realpathSync(outputRoot) !== canonicalOutput) fail('The output directory changed during the run.');
    if (localOutput) assertIgnoredOutput(outputRoot, sourceRoot, outputRoot, repository);
    else assertOutsideGit(outputRoot, { allowMissing: allowMissingGit });
    if (protectedOutput) for (const [name, content] of [[exampleOutputMarker, markerContent], ['.gitignore', outputIgnore]]) {
      const file = join(outputRoot, name), info = stat(file);
      if (!info?.isFile() || info.isSymbolicLink() || readFileSync(file, 'utf8') !== content) fail(`Output protection changed during the run: ${name}`);
    }
  };
  verifyOutput();
  writeFileSync(join(outputRoot, exampleOutputMarker), markerContent, { flag: 'wx', mode: 0o600 });
  writeFileSync(join(outputRoot, '.gitignore'), outputIgnore, { flag: 'wx', mode: 0o600 });
  protectedOutput = true;
  verifyOutput();
  return { outputRoot, verifyOutput };
}

export function prepareExamples({ sourceRoot = projectRoot, outputRoot, scenarios = SCENARIOS, initializeGit = true, renderResources = prepareResources, sourceOnly = false } = {}) {
  requireNode(); sourceRoot = realpathSync(resolve(sourceRoot));
  const ids = new Set();
  if (!Array.isArray(scenarios) || !scenarios.length) fail('Select at least one scenario.');
  for (const scenario of scenarios) {
    if (!/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(scenario.id) || ids.has(scenario.id)) fail('Scenarios must have unique, safe IDs.');
    ids.add(scenario.id);
  }
  const packageFiles = sourceOnly ? listPackageHubFiles(sourceRoot) : undefined;
  const sourceMode = sourceOnly ? 'package-source' : 'project';
  const createdOutput = createExampleOutput({ sourceRoot, outputRoot, allowMissingGit: !initializeGit });
  outputRoot = createdOutput.outputRoot;
  const verifyOutput = createdOutput.verifyOutput;
  const guarded = (path, operation) => { verifyOutput(path); const value = operation(); verifyOutput(path); return value; };
  guarded(outputRoot, () => write(outputRoot, suiteMarker, JSON.stringify({ owner, version: 1 }, null, 2) + '\n'));
  guarded(outputRoot, () => writeIndex(outputRoot, [], 'preparing'));
  const examples = [];
  for (const scenario of scenarios) {
    const destination = join(outputRoot, scenario.id);
    guarded(outputRoot, () => mkdirSync(destination));
    guarded(destination, () => write(destination, marker, JSON.stringify({ owner, version: 1, id: scenario.id }, null, 2) + '\n'));
    const copied = guarded(destination, () => copyAgentStructure(sourceRoot, destination, {
      archiveCatalogs: true,
      archiveOverrides: fixtureOverrides(scenario, sourceOnly ? [] : registeredRoots(sourceRoot)),
      archiveEntrypoints: true, packageFiles,
    }));
    guarded(destination, () => {
      // This belongs to the new fixture. The source .gitignore is not changed.
      const directory = join(destination, '.agent-tests'), ignore = join(directory, '.gitignore');
      noLinks(destination, directory);
      mkdirSync(directory, { recursive: true, mode: 0o700 });
      noLinks(destination, ignore);
      writeFileSync(ignore, '*\n', { flag: 'wx', mode: 0o600 });
    });
    guarded(destination, () => planning(destination, scenario));
    const app = guarded(destination, () => application(destination, scenario));
    guarded(destination, () => write(destination, 'README.md', document(scenario.title, `${scenario.note}\n\nThis is a generated example, not a test on the original project. Approval and publication states are test data.\nThe gate review is a contract simulation, not a human review.\nThe original catalogs and the files replaced by the fixture are kept in \`.agent-tests/test-maturity/\`; operational catalogs are regenerated.\n\nThe agent scripts were copied, without packages or known credentials.\nThe filter does not detect secrets in arbitrary content.\n${app.tests.length ? `\nTo repeat the tests: \`${scenario.layout === 'legacy' ? 'npm run test:legacy' : 'npm test'}\`.\nThe harness runs the Node tests directly, without installing dependencies.\nThe test serves HTTP on an ephemeral port and closes the server.\n` : '\nThere is no application; the real proof exercises the copied scripts.\n'}`, `phase: ${scenario.expected}\n`)));
    guarded(destination, () => renderResources(destination));
    if (initializeGit) guarded(destination, () => gitInit(destination));
    examples.push({ ...scenario, root: destination, copied, application: app });
  }
  guarded(outputRoot, () => write(outputRoot, 'REPORT.json', JSON.stringify({ owner, version: 1, sourceMode, status: 'prepared', scenarios: [...ids], copies: examples.map(example => ({ id: example.id, omittedEntrypoints: example.copied.omittedEntrypoints, catalogSnapshots: example.copied.catalogSnapshots, overriddenSnapshots: example.copied.overriddenSnapshots })), results: [] }, null, 2) + '\n'));
  guarded(outputRoot, () => writeIndex(outputRoot, examples, 'prepared'));
  Object.defineProperty(examples, 'verifyOutput', { value: verifyOutput });
  return examples;
}

function writeIndex(outputRoot, examples, status) {
  const rows = examples.map(item => `| [${item.id}](${item.id}/README.md) | ${item.expected} | ${item.status || 'prepared'} |`).join('\n');
  const progress = status === 'preparing' ? '\nPreparation is in progress in this run.\n' : '';
  write(outputRoot, 'README.md', document('Maturity examples', `Synthetic projects with local copies of the agent structure; they are not tests on the original project.\nOperational catalogs are regenerated, and each example keeps the original copies in \`.agent-tests/test-maturity/\`.\nNo result certifies production, human review, or other operating systems.\n${progress}\n| Scenario | Expected level | Result |\n| --- | --- | --- |${rows ? '\n' + rows : ''}\n\nReport: \`REPORT.json\`. Each project keeps its logs and evidence in \`.agent-tests/\`.\nEvery run uses a new folder and keeps the earlier ones.\n`, `status: ${status}\n`));
}

function hashes(root, files) { return Object.fromEntries(files.map(file => [file, digest(readFileSync(join(root, file)))])); }

function managedHashes(root, roots) {
  const result = {};
  function visit(relativePath) {
    const full = join(root, relativePath); if (!existsSync(full)) return;
    const info = lstatSync(full); if (info.isSymbolicLink()) fail(`The mirror is a symbolic link: ${relativePath}`);
    if (info.isDirectory()) for (const name of readdirSync(full).sort()) visit(join(relativePath, name));
    else if (info.isFile()) result[portable(relativePath)] = digest(readFileSync(full));
  }
  for (const file of [...roots, '.pbai4devs/catalog.json', '.pbai4devs/skills.json', '.pbai4devs/rules.json', '.pbai4devs/agents.json']) visit(file);
  return result;
}

function pointer(root, roots) {
  const entry = json(join(root, '.pbai4devs/skills.json')).entries[0]?.path;
  if (!entry) fail('The copied catalog has no skill to prove the repair with.');
  for (const file of resourceTargets(root, `${entry}/SKILL.md`)) if (roots.includes(file.split('/')[0]) && existsSync(join(root, file))) return file;
  fail('No copied pointer was found.');
}

export function verifySyncRepair(root, roots, run) {
  const sync = '.pbai4devs/scripts/sync-agents/SCRIPT.mjs';
  const clients = roots.filter(path => path !== '.pbai4devs');
  const kind = clients.length ? 'pointer' : 'catalog';
  const path = clients.length ? pointer(root, clients) : '.pbai4devs/catalog.json';
  const file = join(root, path), before = readFileSync(file);
  rmSync(file);
  run(sync, ['--check'], 1, 'sync-damage-detected');
  run(sync, [], 0, 'sync-repair');
  const proof = run(sync, ['--check'], 0, 'sync-repaired');
  if (!readFileSync(file).equals(before)) fail(`Sync did not restore the bytes of ${path}.`);
  return { kind, path, log: proof.log };
}

export function runner(root, logRoot, commands) {
  return (script, args = [], expected = 0, label = script.replaceAll('/', '-')) => {
    const command = [script, ...args];
    const environment = isolatedEnvironment();
    const result = spawnSync(process.execPath, command, { cwd: root, env: environment, encoding: 'utf8', timeout: 180000, maxBuffer: 8 * 1024 * 1024, windowsHide: true });
    const output = `${result.stdout || ''}${result.stderr || ''}`;
    const log = write(root, `${logRoot}/${String(commands.length + 1).padStart(2, '0')}-${label}.log`, output || `(no output; status ${result.status})\n`);
    commands.push({ command: [process.execPath, ...command], status: result.status, expected, log: portable(relative(root, log)) });
    if (result.error || result.status !== expected) fail(`${label}: expected ${expected}, got ${result.status}: ${result.error?.message || output.slice(-2000)}`);
    return { ...result, output, log: portable(relative(root, log)) };
  };
}

function resourceLifecycle(example, run) {
  const root = example.root; const sync = '.pbai4devs/scripts/sync-agents/SCRIPT.mjs';
  const initial = `${example.id}-lifecycle-probe`; const renamed = `${initial}-renamed`;
  const folder = name => `.pbai4devs/skills/project/${name}`;
  const source = name => `${folder(name)}/SKILL.md`;
  const catalogPath = '.pbai4devs/catalog.json'; const registryPath = '.pbai4devs/skills.json';
  const before = { catalog: readFileSync(join(root, catalogPath), 'utf8'), registry: readFileSync(join(root, registryPath), 'utf8') };
  const rows = readFileSync(join(root, adapterManifestPath), 'utf8').split(/\r?\n/).filter(line => line.startsWith('agent|')).map(line => line.split('|'));
  const pointers = name => resourceTargets(root, source(name));
  const skill = (name, description) => `---\nname: ${name}\ndescription: ${description}\n---\n\n# ${name}\n\nLIFECYCLE_SOURCE_ONLY\n`;
  const assertEntry = (name, description) => {
    const entry = json(join(root, catalogPath)).skills.find(item => item.path === source(name));
    if (!entry || entry.name !== name || entry.description !== description) fail(`The catalog does not reflect ${name}.`);
    if (!json(join(root, registryPath)).entries.some(item => item.path === folder(name))) fail(`The native registry does not reflect ${name}.`);
    for (const file of pointers(name)) {
      const text = readFileSync(join(root, file), 'utf8');
      if (!text.includes(`name: ${name}`) || !text.includes(description) || text.includes('LIFECYCLE_SOURCE_ONLY')) fail(`Wrong pointer: ${file}`);
    }
  };
  if (existsSync(join(root, folder(initial))) || existsSync(join(root, folder(renamed)))) fail('The temporary skill already exists in the copy.');
  write(root, source(initial), skill(initial, 'Created by the lifecycle test.'));
  run(sync, ['--check'], 1, 'lifecycle-create-detected'); run(sync, [], 0, 'lifecycle-create-sync');
  assertEntry(initial, 'Created by the lifecycle test.');
  write(root, source(initial), skill(initial, 'Description changed by the test.'));
  run(sync, ['--check'], 1, 'lifecycle-edit-detected'); run(sync, [], 0, 'lifecycle-edit-sync');
  assertEntry(initial, 'Description changed by the test.');
  renameSync(join(root, folder(initial)), join(root, folder(renamed)));
  write(root, source(renamed), skill(renamed, 'Resource renamed by the test.'));
  run(sync, ['--check'], 1, 'lifecycle-rename-detected'); run(sync, [], 0, 'lifecycle-rename-sync');
  assertEntry(renamed, 'Resource renamed by the test.');
  if (pointers(initial).some(file => existsSync(join(root, file))) || json(join(root, catalogPath)).skills.some(item => item.path === source(initial))) fail('The rename kept the old resource.');
  rmSync(join(root, folder(renamed)), { recursive: true });
  run(sync, ['--check'], 1, 'lifecycle-delete-detected'); run(sync, [], 0, 'lifecycle-delete-sync');
  if (pointers(renamed).some(file => existsSync(join(root, file)))) fail('The removal kept old pointers.');
  if (readFileSync(join(root, catalogPath), 'utf8') !== before.catalog || readFileSync(join(root, registryPath), 'utf8') !== before.registry) fail('The lifecycle did not restore the original catalogs.');
  const corrupted = '{"tampered":true}\n'; write(root, catalogPath, corrupted);
  run(sync, ['--check'], 1, 'catalog-drift-detected');
  const blocked = run(sync, ['--force'], 2, 'catalog-drift-preserved');
  if (!blocked.output.includes('User content preserved')) fail('The collision did not report that the catalog was preserved.');
  if (readFileSync(join(root, catalogPath), 'utf8') !== corrupted) fail('Sync changed the synthetic JSON that it does not own.');
  write(root, catalogPath, before.catalog); // Restore only the content this fixture deliberately changed.
  rmSync(join(root, catalogPath)); run(sync, ['--check'], 1, 'catalog-missing-detected');
  run(sync, [], 0, 'catalog-missing-repaired'); run(sync, ['--check'], 0, 'lifecycle-clean');
  if (readFileSync(join(root, catalogPath), 'utf8') !== before.catalog || readFileSync(join(root, registryPath), 'utf8') !== before.registry) fail('The catalogs were not restored after corruption or removal.');
  return { status: 'passed', operations: ['create', 'edit-description', 'rename', 'delete', 'protect-modified-json', 'remove-json'], clients: rows.length, sourceRestored: true };
}

function reviewContract(example, run, proof) {
  const id = `maturity-${example.id}`; const execution = 'contract';
  const script = '.pbai4devs/scripts/review-delivery/SCRIPT.mjs';
  const scope = example.application.scope.length ? example.application.scope : ['README.md'];
  const args = ['prepare', '--id', id, '--execution', execution, ...(example.application.spec ? ['--spec', example.application.spec] : []), ...scope.flatMap(file => ['--scope', file])];
  const prepared = run(script, args, 0, 'review-prepare');
  const reportFile = JSON.parse(prepared.stdout).report;
  run(script, ['check', reportFile], 1, 'review-pending-denied');
  const report = json(join(example.root, reportFile));
  const evidence = `.agent-tests/${id}/${execution}/proof.log`;
  write(example.root, evidence, readFileSync(join(example.root, proof.log)));
  for (const item of report.documentation) Object.assign(item, { decision: 'no-impact', reason: 'Synthetic scenario document inspected for the gate contract simulation.' });
  report.validation = example.application.criteria.map(criterion => ({ criterion, method: proof.method, prerequisite: 'Node.js 24+; local fixtures only, no external packages.', assertion: criterion === 'AC-001' ? (example.app ? 'GET /health returns HTTP 200 and status ok.' : proof.assertion) : criterion === 'AC-002' ? 'POST /sum computes 2+3 and rejects invalid input.' : 'The math module checks addition and cancellation.', evidence: [evidence], status: 'passed' }));
  report.review = { status: 'approved', reviewer: 'test-maturity:contract-simulation-without-human-review', findings: [] };
  report.simulation = { kind: 'gate-contract-test', humanReview: false, productApproval: false };
  const save = () => write(example.root, reportFile, JSON.stringify(report, null, 2) + '\n');
  report.validation[0].status = 'failed'; save();
  const failed = run(script, ['check', reportFile], 1, 'review-failed-denied');
  if (!failed.output.includes('Criterion without passing proof')) fail('The gate did not refuse the failed criterion for the expected reason.');
  report.validation[0].status = 'passed'; save();
  run(script, ['check', reportFile], 1, 'review-unsealed-denied');
  run(script, ['seal', reportFile], 0, 'review-seal');
  run(script, ['check', reportFile], 0, 'review-positive');
  const changed = scope[0]; const original = readFileSync(join(example.root, changed));
  try {
    write(example.root, changed, Buffer.concat([original, Buffer.from('\n/* maturity stale probe */\n')]));
    const stale = run(script, ['check', reportFile], 1, 'review-stale-denied');
    if (!stale.output.includes('changed after the snapshot')) fail('The gate did not refuse a later change for the expected reason.');
  } finally { write(example.root, changed, original); }
  run(script, ['check', reportFile], 0, 'review-restored');
  return { status: 'passed', type: 'contract-simulation', humanReview: false, spec: example.application.spec || null, report: reportFile, evidence, rejected: ['pending', 'failed', 'unsealed', 'stale'] };
}

export function testExample(example) {
  const commands = []; const logRoot = '.agent-tests/maturity';
  const run = runner(example.root, logRoot, commands);
  const result = { id: example.id, expected: example.expected, status: 'failed', copied: { files: example.copied.copiedFiles, roots: example.copied.roots, skipped: example.copied.skipped, sourceDigest: example.copied.sourceDigest, entrypoints: example.copied.entrypoints, omittedEntrypoints: example.copied.omittedEntrypoints, catalogSnapshots: example.copied.catalogSnapshots, overriddenSnapshots: example.copied.overriddenSnapshots }, commands, limits: ['Synthetic scenario: it does not test the original project in place.', 'Run only on the OS and runtime of this host.', 'Product state and the gate review are synthetic data.', 'The Docker build, the UI, and deployment are not exercised.', 'The copy excludes credentials by known names, with no semantic scan for secrets.'] };
  if (example.copied.omittedEntrypoints?.length) result.limits.push(`Symbolic entry files not copied: ${example.copied.omittedEntrypoints.join(', ')}.`);
  const preserved = hashes(example.root, example.application.protected);
  try {
    const sync = '.pbai4devs/scripts/sync-agents/SCRIPT.mjs';
    run(sync, [], 0, 'sync-prepare-copy');
    run(sync, ['--check'], 0, 'sync-initial');
    result.syncRepair = verifySyncRepair(example.root, example.copied.roots, run);
    const before = managedHashes(example.root, example.copied.roots);
    run(sync, [], 0, 'sync-idempotent');
    if (JSON.stringify(before) !== JSON.stringify(managedHashes(example.root, example.copied.roots))) fail('The second sync changed the managed files.');
    if (['agents-only', 'maintenance'].includes(example.id)) result.resourceLifecycle = resourceLifecycle(example, run);
    const resourceCheck = run('.pbai4devs/scripts/check-resources/SCRIPT.mjs', [], 0, 'resources-check');
    // check-resources ends with its own "<name>=passed" line.
    if (!/^\w+=passed$/m.test(resourceCheck.output) || !resourceCheck.output.includes('markdownlint-cli2=missing')) fail('The native check or the missing linter was not reported as expected.');
    result.resourceCheck = { status: 'passed', markdownlint: 'not-installed-expected', log: resourceCheck.log };
    const catalog = run('.pbai4devs/scripts/prepare-tools/SCRIPT.mjs', ['list'], 0, 'tool-catalog');
    const tools = catalog.stdout.trim().split('\n').filter(Boolean).map(line => JSON.parse(line));
    if (!tools.length || tools.length !== example.copied.toolDefinitions || tools.some(tool => tool.installed !== null)) fail('The catalog must hold only the copied definitions, with no installed packages.');
    const absent = run('.pbai4devs/scripts/prepare-tools/SCRIPT.mjs', ['check', 'base'], 1, 'tools-absent-expected');
    if (!absent.output.includes('Tool not installed')) fail('The negative check did not fail because of the missing tool, as expected.');
    const diagnosis = JSON.parse(run('.pbai4devs/scripts/diagnose-environment/SCRIPT.mjs', [], 0, 'diagnosis').stdout);
    if (diagnosis.runtime?.name !== 'node') fail('The diagnosis did not recognize Node.');
    const inspection = JSON.parse(run('.pbai4devs/scripts/inspect-project/SCRIPT.mjs', [], 0, 'inspection').stdout);
    run('.pbai4devs/scripts/inspect-project/SCRIPT.mjs', ['--check'], example.complete ? 0 : 1, 'inspection-contract');
    if (inspection.maturity?.level !== example.expected || inspection.contract?.complete !== example.complete) fail(`Maturity or contract mismatch: ${JSON.stringify(inspection.maturity)}; complete=${inspection.contract?.complete}`);
    if (example.layout === 'monorepo') {
      for (const file of ['apps/café dashboard/package.json', 'packages/naïve-math/package.json']) if (!inspection.manifests.includes(file)) fail(`The monorepo inspection did not find ${file}`);
      if (existsSync(join(example.root, 'src'))) fail('The monorepo scenario must not create a src scaffold at the root.');
    }
    let proof = { log: result.syncRepair.log, method: 'node .pbai4devs/scripts/sync-agents/SCRIPT.mjs --check', assertion: `Sync restores ${result.syncRepair.path} with the original bytes and passes sync --check.` };
    if (example.app) {
      const tested = run('--test', example.application.tests, 0, 'http-tests');
      for (const criterion of example.application.criteria) if (!tested.output.includes(criterion)) fail(`The real test did not report ${criterion}.`);
      proof = { log: tested.log, method: `node --test ${example.application.tests.map(file => JSON.stringify(file)).join(' ')}` };
      result.applicationProof = { type: 'real-http', assertions: example.application.criteria, log: tested.log, serverLifetime: 'ephemeral ports, closed by t.after' };
    }
    result.reviewGate = reviewContract(example, run, proof);
    if (JSON.stringify(preserved) !== JSON.stringify(hashes(example.root, example.application.protected))) fail('Existing code or configuration of the scenario was changed.');
    result.preserved = example.application.protected;
    result.maturity = inspection.maturity; result.structure = inspection.contract;
    result.status = 'passed';
  } catch (error) { result.error = error.message; }
  write(example.root, `${logRoot}/REPORT.json`, JSON.stringify(result, null, 2) + '\n');
  return result;
}

export function runExamples(options = {}) {
  const examples = prepareExamples(options);
  const results = examples.map(example => { examples.verifyOutput(example.root); const result = testExample(example); examples.verifyOutput(example.root); console.log(`${example.id}=${result.status}${result.error ? ': ' + result.error : ''}`); return result; });
  const outputRoot = dirname(examples[0].root);
  const report = { owner, version: 1, sourceMode: options.sourceOnly ? 'package-source' : 'project', status: results.every(item => item.status === 'passed') ? 'passed' : 'failed', platform: process.platform, arch: process.arch, node: process.version, results, limits: ['Real proof covers only the described operations and local APIs.', 'Gate verdicts are explicit simulations, with no human review.', 'It does not certify production or operating systems that were not run.'] };
  examples.verifyOutput();
  write(outputRoot, 'REPORT.json', JSON.stringify(report, null, 2) + '\n');
  examples.verifyOutput();
  writeIndex(outputRoot, examples.map(example => ({ ...example, status: results.find(result => result.id === example.id).status })), report.status);
  examples.verifyOutput();
  return { outputRoot, report };
}

export function main(args = process.argv.slice(2)) {
  requireNode(); const [mode = 'help', ...rest] = args;
  if (['help', '--help', '-h'].includes(mode)) { console.log('Usage: test-maturity prepare|run [--source-only] [--case <id>] [--output <new-path>]. By default the output goes to the system temporary folder, outside Git; explicit local destinations must be ignored by Git.'); return 0; }
  if (!['prepare', 'run'].includes(mode)) fail('Use prepare or run.');
  let scenarios = SCENARIOS, outputRoot, selected, sourceOnly = false;
  for (let i = 0; i < rest.length; i++) {
    const flag = rest[i];
    if (flag === '--source-only' && !sourceOnly) { sourceOnly = true; continue; }
    const value = rest[++i];
    if (!value || value.startsWith('--')) fail('Use --source-only, --case <id>, and/or --output <new-path>.');
    if (flag === '--case' && selected === undefined) selected = value;
    else if (flag === '--output' && outputRoot === undefined) outputRoot = value;
    else fail('Use --source-only, --case <id>, and/or --output <new-path>, each only once.');
  }
  if (selected !== undefined && Object.hasOwn(legacyScenarios, selected)) selected = legacyScenarios[selected];
  if (selected !== undefined) { scenarios = SCENARIOS.filter(item => item.id === selected); if (!scenarios.length) fail('Unknown scenario.'); }
  if (mode === 'prepare') { const examples = prepareExamples({ scenarios, outputRoot, sourceOnly }); console.log(`prepared=${examples.length}\noutput=${dirname(examples[0].root)}`); return 0; }
  const result = runExamples({ scenarios, outputRoot, sourceOnly }); console.log(`output=${result.outputRoot}`);
  return result.report.status === 'passed' ? 0 : 1;
}

if (isMain(import.meta.url)) {
  try { process.exitCode = main(); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
