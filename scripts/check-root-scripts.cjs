const fs = require('node:fs');
const path = require('node:path');

const packageJsonPath = path.resolve(__dirname, '..', 'package.json');
const packageJson = JSON.parse(fs.readFileSync(packageJsonPath, 'utf8'));
const tauriConfigPath = path.resolve(__dirname, '..', 'src-tauri', 'tauri.conf.json');
const tauriConfig = JSON.parse(fs.readFileSync(tauriConfigPath, 'utf8'));

const scriptEntries = Object.entries(packageJson.scripts || {});
const checkedCommands = [
  ...scriptEntries.map(([name, command]) => [`package.json scripts.${name}`, command]),
  ['src-tauri tauri.conf.json build.beforeDevCommand', tauriConfig.build?.beforeDevCommand],
  ['src-tauri tauri.conf.json build.beforeBuildCommand', tauriConfig.build?.beforeBuildCommand],
];

const pnpmCommands = checkedCommands.filter(([, command]) => /\bpnpm\b/.test(String(command || '')));

if (pnpmCommands.length > 0) {
  console.error('Workspace entry commands must not require pnpm in this npm-based local setup:');
  for (const [name, command] of pnpmCommands) {
    console.error(`- ${name}: ${command}`);
  }
  process.exit(1);
}

console.log('Workspace entry commands do not require pnpm.');
