#!/usr/bin/env node
import { lstatSync, readFileSync, realpathSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { isMain, projectRoot, requireNode } from '../lib/runtime.mjs';
import { stateFile } from '../lib/state-path.mjs';
import { legacyFlags, legacyStateKeys, legacyStatuses } from '../lib/legacy-names.mjs';

const limit = 'The state does not prove the evidence and does not stop an agent from writing.';
const blocked = reason => ({ status: 'blocked', reason, limit });
// Files written by earlier versions keep their keys and values; they are read, never rewritten.
const current = (names, value) => Object.hasOwn(names, value) ? names[value] : value;

// Read only the two indicators; never print arbitrary state content.
export function verifyConfiguration(root = projectRoot, { preparationOnly = false } = {}) {
  requireNode();
  try {
    root = realpathSync(resolve(root));
    const parts = stateFile(root).split('/');
    let file = root; let info;
    for (let index = 0; index < parts.length; index++) {
      file = join(file, parts[index]);
      info = lstatSync(file);
      if (info.isSymbolicLink() || (index < parts.length - 1 && !info.isDirectory())) return blocked('state-unsafe');
    }
    if (!info.isFile() || info.size > 1024 * 1024) return blocked('state-invalid');
    const text = readFileSync(file, 'utf8').replaceAll('\r\n', '\n');
    const header = text.match(/^---\n([\s\S]*?)\n---(?:\n|$)/)?.[1];
    if (header === undefined) return blocked('state-invalid');
    const values = {};
    for (const line of header.split('\n')) {
      if (!line.trim() || line.trimStart().startsWith('#') || /^[ \t]/.test(line)) continue;
      // Explicit mapping keys and merge keys may hide duplicate indicators.
      if (/^(?:\?|<<\s*:)/.test(line)) return blocked('state-invalid');
      const match = line.match(/^("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[a-zA-Z_][a-zA-Z0-9_.-]*)[ \t]*:(.*)$/);
      if (!match) return blocked('state-invalid');
      if (/^[!&*]/.test(match[2].trim())) return blocked('state-invalid');
      let key = match[1];
      if (key.startsWith('"')) {
        try { key = JSON.parse(key); } catch { return blocked('state-invalid'); }
      } else if (key.startsWith("'")) key = key.slice(1, -1).replaceAll("''", "'");
      key = current(legacyStateKeys, key);
      if (!['preparation', 'technical_setup'].includes(key)) continue;
      if (Object.hasOwn(values, key)) return blocked('state-invalid');
      const scalar = match[2].trim().match(/^([a-z]+|'[a-z]+'|"[a-z]+")(?:[ \t]+#.*)?$/)?.[1];
      const value = scalar && current(legacyStatuses, scalar.replace(/^['"]|['"]$/g, ''));
      if (value !== 'done' && value !== 'pending') return blocked('state-invalid');
      values[key] = value;
    }
    if (!Object.hasOwn(values, 'preparation') || !preparationOnly && !Object.hasOwn(values, 'technical_setup')) return blocked('state-invalid');
    if (values.preparation !== 'done') return blocked(preparationOnly ? 'preparation-pending' : 'configuration-pending');
    if (!preparationOnly && values.technical_setup !== 'done') return blocked('configuration-pending');
    const { technical_setup: technicalSetup, ...state } = values;
    return { status: 'check-evidence', state: { ...state, ...(technicalSetup && { technicalSetup }) }, limit };
  } catch (error) {
    if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return blocked('state-missing');
    return blocked('state-inaccessible-or-unsafe');
  }
}

export function main(args = process.argv.slice(2)) {
  if (args.length && !(args.length === 1 && current(legacyFlags, args[0]) === '--preparation')) throw new Error('Usage: check-configuration [--preparation].');
  const report = verifyConfiguration(projectRoot, { preparationOnly: args.length === 1 });
  console.log(JSON.stringify(report));
  return report.status === 'blocked' ? 1 : 0;
}

if (isMain(import.meta.url)) {
  try { process.exitCode = main(); }
  catch (error) { console.error(error.message); process.exitCode = 2; }
}
