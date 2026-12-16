// @ts-check
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import mdx from '@astrojs/mdx';

// Analytics / Search Console — injected only when the matching repository
// Actions variable is set at build time (mirrors the old MkDocs hooks).
const head = [];
const gtag = (process.env.GTAG_ID || '').trim();
if (gtag) {
  head.push(
    {
      tag: 'script',
      attrs: { async: '', src: `https://www.googletagmanager.com/gtag/js?id=${gtag}` },
    },
    {
      tag: 'script',
      html: `window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag("js",new Date());gtag("config","${gtag}");`,
    },
  );
}
const plausible = (process.env.PLAUSIBLE_DOMAIN || '').trim();
if (plausible) {
  const host = (process.env.PLAUSIBLE_HOST || '').trim() || 'https://plausible.io';
  head.push({
    tag: 'script',
    attrs: { defer: '', 'data-domain': plausible, src: `${host.replace(/\/$/, '')}/js/script.js` },
  });
}
const gsc = (process.env.GSC_TOKEN || '').trim();
if (gsc) {
  head.push({ tag: 'meta', attrs: { name: 'google-site-verification', content: gsc } });
}
// First-visit default = dark (Linear/Vercel style); an explicit user choice
// stored in localStorage keeps winning.
head.push({
  tag: 'script',
  html: `try{if(localStorage.getItem('starlight-theme')===null){document.documentElement.dataset.theme='dark';}}catch(e){document.documentElement.dataset.theme='dark';}`,
});

export default defineConfig({
  // MkDocs preserved the uppercase file names in URLs; content-collection ids
  // are lowercased — redirect the old URLs.
  redirects: {
    '/ROADMAP': '/gofile-tool/roadmap/',
    '/ROADMAP/': '/gofile-tool/roadmap/',
    '/PYPI_DESCRIPTION': '/gofile-tool/pypi_description/',
    '/PYPI_DESCRIPTION/': '/gofile-tool/pypi_description/',
    '/PYPI_OVERVIEW': '/gofile-tool/pypi_overview/',
    '/PYPI_OVERVIEW/': '/gofile-tool/pypi_overview/',
    // Vietnamese-only audit pages: English URLs jump to the VI versions.
    '/reference/gofile_api_audit': '/gofile-tool/vi/reference/gofile_api_audit/',
    '/reference/gofile_api_audit/': '/gofile-tool/vi/reference/gofile_api_audit/',
    '/reference/gofile_api_inventory': '/gofile-tool/vi/reference/gofile_api_inventory/',
    '/reference/gofile_api_inventory/': '/gofile-tool/vi/reference/gofile_api_inventory/',
  },
  site: 'https://ifprogod.github.io',
  base: '/gofile-tool',
  integrations: [
    starlight({
      title: 'gofile-tool',
      description:
        'Verified file-transfer CLI, Python SDK and MCP server for Gofile.io — built for AI agents first, operators second.',
      defaultLocale: 'root',
      locales: {
        root: { label: 'English', lang: 'en' },
        vi: { label: 'Tiếng Việt', lang: 'vi' },
      },
      logo: { src: './src/assets/logo.svg', alt: 'gofile-tool' },
      favicon: '/favicon.svg',
      head,
      customCss: ['./src/styles/custom.css'],
      components: {
        Head: './src/overrides/Head.astro',
      },
      sidebar: [
        { label: 'Home', link: '/', translations: { vi: 'Trang chủ' } },
        {
          label: 'Guides',
          translations: { vi: 'Hướng dẫn' },
          items: [
            { slug: 'guides/installation', translations: { vi: 'Cài đặt' } },
            { slug: 'guides/cli-upload', translations: { vi: 'Tải lên từ dòng lệnh' } },
            { slug: 'guides/cli-workflows', translations: { vi: 'Quy trình CLI' } },
            { slug: 'guides/faq', translations: { vi: 'Câu hỏi thường gặp' } },
            { slug: 'guides/mcp', translations: { vi: 'Máy chủ MCP' } },
            { slug: 'guides/python-sdk', translations: { vi: 'SDK Python' } },
            { slug: 'guides/gofile-token-rotation', translations: { vi: 'Xoay token website' } },
            { slug: 'guides/troubleshooting', translations: { vi: 'Xử lý sự cố' } },
            { slug: 'guides/operations-and-queue', translations: { vi: 'Vận hành & hàng đợi' } },
            {
              slug: 'guides/gofile-api-compatibility',
              translations: { vi: 'Tương thích API Gofile' },
            },
            { slug: 'guides/migration', translations: { vi: 'Di chuyển & tương thích' } },
          ],
        },
        {
          label: 'Reference',
          translations: { vi: 'Tham khảo' },
          items: [
            { slug: 'reference/cli', translations: { vi: 'Tham khảo CLI' } },
            { slug: 'reference/cli-options', translations: { vi: 'Danh mục tùy chọn CLI' } },
            { slug: 'reference/automation_contract', translations: { vi: 'Hợp đồng tự động hóa' } },
            { slug: 'reference/limits', translations: { vi: 'Giới hạn runtime' } },
            // Vietnamese-only audit pages: plain links (they do not exist in
            // the English tree, so a `slug` entry would fail the build).
            {
              label: 'Gofile API audit',
              link: '/reference/gofile_api_audit/',
              translations: { vi: 'Kiểm toán API Gofile' },
            },
            {
              label: 'Gofile API inventory',
              link: '/reference/gofile_api_inventory/',
              translations: { vi: 'Danh mục API Gofile' },
            },
          ],
        },
        {
          label: 'Development',
          translations: { vi: 'Phát triển' },
          items: [
            { slug: 'development/architecture', translations: { vi: 'Kiến trúc' } },
            { slug: 'development/workflow', translations: { vi: 'Quy trình phát triển' } },
            { slug: 'development/testing', translations: { vi: 'Chiến lược kiểm thử' } },
            { slug: 'development/workspace', translations: { vi: 'Bố cục workspace' } },
            { slug: 'development/layout-map', translations: { vi: 'Sơ đồ bố cục' } },
            { slug: 'development/releasing', translations: { vi: 'Phát hành' } },
            { slug: 'development/verification', translations: { vi: 'Phạm vi xác minh' } },
          ],
        },
        {
          label: 'Project',
          translations: { vi: 'Dự án' },
          items: [
            { slug: 'roadmap', translations: { vi: 'Lộ trình' } },
            {
              slug: 'ecosystem/gofile-projects',
              translations: { vi: 'Hệ sinh thái công cụ Gofile' },
            },
            { slug: 'pypi_overview', translations: { vi: 'Mô tả PyPI (nguồn)' } },
            { slug: 'pypi_description', translations: { vi: 'Mô tả PyPI (biên dịch)' } },
          ],
        },
      ],
    }),
    mdx(),
  ],
});
