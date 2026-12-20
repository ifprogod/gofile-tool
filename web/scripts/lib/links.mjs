// Link rewriting for synced docs: index the docs/ tree, resolve relative
// targets to canonical site routes, and rewrite markdown/HTML links per
// locale (code fences are left untouched).
import { promises as fs, existsSync } from 'node:fs';
import path from 'node:path';

import { BASE, DOCS, ROOT } from './paths.mjs';

/** Every docs/*.md source, as posix paths relative to docs/. */
export const docsIndex = new Set();

export async function buildDocsIndex() {
  async function walk(dir) {
    for (const e of await fs.readdir(dir, { withFileTypes: true })) {
      const p = path.join(dir, e.name);
      if (e.isDirectory()) {
        // Repo-only drafts (docs/blog, docs/tutorials): committed to the
        // project docs but never published to the site.
        if (e.name === 'blog' || e.name === 'tutorials') continue;
        await walk(p);
      } else if (e.name.endsWith('.md')) {
        docsIndex.add(path.relative(DOCS, p).split(path.sep).join('/'));
      }
    }
  }
  await walk(DOCS);
}

/** Canonical docs route for a link from `fromRel`, or null when it leaves docs/. */
function resolveDocsTarget(fromRel, target) {
  const fromDir = path.posix.dirname(fromRel);
  const clean = target.split('#')[0].split('?')[0];
  if (!clean) return null;
  const resolved = path.posix.normalize(path.posix.join(fromDir, clean));
  const candidates = [];
  if (resolved.endsWith('.md')) {
    const stem = resolved.slice(0, -3);
    candidates.push(resolved, `${stem}.en.md`, `${stem}.vi.md`);
  } else {
    candidates.push(`${resolved}.md`, `${resolved}.en.md`, `${resolved}.vi.md`, resolved);
  }
  for (const c of candidates) {
    if (docsIndex.has(c)) {
      // Canonical route: strip the language suffix.
      let route = c;
      route = route.replace(/\.en\.md$/, '.md').replace(/\.vi\.md$/, '.md');
      if (route.endsWith('/index.md')) route = route.slice(0, -'index.md'.length);
      else if (route.endsWith('.md')) route = route.slice(0, -3);
      return { route, repoPath: c };
    }
  }
  return null;
}

/**
 * Rewrite every local link in `body` for `locale` ('root' | 'vi'): docs links
 * become /gofile-tool routes (with the /vi prefix for the VI tree), docs
 * images become public assets, repo files become GitHub blob URLs. External
 * links, anchors and fenced code stay verbatim.
 */
export function rewriteLinks(body, fromRel, locale) {
  const prefix = locale === 'vi' ? '/vi' : '';
  const lines = body.split('\n');
  let fence = null;
  const outLines = lines.map((line) => {
    const fenceMatch = line.match(/^(\s*)(`{3,}|~{3,})/);
    if (fenceMatch) {
      if (!fence) fence = fenceMatch[2];
      else if (fenceMatch[2][0] === fence[0] && fenceMatch[2].length >= fence.length) fence = null;
      return line;
    }
    if (fence) return line;
    return rewriteLine(line);
  });
  return outLines.join('\n');

  function rewriteLine(line) {
    let out = line.replace(/\]\(([^)\s]+)(\s+"[^"]*")?\)/g, (m, target, title = '') =>
      `](${replaceTarget(target)}${title})`,
    );
    out = out.replace(/\b(href|src)="([^"]+)"/g, (m, attr, target) =>
      `${attr}="${replaceTarget(target)}"`,
    );
    return out;
  }

  function replaceTarget(target) {
    if (/^(https?:|mailto:|data:|\/\/)/.test(target)) return target;
    if (target.startsWith('#')) return target;
    const [pathPart, ...fragParts] = target.split('#');
    const frag = fragParts.length ? '#' + fragParts.join('#') : '';
    if (!pathPart) return target;
    if (pathPart.startsWith('/')) {
      // Site-absolute: make sure it carries the GitHub Pages base.
      return pathPart.startsWith(BASE + '/') || pathPart === BASE + '/'
        ? target
        : BASE + pathPart + frag;
    }
    const hit = resolveDocsTarget(fromRel, pathPart);
    if (hit) {
      const routeFull = hit.route.toLowerCase();
      const route = routeFull === '' ? '' : routeFull + '/';
      return `${BASE}${prefix}/${route}${frag}`;
    }
    const abs = path.posix.normalize(path.posix.join(path.posix.dirname(fromRel), pathPart));
    const absLower = abs.toLowerCase();
    if (/\.(svg|png|gif|jpe?g|webp|ico)$/.test(absLower)) {
      // Images under docs/ are copied to public/ — link them on the site.
      if (!abs.startsWith('..')) return `${BASE}/${abs}${frag}`;
      return target;
    }
    // Outside docs/: point at the repository file on GitHub when it exists.
    const repoRel = path.posix.join('docs', abs);
    if (existsSync(path.join(ROOT, repoRel))) {
      return `https://github.com/ifprogod/gofile-tool/blob/main/${repoRel}${frag}`;
    }
    return target; // leave as-is; the crawl gate will flag it
  }
}
