// @ts-check
import { fileURLToPath } from 'node:url';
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
      // Starlight's head schema exposes `content` for inner HTML; an `html`
      // key is stripped by zod and the script would silently never run.
      content: `window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}gtag("js",new Date());gtag("config","${gtag}");`,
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
  content: `try{if(localStorage.getItem('starlight-theme')===null){document.documentElement.dataset.theme='dark';}}catch(e){document.documentElement.dataset.theme='dark';}`,
});

export default defineConfig({
  // `~/…` resolves to src/ so landing MDX imports survive the sync step that
  // copies src/landing/index.*.mdx into src/content/docs/{,vi/}index.mdx.
  vite: {
    resolve: {
      alias: { '~': fileURLToPath(new URL('./src', import.meta.url)) },
    },
  },
  // Preserve legacy URLs. With trailingSlash='always', one slash-terminated
  // redirect key handles both URL forms without duplicate Astro routes.
  // English is the root locale: old /en/... URLs redirect to the root, the
  // Vietnamese tree lives at /vi/..., and the uppercase MkDocs-era names
  // redirect to their lowercase equivalents.
  redirects: {
    '/ROADMAP/': '/gofile-tool/roadmap/',
    '/PYPI_DESCRIPTION/': '/gofile-tool/pypi_description/',
    '/PYPI_OVERVIEW/': '/gofile-tool/pypi_overview/',
    // Old Vietnamese-tree URLs for the uppercase MkDocs pages -> /vi/ tree.
    '/vi/ROADMAP/': '/gofile-tool/vi/roadmap/',
    '/vi/PYPI_DESCRIPTION/': '/gofile-tool/vi/pypi_description/',
    '/vi/PYPI_OVERVIEW/': '/gofile-tool/vi/pypi_overview/',
    // Old English URLs from the previous /en/ prefix layout -> root.
    '/en/': '/gofile-tool/',
    '/en/readme/': '/gofile-tool/readme/',
    '/en/roadmap/': '/gofile-tool/roadmap/',
    '/en/pypi_description/': '/gofile-tool/pypi_description/',
    '/en/pypi_overview/': '/gofile-tool/pypi_overview/',
    '/en/development/architecture/': '/gofile-tool/development/architecture/',
    '/en/development/layout-map/': '/gofile-tool/development/layout-map/',
    '/en/development/releasing/': '/gofile-tool/development/releasing/',
    '/en/development/testing/': '/gofile-tool/development/testing/',
    '/en/development/verification/': '/gofile-tool/development/verification/',
    '/en/development/workflow/': '/gofile-tool/development/workflow/',
    '/en/development/workspace/': '/gofile-tool/development/workspace/',
    '/en/ecosystem/gofile-projects/': '/gofile-tool/ecosystem/gofile-projects/',
    '/en/guides/cli-upload/': '/gofile-tool/guides/cli-upload/',
    '/en/guides/cli-workflows/': '/gofile-tool/guides/cli-workflows/',
    '/en/guides/downloads/': '/gofile-tool/guides/downloads/',
    '/en/guides/faq/': '/gofile-tool/guides/faq/',
    '/en/guides/gofile-api-compatibility/': '/gofile-tool/guides/gofile-api-compatibility/',
    '/en/guides/gofile-token-rotation/': '/gofile-tool/guides/gofile-token-rotation/',
    '/en/guides/installation/': '/gofile-tool/guides/installation/',
    '/en/guides/mcp/': '/gofile-tool/guides/mcp/',
    '/en/guides/migration/': '/gofile-tool/guides/migration/',
    '/en/guides/operations-and-queue/': '/gofile-tool/guides/operations-and-queue/',
    '/en/guides/policy-and-guardrails/': '/gofile-tool/guides/policy-and-guardrails/',
    '/en/guides/python-sdk/': '/gofile-tool/guides/python-sdk/',
    '/en/guides/troubleshooting/': '/gofile-tool/guides/troubleshooting/',
    '/en/reference/automation-contract/': '/gofile-tool/reference/automation-contract/',
    '/en/reference/cli/': '/gofile-tool/reference/cli/',
    '/en/reference/cli-options/': '/gofile-tool/reference/cli-options/',
    '/en/reference/gofile-api-audit/': '/gofile-tool/reference/gofile-api-audit/',
    '/en/reference/gofile-api-inventory/': '/gofile-tool/reference/gofile-api-inventory/',
    '/en/reference/limits/': '/gofile-tool/reference/limits/',
    // Retired snake_case reference URLs (renamed to kebab-case on 2026-12-20).
    '/reference/automation_contract/': '/gofile-tool/reference/automation-contract/',
    '/reference/gofile_api_audit/': '/gofile-tool/reference/gofile-api-audit/',
    '/reference/gofile_api_inventory/': '/gofile-tool/reference/gofile-api-inventory/',
    '/vi/reference/automation_contract/': '/gofile-tool/vi/reference/automation-contract/',
    '/vi/reference/gofile_api_audit/': '/gofile-tool/vi/reference/gofile-api-audit/',
    '/vi/reference/gofile_api_inventory/': '/gofile-tool/vi/reference/gofile-api-inventory/',
  },
  site: 'https://ifprogod.github.io',
  base: '/gofile-tool',
  trailingSlash: 'always',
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
        { label: 'Home', slug: 'index', translations: { vi: 'Trang chủ' } },
        {
          label: 'Guides',
          translations: { vi: 'Hướng dẫn' },
          items: [
            { slug: 'guides/quickstart', translations: { vi: 'Bắt đầu 5 phút' } },
            { slug: 'guides/cheatsheet', translations: { vi: 'Thẻ lệnh nhanh' } },
            { slug: 'guides/installation', translations: { vi: 'Cài đặt' } },
            { slug: 'guides/cli-upload', translations: { vi: 'Tải lên từ dòng lệnh' } },
            { slug: 'guides/downloads', translations: { vi: 'Tải xuống từ dòng lệnh' } },
            { slug: 'guides/policy-and-guardrails', translations: { vi: 'Chính sách & hàng rào' } },
            { slug: 'guides/cli-workflows', translations: { vi: 'Quy trình CLI' } },
            { slug: 'guides/cookbook', translations: { vi: 'Sổ công thức' } },
            { slug: 'guides/faq', translations: { vi: 'Câu hỏi thường gặp' } },
            { slug: 'guides/mcp', translations: { vi: 'Máy chủ MCP' } },
            { slug: 'guides/python-sdk', translations: { vi: 'SDK Python' } },
            { slug: 'guides/gofile-token-rotation', translations: { vi: 'Xoay token website' } },
            { slug: 'guides/troubleshooting', translations: { vi: 'Xử lý sự cố' } },
            { slug: 'guides/rclone', translations: { vi: 'Tích hợp rclone' } },
            { slug: 'guides/operations-and-queue', translations: { vi: 'Vận hành & hàng đợi' } },
            {
              slug: 'guides/gofile-api-compatibility',
              translations: { vi: 'Tương thích API Gofile' },
            },
            {
              slug: 'guides/free-vs-premium',
              translations: { vi: 'Miễn phí & Premium' },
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
            { slug: 'reference/automation-contract', translations: { vi: 'Hợp đồng tự động hóa' } },
            { slug: 'reference/limits', translations: { vi: 'Giới hạn runtime' } },
            // Both language trees ship these pages (docs/reference/X.md plus
            // X.vi.md), so a locale-aware `slug` entry works for the root
            // locale and /vi/ alike.
            {
              label: 'Gofile API audit',
              slug: 'reference/gofile-api-audit',
              translations: { vi: 'Kiểm toán API Gofile' },
            },
            {
              label: 'Gofile API inventory',
              slug: 'reference/gofile-api-inventory',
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
            { slug: 'development/free-automation', translations: { vi: 'Tự động hóa miễn phí' } },
          ],
        },
        {
          label: 'Project',
          translations: { vi: 'Dự án' },
          items: [
            { slug: 'readme', translations: { vi: 'Mục lục tài liệu' } },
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
