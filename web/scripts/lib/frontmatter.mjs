// Frontmatter handling for synced docs: split an existing YAML block, derive
// a page title from the first H1 when there is none, and quote YAML scalars.
import { EMOJI } from './emoji.mjs';

export function splitFrontmatter(text) {
  if (!text.startsWith('---\n')) return { fm: null, body: text };
  const end = text.indexOf('\n---', 4);
  if (end === -1) return { fm: null, body: text };
  return { fm: text.slice(4, end + 1), body: text.slice(end + 4).replace(/^\n/, '') };
}

export function extractTitle(body) {
  const m = body.match(/^#\s+(.+)$/m);
  if (!m) return null;
  let t = m[1];
  t = t.replace(/\{[^}]*\}\s*$/, ''); // trailing attr_list { .hero-title }
  t = t.replace(/:[a-z0-9-]+:/g, (s) => EMOJI[s] ?? '');
  t = t.replace(/[`*_]/g, '');
  return t.trim() || null;
}

export function yamlQuote(s) {
  return JSON.stringify(s); // double-quoted YAML string, escapes safely
}
