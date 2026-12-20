import { readFile } from 'node:fs/promises';
import path from 'node:path';
import config from '../astro.config.mjs';

const out = path.resolve('dist');
const base = config.base.endsWith('/') ? config.base : `${config.base}/`;
const redirects = config.redirects ?? {};
const failures = [];

function indexFile(route) {
  const clean = route.replace(/^\/+|\/+$/g, '');
  return path.join(out, clean, 'index.html');
}

function outputRoute(sitePath) {
  if (!sitePath.startsWith(base)) return null;
  return sitePath.slice(base.length);
}

for (const [from, to] of Object.entries(redirects)) {
  const sourceFile = indexFile(from);
  let html;
  try {
    html = await readFile(sourceFile, 'utf8');
  } catch {
    failures.push(`Missing generated redirect page: ${sourceFile}`);
    continue;
  }
  if (!html.includes(`url=${to}`)) {
    failures.push(`Redirect page has the wrong target: ${from} -> ${to}`);
  }
  const target = outputRoute(to);
  if (target === null) {
    failures.push(`Redirect target is outside the configured site base: ${from} -> ${to}`);
  } else {
    const targetFile = indexFile(`/${target}`);
    try {
      await readFile(targetFile, 'utf8');
    } catch {
      failures.push(`Redirect destination page is missing: ${from} -> ${targetFile}`);
    }
  }
}

if (failures.length) {
  console.error(failures.map((failure) => `built-route-check: ${failure}`).join('\n'));
  process.exitCode = 1;
} else {
  console.log(`built-route-check: ${Object.keys(redirects).length} redirects generated with existing destinations`);
}
