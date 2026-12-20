import config from '../astro.config.mjs';

const redirects = config.redirects ?? {};
const normalized = new Map();
const errors = [];

if (config.trailingSlash !== 'always') {
  errors.push('Static directory routes require trailingSlash: always.');
}

for (const [from, to] of Object.entries(redirects)) {
  if (!from.startsWith('/') || (from !== '/' && !from.endsWith('/'))) {
    errors.push(`Redirect source must be an absolute slash-terminated path: ${from}`);
  }
  const canonical = from === '/' ? '/' : from.replace(/\/+$/, '');
  const previous = normalized.get(canonical);
  if (previous) {
    errors.push(`Duplicate redirect route after slash normalization: ${previous} and ${from}`);
  } else {
    normalized.set(canonical, from);
  }
  if (typeof to !== 'string' || !to.startsWith('/gofile-tool/')) {
    errors.push(`Redirect destination must stay under the configured site base: ${from} -> ${to}`);
  }
}

// Legacy anchors: uppercase MkDocs names (root, English default), their
// uppercase Vietnamese-tree twins, and old /en/ prefix URLs (lowercase /vi/
// pages are real pages again and must not be redirect sources).
const requiredLegacyRoutes = [
  '/ROADMAP/',
  '/PYPI_DESCRIPTION/',
  '/PYPI_OVERVIEW/',
  '/vi/ROADMAP/',
  '/vi/PYPI_DESCRIPTION/',
  '/vi/PYPI_OVERVIEW/',
  '/en/',
  '/en/roadmap/',
  '/en/guides/installation/',
  '/en/reference/limits/',
];
for (const route of requiredLegacyRoutes) {
  if (!(route in redirects)) errors.push(`Missing legacy compatibility redirect: ${route}`);
}

if (errors.length) {
  console.error(errors.map((error) => `route-check: ${error}`).join('\n'));
  process.exitCode = 1;
} else {
  console.log(`route-check: ${Object.keys(redirects).length} unique, slash-canonical redirects; legacy URL anchors present`);
}
