import { lstatSync } from 'node:fs';
import { join } from 'node:path';

// Preserve legacy installations until the CLI migrates them. Do not silently
// choose between two independently populated state trees.
export function stateDirectory(root) {
  const inspect = relative => {
    let item;
    try { item = lstatSync(join(root, relative)); }
    catch (error) { if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return null; throw error; }
    if (item.isSymbolicLink()) throw new Error(`Symbolic link: ${relative}`);
    if (!item.isDirectory()) throw new Error(`Invalid state folder: ${relative}`);
    return item;
  };
  if (!inspect('.pbai4devs')) return '.pbai4devs/state';
  const current = inspect('.pbai4devs/state');
  const legacy = inspect('.pbai4devs/estado'); // legacy-name: the earlier state folder
  if (current && legacy) throw new Error('Both .pbai4devs/state and .pbai4devs/estado exist; preserve the data and resolve the conflict before continuing.'); // legacy-name: the earlier state folder
  return legacy ? '.pbai4devs/estado' : '.pbai4devs/state'; // legacy-name: the earlier state folder
}

// legacy-name: the earlier file.
// Installations made by earlier versions keep configuracao/ESTADO.md, also after estado/ moves to state/.
export function stateFile(root) {
  const directory = stateDirectory(root);
  // legacy-name: the earlier file.
  const earlier = `${directory}/configuracao/ESTADO.md`;
  // legacy-name: the earlier folder.
  if (directory === '.pbai4devs/estado') return earlier;
  const current = `${directory}/configuration/STATE.md`;
  const present = relative => {
    try { lstatSync(join(root, relative)); return true; }
    catch (error) { if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return false; throw error; }
  };
  if (!present(earlier)) return current;
  // The project's file keeps its earlier name; a second one beside it would split the decisions.
  if (present(current)) throw new Error(`${earlier} and ${current} both exist; keep one and resolve the conflict.`);
  return earlier;
}
