#!/usr/bin/env node
import { main } from '../../scripts/prepare-tools/SCRIPT.mjs';

try { process.exitCode = await main(['--tool', "markdownlint-cli2", ...process.argv.slice(2)]); }
catch (error) { console.error(error.message); process.exitCode = 1; }
