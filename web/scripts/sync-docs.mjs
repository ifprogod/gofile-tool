// Sync the repository's docs/ tree (single source of truth, MkDocs-era suffix
// structure) into Starlight's locale folders:
//   docs/X.md  -> src/content/docs/X.md        (root locale = English, no prefix)
//   docs/X.vi.md  -> src/content/docs/vi/X.md
//   docs/X.md     -> classified by twin: a .vi twin means the neutral file is
//                    the EN copy (-> root/), an .en twin means it is the VI copy
//                    (-> vi/), no twin means bilingual-neutral (-> both,
//                    contract-pinned PYPI docs)
// Also: rewrites .md links to locale routes under /gofile-tool, converts
// Material emoji shortcodes, injects titles + git dates, copies assets.
// Repo-only content (docs/blog/, docs/tutorials/) is excluded upstream in
// scripts/lib/links.mjs and never reaches this loop.
// Split: paths/emoji/frontmatter/link rewriting live under scripts/lib/.
import { promises as fs } from 'node:fs';
import path from 'node:path';

import { DOCS, OUT, PUBLIC, ROOT, WEB, copyDir, gitDate } from './lib/paths.mjs';
import { applyEmoji } from './lib/emoji.mjs';
import { extractTitle, splitFrontmatter, yamlQuote } from './lib/frontmatter.mjs';
import { buildDocsIndex, docsIndex, rewriteLinks } from './lib/links.mjs';

/** Files the landing page replaces with hand-written Starlight MDX. */
const LANDING = new Set(['index.md', 'index.vi.md']);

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

  // Fresh output trees. Starlight always loads an optional i18n collection;
  // this project uses built-in locale strings only, so create the empty base
  // directory during sync rather than emitting a missing-directory warning.
  await fs.rm(OUT, { recursive: true, force: true });
  await fs.mkdir(path.join(OUT, 'vi'), { recursive: true });
  const i18nOutput = path.join(WEB, 'src', 'content', 'i18n');
  await fs.rm(i18nOutput, { recursive: true, force: true });
  await copyDir(path.join(WEB, 'src', 'i18n'), i18nOutput);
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
    // The landing replaces only index.md / index.vi.md; docs/README.md is the
    // documentation hub ("start by need") — the English hub ships as /readme/
    // and the Vietnamese twin (README.vi.md) ships as /vi/readme/.
    if (LANDING.has(base)) continue;
    const raw = await fs.readFile(path.join(DOCS, rel), 'utf8');
    const { fm, body } = splitFrontmatter(raw);

    let locale; // 'root' | 'vi'
    let outRel;
    if (base.endsWith('.md')) {
      locale = 'root';
      outRel = rel.slice(0, -'.md'.length) + '.md';
    } else if (base.endsWith('.vi.md')) {
      locale = 'vi';
      outRel = rel.slice(0, -'.vi.md'.length) + '.md';
    } else {
      // Neutral file: classify by twin — .vi twin => this neutral file is the
      // EN copy (root/), .en twin => it is the VI copy (vi/), no twin =>
      // bilingual-neutral content shared by both trees (PYPI contract docs).
      const hasVi = docsIndex.has(rel.replace(/\.md$/, '.vi.md'));
      const hasEn = docsIndex.has(rel.replace(/\.md$/, '.md'));
      const targets = hasVi && !hasEn ? ['root'] : hasEn && !hasVi ? ['vi'] : ['root', 'vi'];
      for (const loc of targets) {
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
