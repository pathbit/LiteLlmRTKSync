import { posix } from 'node:path';
import { currentLayout } from './adapter-manifest.mjs';
const principals = { skills: 'SKILL.md', agents: 'AGENT.md', commands: 'COMMAND.md', rules: 'RULE.md' };
const layouts = new Set(['grouped', 'flat', 'file', 'mdc', 'instructions', 'prompt', 'command-skill', 'agent-file']);
const fail = message => { throw new Error(message); };
// File Layouts preserve the groups, removing only the main name.
export function resourcePath(source, kind, layout = 'grouped') {
  const mode = currentLayout(layout);
  if (!Object.hasOwn(principals, kind) || !layouts.has(mode)) fail(`Invalid format: ${kind}/${mode}`);
  const path = source.slice('.pbai4devs/'.length);
  if (mode === 'grouped') return path;
  const slug = posix.basename(posix.dirname(source));
  if (mode === 'command-skill') {
    if (kind !== 'commands' || slug.length > 64 || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug)) fail(`Invalid Copilot command skill name: ${source}`);
    return `skills/${slug}/SKILL.md`;
  }
  if (mode === 'flat') {
    if (!/^[a-z0-9-]+$/.test(slug)) fail(`Invalid name for a flat layout: ${source}`);
    return kind === 'skills' ? `skills/${slug}/SKILL.md` : `${kind}/${slug}.md`;
  }
  if (kind === 'skills') fail(`Skills need the grouped or flat format: ${mode}`);
  const folder = posix.dirname(path);
  const extensions = { file: '.md', mdc: '.mdc', instructions: '.instructions.md', prompt: '.prompt.md', 'agent-file': '.agent.md' };
  const scopes = { instructions: 'instructions', prompt: 'prompts' };
  return `${scopes[mode] || kind}${folder.slice(kind.length)}${extensions[mode]}`;
}

// Copilot CLI loads instructions without applyTo globally; scopes without
// proven equivalent are available only as explicit reference.
export function clientResourcePath(source, kind, mode, agent, rule, explicitMetadata = false) {
  // Claude carries rules without paths globally.
  // the origin remains explicitly accessible in the hub; do not create mirror.
  if (agent === '.claude' && kind === 'rules' &&
      (['manual', 'model_decision'].includes(rule?.trigger) || rule?.trigger === 'glob' && !explicitMetadata)) return null;
  if (agent === '.github' && kind === 'rules' && currentLayout(mode) === 'instructions' &&
      ['manual', 'model_decision'].includes(rule?.trigger) && !explicitMetadata) {
    return resourcePath(source, kind, 'grouped');
  }
  return resourcePath(source, kind, mode);
}
