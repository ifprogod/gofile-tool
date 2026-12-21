import type { APIRoute } from 'astro';
import { getCollection } from 'astro:content';

const SITE = 'https://ifprogod.github.io/gofile-tool/';

export const GET: APIRoute = async () => {
  const entries = await getCollection('docs');
  const urls = entries
    .map((e) => {
      // `index` and `vi/index` are directory roots: `.../vi/index/` 404s while
      // Starlight serves the Vietnamese landing at `.../vi/`.
      const id = e.id === 'index' ? '' : e.id.replace(/\/index$/, '');
      return id === '' ? SITE : SITE + id.replace(/\/?$/, '/') + '';
    })
    .sort();
  const xml =
    '<?xml version="1.0" encoding="UTF-8"?>\n' +
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
    urls.map((u) => `  <url><loc>${u}</loc></url>`).join('\n') +
    '\n</urlset>\n';
  return new Response(xml, { headers: { 'Content-Type': 'application/xml; charset=utf-8' } });
};
