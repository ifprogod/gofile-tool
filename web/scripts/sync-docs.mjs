// Sync the repository's docs/ tree (single source of truth, MkDocs-era suffix
// structure) into Starlight's locale folders:
//   docs/X.en.md  -> src/content/docs/X.md        (root locale = English, no /en prefix)
//   docs/X.vi.md  -> src/content/docs/vi/X.md
//   docs/X.md     -> both trees (shared English content, mirrors the old
//                    mkdocs-static-i18n fallback behaviour)
// Also: rewrites .md links to locale routes under /gofile-tool, converts
// Material emoji shortcodes, injects titles + git dates, copies assets.
// Split: paths/emoji/frontmatter/link rewriting live under scripts/lib/.
import { promises as fs } from 'node:fs';
import path from 'node:path';

import { DOCS, OUT, PUBLIC, ROOT, WEB, copyDir, gitDate } from './lib/paths.mjs';
import { applyEmoji } from './lib/emoji.mjs';
import { extractTitle, splitFrontmatter, yamlQuote } from './lib/frontmatter.mjs';
import { buildDocsIndex, docsIndex, rewriteLinks } from './lib/links.mjs';

/** Files the landing page replaces with hand-written Starlight MDX. */
const LANDING = new Set(['index.en.md', 'index.vi.md']);

async function writePage({ locale, srcRel, outRel, frontmatter, content, dates }) {
  const body = applyEmoji(rewriteLinks(content, srcRel, locale));
  const title = frontmatter ? null : extractTitle(content);
  const date = gitDate(path.posix.join('docs', srcRel));
  const id = (locale === 'vi' ? 'vi/' : '') + outRel.replace(/\.md$/, '').replace(/\/index$/, '');
  if (date) dates[id === '' ? 'index' : id] = date;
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
  const target = path.join(OUT, locale === 'vi' ? 'vi' : '', outRel);
  await fs.mkdir(path.dirname(target), { recursive: true });
  await fs.writeFile(target, lines.join('\n') + '\n' + body, 'utf8');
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
      for (const loc of ['root', 'vi']) {
        await writePage({ locale: loc, srcRel: rel, outRel: rel, frontmatter: fm, content: body, dates });
        count++;
      }
      continue;
    }
    await writePage({ locale, srcRel: rel, outRel, frontmatter: fm, content: body, dates });
    count++;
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
