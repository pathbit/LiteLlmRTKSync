#!/usr/bin/env node
import { existsSync, lstatSync, readFileSync, readdirSync } from 'node:fs';
import { basename, dirname, extname, isAbsolute, join, relative, resolve, sep } from 'node:path';
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { isMain, projectRoot, requireNode } from '../lib/runtime.mjs';
import { buildCatalog } from '../lib/catalog.mjs';
import { isGeneratedOutput } from '../lib/gitignore.mjs';
import { canonicalEntrypoint, extractManagedBlock, managedBlockDigest } from '../lib/managed-content.mjs';
import { extractTomlManagedBlock, tomlManagedBlockDigest } from '../lib/managed-toml.mjs';
import { stateDirectory } from '../lib/state-path.mjs';
import { adapterManifestPath, currentManifestRow } from '../lib/adapter-manifest.mjs';
import { legacyManifest } from '../lib/legacy-names.mjs';

const fail = message => { throw new Error(message); };
const normalize = value => value.split(sep).join('/');
const excluded = new Set(['node_modules', '.git', 'opencode-loop', '.agent-tests']);
const toolState = new Set(['bin', '.cache', 'npm-cache']);
// legacy-name: the folder of earlier versions is still auxiliary.
const auxiliary = ['templates', 'scripts', 'tools', 'external-skills', 'adapters', 'state', 'estado', 'tests', 'docs'];

function checkedStat(root, location) {
  let item;
  try { item = lstatSync(location); }
  catch (error) { if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return null; throw error; }
  if (item.isSymbolicLink()) fail(`Symbolic link: ${normalize(relative(root, location))}`);
  return item;
}

function checkedPath(root, path) {
  if (typeof path !== 'string' || !path || isAbsolute(path) || /[\\\x00-\x1f\x7f:]/.test(path) || path.split('/').some(part => !part || part === '.' || part === '..')) fail(`Invalid managed path: ${path}`);
  let location = root;
  for (const part of path.split('/')) { location = join(location, part); checkedStat(root, location); }
  return location;
}

function ownership(root) {
  const stateRoot = stateDirectory(root);
  const file = checkedPath(root, `${stateRoot}/agentdevkit.json`);
  const derivedFile = checkedPath(root, `${stateRoot}/derived.json`);
  if (!checkedStat(root, file) && !checkedStat(root, derivedFile)) return null;
  const readState = location => {
    try { return JSON.parse(readFileSync(location, 'utf8')); }
    catch { fail(`Invalid state: ${normalize(relative(root, location))}`); }
  };
  const state = checkedStat(root, file) ? readState(file) : { schemaVersion: 1, files: {}, blocks: {} };
  const validMap = value => value && typeof value === 'object' && !Array.isArray(value)
    && Object.values(value).every(hash => typeof hash === 'string' && /^[a-f0-9]{64}$/.test(hash));
  if (state?.schemaVersion !== 1 || !validMap(state.files) || !validMap(state.blocks)) fail('Invalid ownership state.');
  const files = { ...state.files };
  const blocks = { ...state.blocks };
  if (checkedStat(root, derivedFile)) {
    const derived = readState(derivedFile);
    if (derived?.schemaVersion !== 1 || !validMap(derived.entries) || Object.keys(derived.entries).some(path => !canonicalEntrypoint(path))
      || !validMap(derived.files ?? {}) || !validMap(derived.blocks ?? {}) || !validMap(derived.removedFiles ?? {})
      || !Array.isArray(derived.removedBlocks ?? []) || (derived.removedBlocks ?? []).some(path => typeof path !== 'string')
      || !validMap(derived.outputs ?? {}) || Object.keys(derived.outputs ?? {}).some(path => !/^\.[a-z0-9][a-z0-9-]*\/(?:skills|rules|agents)\.json$/.test(path))) fail('Invalid derived entries state.');
    for (const [path, hash] of Object.entries(derived.removedFiles ?? {})) {
      const [nativeRoot, scope] = path.split('/');
      if (!/^\.[A-Za-z0-9][A-Za-z0-9._-]*$/.test(nativeRoot) || ['.git', '.pbai4devs', '.agent-tests'].includes(nativeRoot.toLowerCase())
        || !scope || [...auxiliary, 'workflows'].includes(scope.toLowerCase()) || ['readme.md', 'instructions.md'].includes(basename(path).toLowerCase())
        || !(/\.(?:md|mdc)$/i.test(path) || path.startsWith('.gemini/commands/') && path.endsWith('.toml'))) fail('Invalid removed files record.');
      const location = checkedPath(root, path);
      if (state.files[path] && state.files[path] !== hash) fail(`Removed files record differs: ${path}`);
      if (state.files[path] !== hash || derived.files?.[path] || derived.blocks?.[path] || derived.entries?.[path]) continue;
      if (checkedStat(root, location)) fail(`A removed file was created again; review its content: ${path}`);
      delete files[path];
    }
    Object.assign(files, derived.entries, derived.outputs, derived.files);
    for (const [path, hash] of Object.entries({ ...derived.entries, ...derived.files })) {
      const location = checkedPath(root, path);
      if (checkedStat(root, location)?.isFile() && createHash('sha256').update(readFileSync(location)).digest('hex') === hash) delete blocks[path];
    }
    for (const path of derived.removedBlocks ?? []) { checkedPath(root, path); delete blocks[path]; }
    Object.assign(blocks, derived.blocks);
  }
  for (const path of Object.keys(blocks)) delete files[path];
  for (const path of [...Object.keys(files), ...Object.keys(blocks)]) {
    const location = checkedPath(root, path);
    if (!checkedStat(root, location)?.isFile()) fail(`Missing managed file: ${path}`);
  }
  return { files, blocks };
}

export function registryRoots(root) {
  checkedStat(root, join(root, '.pbai4devs'));
  // A hub installed by an earlier version keeps its manifest until it is updated.
  const current = join(root, adapterManifestPath);
  const file = checkedStat(root, current) ? current : join(root, legacyManifest.path);
  checkedStat(root, file);
  const rows = readFileSync(file, 'utf8')
    .split(/\r?\n/).map(currentManifestRow).filter(line => /^(?:agent|document)\|/.test(line))
    .map(line => line.split('|'));
  return { agents: rows.filter(row => row[0] === 'agent').map(row => row[1]), paths: rows.map(row => row[1]) };
}

function walk(root, location, files, { skipTools = true } = {}) {
  const path = normalize(relative(root, location));
  if (/^examples\/generated(?:\/|$)/i.test(path)) return;
  const item = checkedStat(root, location);
  if (!item) return;
  if (location === join(root, '.pbai4devs/external-skills/.local')) return;
  if (skipTools && location === join(root, '.pbai4devs/tools')) return;
  if (isGeneratedOutput(normalize(relative(root, location)), item.isDirectory())) return;
  if (item.isDirectory()) {
    if (excluded.has(basename(location))) return;
    for (const child of readdirSync(location).sort()) walk(root, join(location, child), files, { skipTools });
  } else if (item.isFile() && ['.md', '.mdc'].includes(extname(location).toLowerCase())) files.add(location);
}

export function collectMarkdown(root, registry = registryRoots(root), { installed = ownership(root) } = {}) {
  const agents = join(root, '.pbai4devs');
  checkedStat(root, agents);
  for (const directory of readdirSync(agents, { withFileTypes: true })) {
    const location = join(agents, directory.name);
    const item = checkedStat(root, location);
    if (isGeneratedOutput(normalize(relative(root, location)), item?.isDirectory())) continue;
    if (item?.isDirectory() && !checkedStat(root, join(location, 'README.md'))?.isFile()) fail(`Missing README: .pbai4devs/${directory.name}/`);
  }
  const files = new Set();
  if (installed) {
    walk(root, agents, files);
    for (const path of Object.keys(installed.files)) {
      const file = checkedPath(root, path);
      if (['.md', '.mdc'].includes(extname(path).toLowerCase())) files.add(file);
    }
  } else {
    const rootMarkdown = readdirSync(root).filter(name => ['.md', '.mdc'].includes(extname(name).toLowerCase()));
    const sources = ['.pbai4devs', 'docs', 'src', 'bin', 'tests', 'scripts', 'examples',
      '.github/PULL_REQUEST_TEMPLATE.md', '.github/PULL_REQUEST_TEMPLATE', '.github/ISSUE_TEMPLATE', ...rootMarkdown];
    for (const name of [...sources, ...registry.paths]) walk(root, resolve(root, name), files);
  }
  const tools = join(agents, 'tools');
  if (checkedStat(root, tools)) {
    const guide = join(tools, 'README.md');
    if (!checkedStat(root, guide)?.isFile()) fail('Missing README: .pbai4devs/tools/');
    walk(root, guide, files);
    for (const item of readdirSync(tools, { withFileTypes: true })) {
      if (toolState.has(item.name) || item.name.startsWith('.')) continue;
      if (!checkedStat(root, join(tools, item.name))?.isDirectory()) continue;
      const file = join(tools, item.name, 'README.md');
      const guide = checkedStat(root, file);
      if (checkedStat(root, join(tools, item.name, 'TOOL.json')) && !guide?.isFile()) fail(`Missing README: .pbai4devs/tools/${item.name}/`);
      if (guide) walk(root, file, files);
    }
  }
  return [...files].sort();
}

// The root README is the first page on GitHub and npm; front matter is optional there.
const rootReadme = /^README(?:\.[a-z]{2}(?:-[A-Z]{2})?)?\.md$/;

export function checkFrontmatter(text, file) {
  const lines = text.replaceAll('\r', '').split('\n');
  if (rootReadme.test(file) && lines[0] !== '---') {
    if (!lines.find(line => line.trim())?.startsWith('# ')) fail(`Invalid front matter or H1: ${file}`);
    return;
  }
  const closing = lines.indexOf('---', 1);
  const first = closing > 0 ? lines.slice(closing + 1).find(line => line.trim()) : undefined;
  if (lines[0] !== '---' || closing < 1 || !first?.startsWith('# ')) fail(`Invalid front matter or H1: ${file}`);
}

function withoutFences(text) {
  let fence;
  return text.split(/\r?\n/).map(line => {
    const marker = line.match(/^\s{0,3}(`{3,}|~{3,})/);
    if (marker) {
      if (!fence) fence = marker[1];
      else if (marker[1][0] === fence[0] && marker[1].length >= fence.length) fence = undefined;
      return '';
    }
    return fence ? '' : line;
  }).join('\n');
}

// Local links as { file, anchor }; file is empty when the link points into the same document.
export function localLinks(text) {
  const content = withoutFences(text);
  const targets = [...content.matchAll(/\]\((<[^>]*>|[^)]*)\)/g)].map(match => match[1]);
  for (const match of content.matchAll(/^\s{0,3}\[[^\]^][^\]]*\]:\s*(<[^>]+>|\S+)/gm)) targets.push(match[1]);
  return targets.map(value => {
    const raw = value.trim();
    const target = raw.startsWith('<') ? raw.slice(1, raw.indexOf('>')) : raw.split(/\s+["']/)[0];
    if (!target || /^[a-z][a-z0-9+.-]*:/i.test(target)) return null;
    const mark = target.indexOf('#');
    let file, anchor = mark < 0 ? '' : target.slice(mark + 1);
    try { file = decodeURIComponent(target.split(/[?#]/)[0]); }
    catch { fail(`Link with invalid encoding: ${target}`); }
    // Only the file part is resolved here; an anchor that does not decode stays as written.
    try { anchor = decodeURIComponent(anchor); } catch {}
    return { file, anchor };
  }).filter(Boolean);
}

export function localLinkTargets(text) {
  return localLinks(text).map(link => link.file).filter(Boolean);
}

export function checkManagedBlocks(root, blocks) {
  for (const [path, expected] of Object.entries(blocks)) {
    const toml = extname(path).toLowerCase() === '.toml';
    if (!toml && !['.md', '.mdc'].includes(extname(path).toLowerCase())) continue;
    const file = checkedPath(root, path), bytes = readFileSync(file);
    if ((toml ? tomlManagedBlockDigest(bytes) : managedBlockDigest(bytes)) !== expected) fail(`AgentDevKit block changed or missing: ${path}`);
    const block = toml ? extractTomlManagedBlock(bytes) : extractManagedBlock(bytes);
    const imports = [...block.matchAll(/^@(?:\{([^}\r\n]+)\}|([^\r\n]+))$/gm)]
      .filter(match => !match[2]?.startsWith('['))
      .map(match => ({ target: match[1] || match[2], base: match[1] ? root : dirname(file) }));
    for (const { target, base } of [...localLinkTargets(block).map(target => ({ target, base: dirname(file) })), ...imports]) {
      const destination = resolve(base, target), local = normalize(relative(root, destination));
      if (!local || isAbsolute(local) || local === '..' || local.startsWith('../')) fail(`Reference outside the project: ${path}`);
      if (canonicalEntrypoint(local)) {
        // The user's root entry may be an existing link; do not follow it.
        const item = lstatSync(destination);
        if (!item.isFile() && !item.isSymbolicLink()) fail(`Unavailable reference: ${path}`);
      } else if (!checkedStat(root, checkedPath(root, local))?.isFile()) fail(`Unavailable reference: ${path}`);
    }
  }
}

export function checkMarkdown(root, files, { virtualPaths = new Set() } = {}) {
  for (const file of files) {
    const label = normalize(relative(root, file));
    const text = readFileSync(file, 'utf8');
    checkFrontmatter(text, label);
    for (const target of localLinkTargets(text)) {
      const destination = resolve(dirname(file), target);
      if (!existsSync(destination) && !virtualPaths.has(normalize(relative(root, destination)))) fail(`Missing link: ${label} -> ${target}`);
    }
  }
}

// Outside the hub every document is written in English, with a Portuguese and a Spanish version.
export const translationLanguages = Object.freeze(['pt-BR', 'es']);
const pullRequestTemplate = '.github/PULL_REQUEST_TEMPLATE';
// The documents that live at the root but keep their translations under docs/.
const translatedUnderDocs = ['CHANGELOG.md', 'CONTRIBUTING.md'];
// The hub is installed in English only; the kit's repository keeps its translations in docs/<language>/kit/.
const hub = '.pbai4devs/';

export function translationPath(source, language) {
  if (source === `${pullRequestTemplate}.md`) return `${pullRequestTemplate}/${language}.md`;
  if (source.startsWith(hub)) return `docs/${language}/kit/${source.slice(hub.length)}`;
  if (translatedUnderDocs.includes(source)) return `docs/${language}/${source}`;
  if (source.startsWith('docs/')) return `docs/${language}/${source.slice('docs/'.length)}`;
  return source.replace(/\.md$/i, `.${language}.md`);
}

// The English document a translation belongs to, or null when the path is not a translation.
export function translationSource(path) {
  if (/^\.github\/PULL_REQUEST_TEMPLATE\/(?:pt-BR|es)\.md$/.test(path)) return `${pullRequestTemplate}.md`;
  const kit = /^docs\/(?:pt-BR|es)\/kit\/(.+)$/.exec(path);
  if (kit) return `${hub}${kit[1]}`;
  const mirror = /^docs\/(?:pt-BR|es)\/(.+)$/.exec(path);
  if (mirror) return translatedUnderDocs.includes(mirror[1]) ? mirror[1] : `docs/${mirror[1]}`;
  const suffixed = /^(?!docs\/)(.+)\.(?:pt-BR|es)\.md$/.exec(path);
  return suffixed ? `${suffixed[1]}.md` : null;
}

export function checkDocumentationLanguages(root, files) {
  if (!existsSync(join(root, 'docs/maintainers/languages.md'))) return;
  const paths = new Set(files.map(file => normalize(relative(root, file))));
  for (const path of paths) {
    // An installed project does not translate the hub (the kit's release check requires it),
    // and the entry files at the root are local, generated files.
    if (path.startsWith(hub) || canonicalEntrypoint(path)) continue;
    const source = translationSource(path);
    if (source) {
      // A project may have its own docs/kit/, translated in the same folders.
      const own = path.replace(/^docs\/(?:pt-BR|es)\/kit\//, 'docs/kit/');
      if (!paths.has(source) && !(own !== path && paths.has(own))) fail(`Translation without source: ${path} -> ${source}`);
      continue;
    }
    for (const language of translationLanguages) {
      const translated = translationPath(path, language);
      if (!paths.has(translated)) fail(`Missing ${language} documentation for ${path}: ${translated}`);
    }
  }
}

export function resourcePaths(text) {
  const result = new Set();
  for (const match of text.matchAll(/(?<![\w/.-])\.pbai4devs\/(?:scripts|tools|commands|templates)\/[^\s`'"\[\])]+/g)) {
    let path = match[0].replace(/[.,;:]+$/, '');
    if (/[<>{}$*]/.test(path) || path.split('/').includes('...')) continue;
    try { path = decodeURIComponent(path.split(/[?#]/)[0]); } catch { fail(`Reference with invalid encoding: ${path}`); }
    if (path.split('/').some(part => ['.local', '.cache', 'node_modules'].includes(part)) || /^\.pbai4devs\/tools\/(?:bin|npm-cache)(?:\/|$)/.test(path)) continue;
    result.add(path.replace(/\/$/, ''));
  }
  return [...result].sort();
}

export function checkResourceReferences(root, files) {
  for (const file of files) for (const path of resourcePaths(readFileSync(file, 'utf8'))) {
    const location = resolve(root, path); const child = relative(root, location);
    if (isAbsolute(child) || child === '..' || child.startsWith(`..${sep}`) || path.split('/').some(part => part === '..')) fail(`Reference outside the project: ${path}`);
    let current = root;
    for (const part of child.split(sep)) { current = join(current, part); if (!checkedStat(root, current)) fail(`Missing resource: ${normalize(relative(root, file))} -> ${path}`); }
    if (/\.(?:mjs|cjs|js|md|mdc|json)$/.test(path) && !checkedStat(root, location).isFile()) fail(`Resource must be a file: ${path}`);
  }
}

export function checkCatalog(root, build = buildCatalog) {
  const result = build(root);
  for (const [path, expected] of result.outputs) {
    const file = resolve(root, path); const child = relative(root, file);
    if (isAbsolute(child) || child === '..' || child.startsWith(`..${sep}`)) fail(`Catalog output outside the project: ${path}`);
    if (!checkedStat(root, file)?.isFile() || readFileSync(file, 'utf8') !== expected) fail(`Catalog differs: ${path}; run sync-agents.`);
  }
  return result.catalog;
}

export function checkAgentExtras(root, agents, { installed = null } = {}) {
  for (const agent of agents) {
    if (installed) {
      const files = Object.keys(installed.files).filter(path => path.startsWith(`${agent}/`));
      if (files.some(path => auxiliary.some(name => path === `${agent}/${name}` || path.startsWith(`${agent}/${name}/`)))) fail(`Unexpected managed helper in ${agent}`);
      if (files.some(path => ['README.md', 'INSTRUCTIONS.md'].includes(basename(path)))) fail(`Unexpected managed guide in ${agent}`);
      continue;
    }
    for (const name of auxiliary) if (existsSync(join(root, agent, name))) fail(`Unexpected helper in ${agent}/${name}`);
    const files = new Set();
    walk(root, join(root, agent), files);
    if ([...files].some(file => ['README.md', 'INSTRUCTIONS.md'].includes(basename(file)))) fail(`Unexpected guide in ${agent}`);
  }
}

export const synchronizationTimeoutVariable = 'AGENTDEVKIT_SYNC_CHECK_TIMEOUT_MS';

export function checkSynchronization(root, run = spawnSync, environment = process.env) {
  const configured = Number(environment[synchronizationTimeoutVariable]);
  const timeout = Number.isInteger(configured) && configured > 0 ? configured : 60000;
  const result = run(process.execPath, [join(root, '.pbai4devs/scripts/sync-agents/SCRIPT.mjs'), '--check'], { cwd: root, encoding: 'utf8', timeout });
  if (result.error?.code === 'ETIMEDOUT') {
    fail(`The mirror check exceeded the limit of ${timeout / 1000} s. Run it again on a less busy machine or raise the limit in ${synchronizationTimeoutVariable} (milliseconds).`);
  }
  if (result.error) throw result.error;
  if (result.status !== 0) fail(result.stderr?.trim() || result.stdout?.trim() || 'Mirrors differ.');
}

export function checkLint(root, files, run = spawnSync) {
  const current = join(root, '.pbai4devs/tools/markdownlint-cli2/.local/CURRENT.json');
  const legacy = join(root, '.pbai4devs/tools/markdownlint-cli2/CURRENT.json');
  if (!existsSync(current) && !existsSync(legacy)) return ['markdownlint-cli2=missing; ran the built-in structure and link checks.'];
  const script = join(root, '.pbai4devs/scripts/prepare-tools/SCRIPT.mjs');
  const batches = [[]];
  let size = 0;
  for (const file of files) {
    if (process.platform === 'win32' && size && size + file.length + 3 > 12000) {
      batches.push([]);
      size = 0;
    }
    batches.at(-1).push(file);
    size += file.length + 3;
  }
  return batches.flatMap(batch => {
    const result = run(process.execPath, [script, 'run', 'markdownlint-cli2', ...batch], { cwd: root, encoding: 'utf8', timeout: 60000 });
    if (result.error) throw result.error;
    const output = [result.stdout, result.stderr].filter(Boolean).join('\n').trim();
    if (result.status !== 0) fail(output.split('\n').filter(line => !line.startsWith('Finding:')).join('\n') || 'Markdown lint failed.');
    return output.split('\n').filter(line => /^(?:Linting:|Summary:)/.test(line));
  });
}

export function verifyResources({ root = projectRoot, sourceOnly = false, synchronize = checkSynchronization, lint = checkLint, catalogCheck = checkCatalog } = {}) {
  requireNode();
  const installed = sourceOnly ? null : ownership(root);
  const built = sourceOnly ? buildCatalog(root) : null;
  if (!sourceOnly) { synchronize(root); catalogCheck(root); }
  const registry = sourceOnly ? { agents: [], paths: [] } : registryRoots(root);
  const files = collectMarkdown(root, registry, { installed });
  const virtualPaths = new Set(sourceOnly ? [...built.outputs.keys(), adapterManifestPath, legacyManifest.path] : []);
  checkMarkdown(root, files, { virtualPaths });
  if (sourceOnly) checkDocumentationLanguages(root, files);
  if (installed) checkManagedBlocks(root, installed.blocks);
  checkResourceReferences(root, files);
  checkAgentExtras(root, registry.agents, { installed });
  return { files, messages: [...lint(root, files), 'resources=passed'] };
}

export function main(args = process.argv.slice(2), options = {}) {
  requireNode();
  if (args.length === 1 && ['--help', '-h'].includes(args[0])) { console.log('Usage: node .pbai4devs/scripts/check-resources/SCRIPT.mjs [--source-only]'); return 0; }
  if (args.length && !(args.length === 1 && args[0] === '--source-only')) fail('Invalid option; use --help.');
  if (args.includes('--source-only')) options = { ...options, sourceOnly: true };
  for (const message of verifyResources(options).messages) console.log(message);
  return 0;
}

if (isMain(import.meta.url)) {
  try { process.exitCode = main(); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
