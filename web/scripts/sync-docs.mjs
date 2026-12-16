// Sync the repository's docs/ tree (single source of truth, MkDocs-era suffix
// structure) into Starlight's locale folders:
//   docs/X.en.md  -> src/content/docs/X.md        (root locale = English, no /en prefix)
//   docs/X.vi.md  -> src/content/docs/vi/X.md
//   docs/X.md     -> both trees (shared English content, mirrors the old
//                    mkdocs-static-i18n fallback behaviour)
// Also: rewrites .md links to locale routes under /gofile-tool, converts
// Material emoji shortcodes, injects titles + git dates, copies assets.
import { promises as fs, existsSync } from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB = path.resolve(HERE, '..');
const ROOT = path.resolve(WEB, '..');
const DOCS = path.join(ROOT, 'docs');
const OUT = path.join(WEB, 'src', 'content', 'docs');
const PUBLIC = path.join(WEB, 'public');
const BASE = '/gofile-tool';

const EMOJI = {
  ':material-console:': '💻',
  ':language-python:': '🐍',
  ':material-server:': '🖥️',
  ':material-shield-check:': '🛡️',
  ':material-flash:': '⚡',
  ':material-database:': '🗄️',
  ':material-download:': '⬇️',
  ':material-rocket-launch:': '🚀',
  ':material-frequently-asked-questions:': '❓',
  ':material-robot:': '🤖',
  ':material-cloud-upload:': '☁️',
  ':material-shield-lock:': '🔒',
  ':material-book-open-variant:': '📖',
  ':material-star-four-points:': '✨',
  ':material-server-network:': '🌐',
  ':account:': '👤',
  ':tree:': '🌳',
};

/** Files the landing page replaces with hand-written Starlight MDX. */
const LANDING = new Set(['index.en.md', 'index.vi.md']);

function gitDate(relPosix) {
  try {
    const out = execFileSync('git', ['log', '-1', '--format=%cI', '--', relPosix], {
      cwd: ROOT,
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
    return out || null;
  } catch {
    return null;
  }
}

function splitFrontmatter(text) {
  if (!text.startsWith('---\n')) return { fm: null, body: text };
  const end = text.indexOf('\n---', 4);
  if (end === -1) return { fm: null, body: text };
  return { fm: text.slice(4, end + 1), body: text.slice(end + 4).replace(/^\n/, '') };
}

function extractTitle(body) {
  const m = body.match(/^#\s+(.+)$/m);
  if (!m) return null;
  let t = m[1];
  t = t.replace(/\{[^}]*\}\s*$/, ''); // trailing attr_list { .hero-title }
  t = t.replace(/:[a-z0-9-]+:/g, (s) => EMOJI[s] ?? '');
  t = t.replace(/[`*_]/g, '');
  return t.trim() || null;
}

function yamlQuote(s) {
  return JSON.stringify(s); // double-quoted YAML string, escapes safely
}

/** True when `rel` (posix, relative to docs/) exists as a page source. */
const docsIndex = new Set();
async function buildDocsIndex() {
  async function walk(dir) {
    for (const e of await fs.readdir(dir, { withFileTypes: true })) {
      const p = path.join(dir, e.name);
      if (e.isDirectory()) await walk(p);
      else if (e.name.endsWith('.md')) {
        docsIndex.add(path.relative(DOCS, p).split(path.sep).join('/'));
      }
    }
  }
  await walk(DOCS);
}

function resolveDocsTarget(fromRel, target) {
  // Returns the canonical docs path (without locale suffix preference) that a
  // link from `fromRel` points at, or null when the link leaves docs/.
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

function rewriteLinks(body, fromRel, locale) {
  const prefix = locale === 'vi' ? '/vi' : '';
  // Only rewrite outside fenced code blocks (link syntax inside examples must
  // stay verbatim).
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

async function copyDir(src, dst) {
  await fs.mkdir(dst, { recursive: true });
  for (const e of await fs.readdir(src, { withFileTypes: true })) {
    const s = path.join(src, e.name);
    const d = path.join(dst, e.name);
    if (e.isDirectory()) await copyDir(s, d);
    else await fs.copyFile(s, d);
  }
}

async function main() {
  await buildDocsIndex();

  // Fresh output trees.
  await fs.rm(OUT, { recursive: true, force: true });
  await fs.mkdir(path.join(OUT, 'vi'), { recursive: true });
  await fs.rm(path.join(PUBLIC, 'assets'), { recursive: true, force: true });
  await fs.mkdir(path.join(PUBLIC, 'assets'), { recursive: true });

  // Static assets: site images + favicon + machine files.
  await copyDir(path.join(DOCS, 'assets'), path.join(PUBLIC, 'assets'));
  await fs.mkdir(path.join(WEB, 'src', 'assets'), { recursive: true });
  await fs.copyFile(path.join(DOCS, 'assets', 'logo.svg'), path.join(WEB, 'src', 'assets', 'logo.svg'));
  await fs.copyFile(path.join(DOCS, 'assets', 'favicon.svg'), path.join(PUBLIC, 'favicon.svg'));
  for (const f of ['llms.txt', 'robots.txt']) {
    try {
      await fs.copyFile(path.join(DOCS, f), path.join(PUBLIC, f));
    } catch {
      /* optional */
    }
  }

  // Hand-written landing pages (Starlight Hero + CardGrid).
  await fs.copyFile(path.join(WEB, 'src', 'landing', 'index.en.mdx'), path.join(OUT, 'index.mdx'));
  await fs.copyFile(path.join(WEB, 'src', 'landing', 'index.vi.mdx'), path.join(OUT, 'vi', 'index.mdx'));

  const dates = {};
  let count = 0;
  for (const rel of [...docsIndex].sort()) {
    const base = path.posix.basename(rel);
    if (base === 'README.md' || LANDING.has(base)) continue;
    const raw = await fs.readFile(path.join(DOCS, rel), 'utf8');
    const { fm, body } = splitFrontmatter(raw);

    let locale; // 'root' | 'vi'
    let outRel;
    if (base.endsWith('.vi.md')) {
      locale = 'vi';
      outRel = rel.slice(0, -'.vi.md'.length) + '.md';
    } else if (base.endsWith('.en.md')) {
      locale = 'root';
      outRel = rel.slice(0, -'.en.md'.length) + '.md';
    } else {
      // Neutral file: write into BOTH trees.
      outRel = rel;
      for (const loc of ['root', 'vi']) {
        await writePage(loc, rel, outRel, fm, body, dates);
        count++;
      }
      continue;
    }
    await writePage(locale, rel, outRel, fm, body, dates);
    count++;

    async function writePage(loc, srcRel, oRel, frontmatter, content, datesRef) {
      let out = rewriteLinks(content, srcRel, loc);
      for (const [code, emoji] of Object.entries(EMOJI)) out = out.split(code).join(emoji);
      const title = frontmatter ? null : extractTitle(content);
      const date = gitDate(path.posix.join('docs', srcRel));
      const id = (loc === 'vi' ? 'vi/' : '') + oRel.replace(/\.md$/, '').replace(/\/index$/, '');
      if (date) datesRef[id === '' ? 'index' : id] = date;
      const lines = [];
      lines.push('---');
      if (frontmatter) {
        // Preserve existing frontmatter, ensure a title exists.
        const fmBody = frontmatter.replace(/^---\n/, '').replace(/\n---$/, '');
        lines.push(fmBody);
        if (!/^\s*title:/m.test(fmBody) && title) lines.push(`title: ${yamlQuote(title)}`);
      } else {
        lines.push(`title: ${yamlQuote(title ?? 'gofile-tool')}`);
      }
      lines.push('---');
      const target = path.join(OUT, loc === 'vi' ? 'vi' : '', oRel);
      await fs.mkdir(path.dirname(target), { recursive: true });
      await fs.writeFile(target, lines.join('\n') + '\n' + out, 'utf8');
    }
  }

  await fs.writeFile(
    path.join(WEB, 'src', 'dates.json'),
    JSON.stringify(dates, null, 2) + '\n',
    'utf8',
  );
  const pyproject = await fs.readFile(path.join(ROOT, 'pyproject.toml'), 'utf8');
  const ver = pyproject.match(/^version\s*=\s*"([^"]+)"/m)?.[1] ?? '0.0.0';
  await fs.writeFile(
    path.join(WEB, 'src', 'version.json'),
    JSON.stringify({ version: ver }) + '\n',
    'utf8',
  );
  console.log(`sync-docs: ${count} pages, ${Object.keys(dates).length} dated, version ${ver}`);
}

await main();
