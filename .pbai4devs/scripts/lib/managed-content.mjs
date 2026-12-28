import { createHash } from 'node:crypto';
import { readdirSync } from 'node:fs';

export const managedBegin = '<!-- BEGIN AGENTDEVKIT -->';
export const managedEnd = '<!-- END AGENTDEVKIT -->';
export const nativeZcodeAgent = path => /^\.zcode\/agents\/[^/]+\.md$/.test(path);
const digest = value => createHash('sha256').update(value).digest('hex');
const fail = message => { throw Object.assign(new Error(message), { code: 'E_MANAGED_BLOCK' }); };

export function canonicalEntrypoint(path) {
  return ['AGENTS.md', 'CLAUDE.md', 'GEMINI.md'].find(name => name.toLowerCase() === path.toLowerCase()) || null;
}

export function resolveEntrypoint(root, canonical) {
  if (!canonicalEntrypoint(canonical)) fail(`Unknown entry point: ${canonical}`);
  let names;
  try { names = readdirSync(root); }
  catch (error) { if (error.code === 'ENOENT') return canonical; throw error; }
  const matches = names.filter(name => name.toLowerCase() === canonical.toLowerCase());
  if (matches.length > 1) fail(`Ambiguous entry points: ${matches.sort().join(', ')}`);
  return matches[0] || canonical;
}

// The line the kit writes inside a block of a project file, in each language it can be installed with.
const referenceWords = { pt: ['Leia e siga', 'origem'], en: ['Read and follow', 'source'], es: ['Lee y sigue', 'origen'] };
const translate = (text, [read, source], [toRead, toSource]) => text
  .replace(new RegExp(`^${read} `, 'gm'), `${toRead} `).replaceAll(`[${source}](`, `[${toSource}](`);
// Generated text is written in English; a saved line may be in any of the installation languages.
const englishReference = text => Object.values(referenceWords).reduce((value, words) => translate(value, words, referenceWords.en), text);
export const localizeReference = (text, language) => translate(englishReference(text), referenceWords.en, referenceWords[language] ?? referenceWords.pt);

export function entrypointReference(root, path, language) {
  const canonical = canonicalEntrypoint(path);
  if (canonical === 'AGENTS.md') return localizeReference('Read and follow [.pbai4devs/INSTRUCTIONS.md](.pbai4devs/INSTRUCTIONS.md).', language);
  if (canonical === 'CLAUDE.md') return `@${resolveEntrypoint(root, 'AGENTS.md')}`;
  if (canonical === 'GEMINI.md') return `@./${resolveEntrypoint(root, 'AGENTS.md')}`;
  fail(`Unknown entry point: ${path}`);
}

export function renderEntrypointImports(root, text) {
  const name = resolveEntrypoint(root, 'AGENTS.md');
  return text.replace(/^(@(?:\.\/)?)AGENTS\.md(?=\r?$)/gim, (_match, prefix) => `${prefix}${name}`);
}

export const agentLanguageInstruction = {
  pt: 'Responda em português do Brasil, salvo quando o usuário solicitar outro idioma.',
  en: 'Respond in English unless the user requests another language.',
  es: 'Responde en español salvo que el usuario solicite otro idioma.',
};

export function renderProjectEntrypoint(root, canonical, template, language) {
  const content = canonical === 'AGENTS.md'
    ? template.replace(/^(# .+)\r?\n(?:\r?\n)?/m, `$1\n\n${agentLanguageInstruction[language]}\n\n`)
    : template;
  return renderEntrypointImports(root, content);
}

export function managedText(value) {
  const text = Buffer.isBuffer(value) ? new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(value) : String(value ?? '');
  if (text.includes('\0')) fail('Binary content cannot receive Markdown instructions.');
  return text;
}

function locate(value) {
  const text = managedText(value);
  let fence = null, start = null, finish = null, offset = 0;
  for (const match of text.matchAll(/([^\r\n]*)(\r\n|\r|\n|$)/g)) {
    if (!match[0]) continue;
    const line = match[1];
    const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
    if (fence) {
      if (marker && marker[1][0] === fence[0] && marker[1].length >= fence.length && !marker[2].trim()) fence = null;
    } else if (marker) fence = marker[1];
    else if (line === managedBegin) {
      if (start !== null || finish !== null) fail('Duplicate AgentDevKit markers.');
      start = offset;
    } else if (line === managedEnd) {
      if (start === null || finish !== null) fail('Incomplete AgentDevKit markers.');
      finish = offset + line.length;
    }
    offset += match[0].length;
  }
  if ((start === null) !== (finish === null)) fail('Incomplete AgentDevKit markers.');
  return { text, start, finish, fence, block: start === null ? null : text.slice(start, finish) };
}

export function extractManagedBlock(value) { return locate(value).block; }
export function managedBlockDigest(value) { const block = extractManagedBlock(value); return block === null ? null : digest(block); }

export function mergeManagedContent(value, body, { expectedHash, eolMode } = {}) {
  const current = locate(value), eol = current.text.match(eolMode === 'toml' ? /\r\n|\n/ : /\r\n|\n|\r/)?.[0] || '\n';
  const content = managedText(body).trim().replace(/\r\n|\r|\n/g, eol);
  if (!content || content.includes(managedBegin) || content.includes(managedEnd)) fail('Invalid AgentDevKit reference.');
  const block = `${managedBegin}${eol}${content}${eol}${managedEnd}`;
  // Without a saved hash, the same line in another language is still the kit's own block.
  if (current.block !== null && (expectedHash ? digest(current.block) !== expectedHash : englishReference(current.block) !== englishReference(block))) fail('The AgentDevKit block was changed; content preserved.');
  if (current.fence && current.block === null) fail('Unclosed Markdown code block; content preserved.');
  const separator = !current.text || current.text.endsWith(eol + eol) ? '' : /[\r\n]$/.test(current.text) ? eol : eol + eol;
  const text = current.block === null ? `${current.text}${separator}${block}${eol}`
    : current.text.slice(0, current.start) + block + current.text.slice(current.finish);
  return { text, block, sha256: digest(block), changed: text !== current.text };
}

export function stripManagedContent(value, expectedHash) {
  const current = locate(value);
  if (current.block === null) return current.text;
  if (!expectedHash || digest(current.block) !== expectedHash) fail('The AgentDevKit block was changed; content preserved.');
  // Remove the lines of the block, not only its text. When the block ends the file, the blank line
  // that mergeManagedContent wrote before it leaves too; text written after the block keeps it.
  const lineEnd = /(?:\r\n|\r|\n)$/;
  let before = current.text.slice(0, current.start);
  const after = current.text.slice(current.finish).replace(/^(?:\r\n|\r|\n)/, '');
  const separator = after ? null : lineEnd.exec(before);
  if (separator && lineEnd.test(before.slice(0, separator.index))) before = before.slice(0, separator.index);
  return before + after;
}
