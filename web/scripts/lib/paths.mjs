// Shared filesystem layout for the docs sync: every path the sync touches,
// plus the two filesystem helpers (git dates, recursive copy).
import { promises as fs } from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const WEB = path.resolve(HERE, '..', '..');
export const ROOT = path.resolve(WEB, '..');
export const DOCS = path.join(ROOT, 'docs');
export const OUT = path.join(WEB, 'src', 'content', 'docs');
export const PUBLIC = path.join(WEB, 'public');
export const BASE = '/gofile-tool';

/** Last commit date for a repo-relative path (posix), or null. */
export function gitDate(relPosix) {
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

/** Recursively copy a directory tree. */
export async function copyDir(src, dst) {
  await fs.mkdir(dst, { recursive: true });
  for (const e of await fs.readdir(src, { withFileTypes: true })) {
    const s = path.join(src, e.name);
    const d = path.join(dst, e.name);
    if (e.isDirectory()) await copyDir(s, d);
    else await fs.copyFile(s, d);
  }
}
