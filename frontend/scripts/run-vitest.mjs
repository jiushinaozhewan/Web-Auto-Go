import { spawn } from 'node:child_process';
import path from 'node:path';

const vitestEntry = path.resolve(process.cwd(), 'node_modules/vitest/vitest.mjs');
const child = spawn(process.execPath, [vitestEntry, 'run', ...process.argv.slice(2)], {
  cwd: process.cwd(),
  stdio: 'inherit',
  shell: false,
});

child.on('exit', (code) => {
  process.exit(code ?? 1);
});
