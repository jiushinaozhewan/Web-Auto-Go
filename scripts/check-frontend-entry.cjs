const fs = require('node:fs');
const path = require('node:path');

const indexPath = path.resolve(__dirname, '..', 'frontend', 'index.html');
const indexHtml = fs.readFileSync(indexPath, 'utf8');
const entryMatch = indexHtml.match(/<script\s+type=["']module["']\s+src=["']\/src\/([^"']+)["']/i);

if (!entryMatch) {
  console.error('frontend/index.html should declare a module script under /src/.');
  process.exit(1);
}

const entryPath = path.resolve(__dirname, '..', 'frontend', 'src', entryMatch[1]);
const entry = fs.readFileSync(entryPath, 'utf8');

const checks = [
  {
    passed: /from ['"]\.\/AppNew['"]/.test(entry),
    message: `${path.relative(process.cwd(), entryPath)} should render the tested AppNew shell.`,
  },
  {
    passed: /import ['"]\.\/index\.css['"]/.test(entry),
    message: `${path.relative(process.cwd(), entryPath)} should load the Tailwind/shadcn stylesheet.`,
  },
  {
    passed: !/from ['"]antd['"]/.test(entry),
    message: `${path.relative(process.cwd(), entryPath)} should not wrap the legacy Ant Design shell.`,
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
