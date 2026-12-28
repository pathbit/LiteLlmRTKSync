#!/usr/bin/env node
import { collectErrorDiagnostics } from '../lib/error-reporting.mjs';
import { requireNode, isMain } from '../lib/runtime.mjs';
import { fail } from './shared.mjs';
import { synchronize } from './synchronize.mjs';

// agentdevkit-manifest: selective-clients-v1
export { gitIndexStatIdentityMatches } from './git-safety.mjs';
export { header, isReference } from './references.mjs';
export { resourcePath } from '../lib/resource-path.mjs';
export { createPrivateSyncStage } from './private-stage.mjs';
export { synchronize, synchronizePrivateStage } from './synchronize.mjs';

// Internal planning evidence only: paths do not describe every filesystem
// effect and are not a backup or permission to mutate a project.
export function inspectSyncEffects(options = {}) {
  return synchronize({ ...options, check: true, inspectEffects: true });
}

export function main(args = process.argv.slice(2)) {
  requireNode();
  const options = {};
  for (let index = 0; index < args.length; index++) {
    const option = args[index];
    if (option === '--check') options.check = true;
    else if (option === '--force') options.force = true;
    else if (option === '--root') {
      if (!args[index + 1] || args[index + 1].startsWith('--')) fail('--root requires a path.');
      options.root = args[++index];
    // legacy-name: a removed option that is still recognized.
    } else if (option === '--documento') fail('--documento was removed: only skills, agents, commands, and rules are synced.');
    else fail(`Unknown option: ${option}`);
  }
  return synchronize(options).exitCode;
}

if (isMain(import.meta.url)) {
  try { process.exitCode = main(); }
  catch (error) {
    const knownCode = /^(EIO|EACCES|EPERM|ENOENT|EEXIST|ENOSPC|EXDEV|ENOTSUP|EOPNOTSUPP|E_CHANGED|E_PROTECTED_METADATA|E_METADATA_COPY|E_METADATA_UNSUPPORTED|E_RECOVERY_[A-Z_]{1,40})$/.test(error.code);
    if (error.recovery) {
      console.error(`Sync stopped. Cause: ${knownCode ? error.code : 'operation failure'}.`);
      const state = error.recovery;
      if (Number.isSafeInteger(state.generation)) console.error(`Observed generation: ${state.generation}.`);
      if (state.phase === 'claim' || state.phase === 'begin') console.error(`Observed phase: ${state.phase}.`);
      if (error.operation?.publication === 'possible' && ['claim', 'begin', 'done', 'resolved'].includes(error.operation.kind)) {
        console.error(`Publication of the ${error.operation.kind} record is uncertain. Observed journal status: ${error.recovery.status}.`);
      }
      const backup = error.transaction?.backup ?? error.recovery.backup;
      if (backup) console.error(`Operation backup: ${JSON.stringify(backup)}`);
      console.error('Stop other processes that write to the project, keep a copy of it, and compare the paths with the manifest. Run agentdevkit recovery.');
    } else if (knownCode && error.metadataTargetVerified === true && typeof error.path === 'string') {
      console.error(`Sync stopped. Cause: ${error.code}. Path: ${JSON.stringify(error.path)}.`);
    } else {
      const message = String(error.message), limit = 1200;
      console.error(message.length <= limit ? message : `${message.slice(0, limit)}… (${message.length - limit} more characters)`);
    }
    const diagnostics = collectErrorDiagnostics(error);
    const paths = [...new Set([...diagnostics.preservedPaths, ...diagnostics.cleanupFailures.map(item => item.path)])];
    if (paths.length) console.error(`Review preserved paths: ${paths.slice(0, 5).map(path => JSON.stringify(path)).join(', ')}${paths.length > 5 ? ` (+${paths.length - 5})` : ''}`);
    if (paths.length) console.error('These paths may hold partial data or data from another source. Keep them and review them before recovering.');
    if (diagnostics.possiblePartial) console.error('The operation may have left changes behind. Stop other processes and review the project before trying again.');
    if (diagnostics.truncated) console.error('Additional diagnostics were limited.');
    process.exitCode = 2;
  }
}
