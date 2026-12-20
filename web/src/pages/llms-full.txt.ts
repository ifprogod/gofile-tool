import type { APIRoute } from 'astro';
import { promises as fs } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Mirrors the old MkDocs hook: concatenate every source Markdown page into
// one file at the site root so AI agents can fetch all documentation at once.
const DOCS = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../../docs');

async function walk(dir: string): Promise<string[]> {
  const out: string[] = [];
  for (const e of await fs.readdir(dir, { withFileTypes: true })) {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) {
      // Repo-only drafts (docs/blog, docs/tutorials): never published.
      if (e.name === 'blog' || e.name === 'tutorials') continue;
      out.push(...(await walk(p)));
    } else if (e.name.endsWith('.md')) out.push(p);
  }
  return out;
}

export const GET: APIRoute = async () => {
  const files = (await walk(DOCS)).sort();
  const parts: string[] = [];
  for (const f of files) {
    const rel = path.relative(path.resolve(DOCS, '..'), f).split(path.sep).join('/');
    const body = (await fs.readFile(f, 'utf8')).trim();
    parts.push(`\n\n<!-- source: ${rel} -->\n\n${body}\n`);
  }
  const text = '# gofile-tool — full documentation' + parts.join('');
  return new Response(text, { headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
};
