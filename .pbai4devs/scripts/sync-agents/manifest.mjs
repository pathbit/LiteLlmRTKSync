import { posix } from 'node:path';
import { adapters, resolveAdapters } from '../lib/adapters.mjs';
import { clientResourcePath, resourcePath } from '../lib/resource-path.mjs';
import { planClaudeRule } from '../lib/claude-rule-scope.mjs';
import { currentManifestRow, isEmptyManifest, isGeneratedManifest } from '../lib/adapter-manifest.mjs';
import { auxiliary, fail, read, stat, reserved, principals, sorted } from './shared.mjs';
import { header, legacyCopilotPrompt } from './references.mjs';

const layouts = new Set(['grouped', 'flat', 'file', 'mdc', 'instructions', 'prompt', 'command-skill', 'agent-file', 'none']);
export const migrateClients = 'Review legacy clients with agentdevkit update --dry-run and select active clients with --agents.';

export function parseManifest(rows, configText, { absolute, safe, preserveBoundary, preserveNativeType, installed, privateStage }) {
  const agents = new Map();
  const formats = new Map();
  const fallbacks = new Map();
  const discoveries = new Set();
  const ignoreRoots = new Set();
  const natives = [];
  const legacy = [];
  function ignoreRoot(target) {
    if (!/^\.[^/]+$/.test(target) || reserved.has(target.toLowerCase())) fail(`Invalid agent folder: ${target}`);
    const info = preserveBoundary(target) ? null : stat(safe(target));
    preserveNativeType(target, info, 'isDirectory');
    for (const known of ignoreRoots) if (known !== target && known.toLowerCase() === target.toLowerCase()) fail('Agent roots differ only in letter case.');
    ignoreRoots.add(target);
  }
  for (const [index, saved] of rows.entries()) {
    const row = currentManifestRow(saved);
    if (!row || row.startsWith('#')) continue;
    const fields = row.split('|');
    if (fields.length < 2 || fields.length > 4) fail('Invalid fields in the manifest.');
    if (fields.slice(1).some(field => field.split('/')[0].toLowerCase() === '.gemini')) fail(migrateClients);
    const [type, target, source = '', metadata = ''] = fields;
    if (!preserveBoundary(target)) safe(target);
    if (type === 'agent') {
      if (fields.length > 3) fail(`Invalid agent folder: ${target}`);
      ignoreRoot(target);
      const mode = source || 'grouped';
      if (!['grouped', 'flat'].includes(mode)) fail(`Invalid layout: ${mode}`);
      for (const known of agents.keys()) if (known !== target && known.toLowerCase() === target.toLowerCase()) fail('Agent roots differ only in letter case.');
      if (agents.has(target) && agents.get(target) !== mode) fail(`Conflicting layouts: ${target}`);
      agents.set(target, mode);
    } else if (type === 'format') {
      if (fields.length !== 4 || !Object.hasOwn(principals, source) || !layouts.has(metadata)) fail(`Invalid format: ${row}`);
      if (source === 'skills' && !['grouped', 'flat', 'none'].includes(metadata)) fail(`Skills require the grouped, flat, or none format: ${row}`);
      if ((metadata === 'mdc' || metadata === 'instructions') && source !== 'rules' || metadata === 'prompt' && source !== 'commands' || metadata === 'agent-file' && source !== 'agents') fail(`The format does not fit the resource: ${row}`);
      if (metadata === 'command-skill' && (target !== '.github' || source !== 'commands')) fail(`Command skills require the Copilot command layout: ${row}`);
      const key = `${target}/${source}`;
      if (formats.has(key)) fail(`Duplicate format: ${key}`);
      // Older project manifests still use the prompt format. Treat it as
      // the current layout so direct sync cannot reintroduce legacy prompts.
      formats.set(key, target === '.github' && metadata === 'prompt' ? 'command-skill' : metadata);
    } else if (type === 'discovery') {
      if (fields.length !== 3 || target !== '.agents' || source !== 'antigravity' || discoveries.has(target)) fail(`Invalid discovery: ${row}`);
      discoveries.add(target);
    } else if (type === 'fallback') {
      if (fields.length !== 4 || metadata !== 'skills' || target === source || fallbacks.has(target)) fail(`Invalid fallback: ${row}`);
      fallbacks.set(target, source);
    } else if (type === 'gitignore') {
      if (fields.length !== 2) fail('gitignore accepts only the target folder.');
      ignoreRoot(target);
    } else if (type === 'document') legacy.push(index);
    else if (type === 'native') {
      if (legacyCopilotPrompt(target)) {
        fail('Copilot legacy prompt mappings require review. Use a command source under .pbai4devs/commands with format|.github|commands|command-skill.');
      }
      safe(source);
      if (metadata) {
        safe(metadata);
        if (posix.dirname(metadata) !== posix.dirname(source) || !/\.ya?ml$/.test(metadata)) fail(`Metadata is outside the source folder or is not YAML: ${metadata}`);
        if (stat(absolute(source))?.isFile()) {
          if (!stat(absolute(metadata))?.isFile()) fail(`Missing metadata: ${metadata}`);
          const text = read(absolute(metadata));
          if (text.slice(header(text).length).trim()) fail(`Metadata must contain only YAML: ${metadata}`);
        }
      }
      natives.push({ target, source, metadata, index });
    } else fail(`Invalid type in the manifest: ${type}`);
  }
  const generatedConfig = isGeneratedManifest(configText);
  if (!agents.size && !isEmptyManifest(configText)) fail('No agent is registered; check the manifest.');
  if (!privateStage && installed?.clients) {
    const active = resolveAdapters(installed.clients, { stored: true });
    const invalidSkillRoot = active.skillRoots.some(root => agents.has(root) && (
      discoveries.has(root) || Object.keys(principals).some(kind => kind !== 'skills' && formats.get(`${root}/${kind}`) !== 'none')
      || natives.some(({ target }) => target.startsWith(`${root}/`) && !target.startsWith(`${root}/skills/`))
    ));
    if ((generatedConfig || !active.roots.length) && (
      active.roots.some(root => !ignoreRoots.has(root)) || [...ignoreRoots].some(root => !active.roots.includes(root))
    ) || invalidSkillRoot) {
      fail('The manifest differs from the selected clients. Check agentdevkit sync --dry-run before syncing.');
    }
  }
  for (const key of formats.keys()) if (!agents.has(key.split('/')[0])) fail(`Format outside the agents: ${key}`);
  for (const [target, source] of fallbacks) if (!agents.has(target) || !agents.has(source) || formats.get(`${target}/skills`) !== 'none' || formats.get(`${source}/skills`) === 'none') fail(`Fallback outside the agents: ${target}`);
  for (const root of discoveries) if (!agents.has(root)) fail(`Discovery outside the agents: ${root}`);
  return { agents, formats, fallbacks, discoveries, ignoreRoots, natives, legacy };
}

export function selectedEntrypoints({ agents, formats, fallbacks, discoveries }, installed) {
  const skillProviders = new Set(fallbacks.values());
  const manifestClients = adapters.filter(({ root }) => agents.has(root) && (
    !skillProviders.has(root) || discoveries.has(root)
    || Object.keys(principals).some(kind => kind !== 'skills' && formats.get(`${root}/${kind}`) !== 'none')
  )).map(({ id }) => id);
  const clients = installed ? installed.clients : manifestClients.length ? manifestClients : ['none'];
  return resolveAdapters(clients, { stored: true }).entrypoints;
}

export function resolveNativeTargets({ agents, formats, fallbacks, natives }, built, {
  check, safe, absolute, preserveUnknown, unavailable, managed, referenceFile,
}) {
  const sources = new Map(Object.keys(principals).flatMap(kind => built.catalog[kind].map(entry => [entry.path, kind])));
  const rules = new Map(built.catalog.rules.map(rule => [rule.path, rule]));
  const entries = new Map();
  const commandSkillTargets = [];
  const folded = new Map();
  const omittedClaude = new Map();
  const invalidClaude = new Map();
  const claudeScopeBoundaries = new Set();
  const commandTargets = formats.get('.github/commands') === 'command-skill'
    ? new Set(built.catalog.commands.map(command => `.github/${resourcePath(command.path, 'commands', 'command-skill')}`))
    : new Set();
  const skillTargets = new Set(commandTargets.size ? built.catalog.skills.map(skill => `.github/skills/${posix.basename(posix.dirname(skill.path)).toLowerCase()}/skill.md`) : []);
  const nativeTargets = new Map(natives.map(({ target, source }) => [target.toLowerCase(), source]));
  function commandSkillTarget(target, source) {
    const occupied = value => {
      const path = value.toLowerCase();
      return skillTargets.has(path) || folded.has(path) || nativeTargets.has(path) && nativeTargets.get(path) !== source;
    };
    if (!occupied(target)) return target;
    const slug = posix.basename(posix.dirname(target));
    for (let index = 1; ; index++) {
      const suffix = index === 1 ? '' : `-${index}`;
      const name = `command-${slug.slice(0, 64 - 'command-'.length - suffix.length).replace(/-+$/, '')}${suffix}`;
      const candidate = `.github/skills/${name}/SKILL.md`;
      if (!occupied(candidate) && !commandTargets.has(candidate)) return candidate;
    }
  }
  function add(target, source, metadata = '', commandSkill = false) {
    if (preserveUnknown(target)) {
      if (target.startsWith('.claude/rules/')) claudeScopeBoundaries.add(target);
      return;
    }
    safe(target);
    const alias = folded.get(target.toLowerCase());
    if (alias && alias !== target) fail(`Targets differ only in letter case: ${target}`);
    const previous = entries.get(target);
    if (previous && (previous.source !== source || (previous.metadata && metadata && previous.metadata !== metadata))) fail(`Conflicting targets or metadata: ${target}`);
    entries.set(target, { source, metadata: metadata || previous?.metadata || '', ...(commandSkill || previous?.commandSkill ? { commandSkill: true } : {}) });
    folded.set(target.toLowerCase(), target);
  }
  for (const [source, kind] of sources) {
    for (const [agent, mode] of agents) {
      const format = formats.get(`${agent}/${kind}`) || mode;
      if (format === 'none') {
        const primary = kind === 'skills' && fallbacks.get(agent);
        if (!primary) continue;
        const primaryFormat = formats.get(`${primary}/${kind}`) || agents.get(primary);
        const primaryTarget = `${primary}/${resourcePath(source, kind, primaryFormat)}`;
        if (!unavailable(primaryTarget)) continue;
        const target = `${agent}/${resourcePath(source, kind, mode)}`;
        if (unavailable(target)) fail(`Skill unavailable: ${source}; paths ${primaryTarget} and ${target} are blocked.`);
        add(target, source);
        continue;
      }
      const nativeTarget = `${agent}/${resourcePath(source, kind, format)}`;
      const explicitMetadata = natives.some(native => native.target === nativeTarget && native.source === source && native.metadata);
      const path = clientResourcePath(source, kind, format, agent, rules.get(source), explicitMetadata);
      if (path === null) {
        omittedClaude.set(nativeTarget, { source, trigger: rules.get(source)?.trigger });
        continue;
      }
      const target = `${agent}/${path}`;
      if (legacyCopilotPrompt(target)) fail('Use format|.github|commands|command-skill for Copilot commands.');
      if (format === 'command-skill') {
        const routed = commandSkillTarget(target, source);
        commandSkillTargets.push(routed);
        add(routed, source, '', true);
      } else add(target, source);
    }
  }
  const missing = [];
  for (const native of natives) {
    const { target, source, metadata } = native;
    if (!Object.entries(principals).some(([kind, name]) => source.startsWith(`.pbai4devs/${kind}/`) && source.slice(`.pbai4devs/${kind}/`.length).includes('/') && posix.basename(source) === name)) fail(`A source must be a resource in .pbai4devs; this document is not allowed: ${source}`);
    if (stat(absolute(source))?.isFile() && !sources.has(source)) fail(`Native source is not in the canonical catalog: ${source}`);
    if (!managed(target)) fail(`Native target is outside the agents: ${target}`);
    const scope = target.split('/')[1].toLowerCase();
    if ([...auxiliary, 'workflows'].includes(scope) || ['readme.md', 'instructions.md'].includes(posix.basename(target).toLowerCase()) || !/\.(md|mdc)$/i.test(target)) fail(`Native target is not allowed: ${target}`);
    if (target.startsWith('.claude/rules/') && rules.has(source)) {
      const scope = planClaudeRule({ trigger: rules.get(source).trigger, nativeMetadata: metadata ? read(safe(metadata)) : undefined });
      if (scope.status !== 'ready') {
        if (!check) fail(`Claude scope is invalid or unverified: ${target}: ${scope.reason || scope.status}.`);
        invalidClaude.set(target, scope.reason || scope.status);
        entries.delete(target); folded.delete(target.toLowerCase());
        continue;
      }
    }
    if (target.startsWith('.github/instructions/') && target.endsWith('.instructions.md') && rules.has(source) && ['manual', 'model_decision'].includes(rules.get(source).trigger) && !metadata) {
      const existing = stat(safe(target));
      // A human's existing frontmatter remains authoritative. Creating or
      // refreshing a native instruction without metadata would broaden it.
      if (!existing?.isFile() || referenceFile(target)) fail(`A ${rules.get(source).trigger} rule requires explicit native YAML for ${target}.`);
    }
    if (stat(absolute(source))?.isFile()) add(target, source, metadata);
    else missing.push(native);
  }
  for (const target of omittedClaude.keys()) if (entries.has(target)) fail(`Ambiguous Claude target between an unscoped rule and another source: ${target}.`);
  const targets = sorted(entries.keys());
  for (const target of targets) {
    const parts = target.split('/');
    while (parts.length > 1) {
      parts.pop();
      if (folded.has(parts.join('/').toLowerCase())) fail(`A target is also an ancestor of another target: ${target}`);
    }
  }
  return { sources, rules, entries, omittedClaude, invalidClaude, claudeScopeBoundaries, missing, targets, commandSkillTargets };
}
