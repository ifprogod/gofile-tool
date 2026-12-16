import type { APIRoute } from 'astro';
import { getCollection } from 'astro:content';
import dates from '../dates.json' with { type: 'json' };

const SITE = 'https://ifprogod.github.io/gofile-tool/';

function esc(s: string): string {
  return s
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

export const GET: APIRoute = async () => {
  const entries = await getCollection('docs');
  const items = entries
    .map((e) => {
      const id = e.id === 'index' ? '' : e.id;
      const url = SITE + (id ? id.replace(/\/?$/, '/') : '');
      const date = (dates as Record<string, string>)[id];
      return { id, url, date, title: e.data.title, desc: e.data.description ?? '' };
    })
    .filter((i) => i.date)
    .sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));

  const now = new Date().toUTCString();
  const xml =
    '<?xml version="1.0" encoding="UTF-8"?>\n' +
    '<rss version="2.0">\n' +
    '  <channel>\n' +
    '    <title>gofile-tool</title>\n' +
    `    <link>${SITE}</link>\n` +
    '    <description>Verified file-transfer CLI, Python SDK and MCP server for Gofile.io — documentation updates.</description>\n' +
    '    <language>en</language>\n' +
    `    <lastBuildDate>${now}</lastBuildDate>\n` +
    items
      .map(
        (i) =>
          '  <item>\n' +
          `    <title>${esc(i.title)}</title>\n` +
          `    <link>${i.url}</link>\n` +
          `    <guid isPermaLink="true">${i.url}</guid>\n` +
          `    <pubDate>${new Date(i.date).toUTCString()}</pubDate>\n` +
          `    <description>${esc(i.desc)}</description>\n` +
          '  </item>',
      )
      .join('\n') +
    '\n  </channel>\n</rss>\n';

  return new Response(xml, {
    headers: { 'Content-Type': 'application/rss+xml; charset=utf-8' },
  });
};
