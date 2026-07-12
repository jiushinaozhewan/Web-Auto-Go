const fs = require('node:fs');
const path = require('node:path');

const entryPath = path.resolve(__dirname, '..', 'frontend', 'src', 'main.tsx');
const entry = fs.readFileSync(entryPath, 'utf8');

const checks = [
  {
    passed: /from ['"]\.\/AppNew['"]/.test(entry),
    message: 'frontend/src/main.tsx should render the tested AppNew shell.',
  },
  {
    passed: /import ['"]\.\/index\.css['"]/.test(entry),
    message: 'frontend/src/main.tsx should load the Tailwind/shadcn stylesheet.',
  },
  {
    passed: !/from ['"]antd['"]/.test(entry),
    message: 'frontend/src/main.tsx should not wrap the legacy Ant Design shell.',
  },
];

const failures = checks.filter((check) => !check.passed);

if (failures.length > 0) {
  console.error('Frontend entry does not match the tested application shell:');
  for (const failure of failures) {
    console.error(`- ${failure.message}`);
  }
  process.exit(1);
}

console.log('Frontend entry renders the tested application shell.');
