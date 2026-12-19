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
  // copies src/landing/index.*.mdx into src/content/docs/{,en/}index.mdx.
  vite: {
    resolve: {
      alias: { '~': fileURLToPath(new URL('./src', import.meta.url)) },
    },
  },
  // MkDocs preserved the uppercase file names in URLs; content-collection ids
  // are lowercased — redirect the old URLs.
  redirects: {
    // MkDocs preserved the uppercase file names in URLs; content-collection ids
    // are lowercased — redirect the old URLs.
    '/ROADMAP': '/gofile-tool/roadmap/',
    '/ROADMAP/': '/gofile-tool/roadmap/',
    '/PYPI_DESCRIPTION': '/gofile-tool/pypi_description/',
    '/PYPI_DESCRIPTION/': '/gofile-tool/pypi_description/',
    '/PYPI_OVERVIEW': '/gofile-tool/pypi_overview/',
    '/PYPI_OVERVIEW/': '/gofile-tool/pypi_overview/',
    // Old Vietnamese-tree URLs for the uppercase MkDocs pages.
    '/vi/ROADMAP': '/gofile-tool/roadmap/',
    '/vi/ROADMAP/': '/gofile-tool/roadmap/',
    '/vi/PYPI_DESCRIPTION': '/gofile-tool/pypi_description/',
    '/vi/PYPI_DESCRIPTION/': '/gofile-tool/pypi_description/',
    '/vi/PYPI_OVERVIEW': '/gofile-tool/pypi_overview/',
    '/vi/PYPI_OVERVIEW/': '/gofile-tool/pypi_overview/',
    // Vietnamese is now the root locale: every old /vi/ URL jumps to the
    // same path at the root (the /vi prefix is gone).
    '/vi/': '/gofile-tool/',
    '/vi/development/architecture': '/gofile-tool/development/architecture/',
    '/vi/development/architecture/': '/gofile-tool/development/architecture/',
    '/vi/development/layout-map': '/gofile-tool/development/layout-map/',
    '/vi/development/layout-map/': '/gofile-tool/development/layout-map/',
    '/vi/development/releasing': '/gofile-tool/development/releasing/',
    '/vi/development/releasing/': '/gofile-tool/development/releasing/',
    '/vi/development/testing': '/gofile-tool/development/testing/',
    '/vi/development/testing/': '/gofile-tool/development/testing/',
    '/vi/development/verification': '/gofile-tool/development/verification/',
    '/vi/development/verification/': '/gofile-tool/development/verification/',
    '/vi/development/workflow': '/gofile-tool/development/workflow/',
    '/vi/development/workflow/': '/gofile-tool/development/workflow/',
    '/vi/development/workspace': '/gofile-tool/development/workspace/',
    '/vi/development/workspace/': '/gofile-tool/development/workspace/',
    '/vi/ecosystem/gofile-projects': '/gofile-tool/ecosystem/gofile-projects/',
    '/vi/ecosystem/gofile-projects/': '/gofile-tool/ecosystem/gofile-projects/',
    '/vi/guides/cli-upload': '/gofile-tool/guides/cli-upload/',
    '/vi/guides/cli-upload/': '/gofile-tool/guides/cli-upload/',
    '/vi/guides/cli-workflows': '/gofile-tool/guides/cli-workflows/',
    '/vi/guides/cli-workflows/': '/gofile-tool/guides/cli-workflows/',
    '/vi/guides/faq': '/gofile-tool/guides/faq/',
    '/vi/guides/faq/': '/gofile-tool/guides/faq/',
    '/vi/guides/gofile-api-compatibility': '/gofile-tool/guides/gofile-api-compatibility/',
    '/vi/guides/gofile-api-compatibility/': '/gofile-tool/guides/gofile-api-compatibility/',
    '/vi/guides/gofile-token-rotation': '/gofile-tool/guides/gofile-token-rotation/',
    '/vi/guides/gofile-token-rotation/': '/gofile-tool/guides/gofile-token-rotation/',
    '/vi/guides/installation': '/gofile-tool/guides/installation/',
    '/vi/guides/installation/': '/gofile-tool/guides/installation/',
    '/vi/guides/mcp': '/gofile-tool/guides/mcp/',
    '/vi/guides/mcp/': '/gofile-tool/guides/mcp/',
    '/vi/guides/migration': '/gofile-tool/guides/migration/',
    '/vi/guides/migration/': '/gofile-tool/guides/migration/',
    '/vi/guides/operations-and-queue': '/gofile-tool/guides/operations-and-queue/',
    '/vi/guides/operations-and-queue/': '/gofile-tool/guides/operations-and-queue/',
    '/vi/guides/python-sdk': '/gofile-tool/guides/python-sdk/',
    '/vi/guides/python-sdk/': '/gofile-tool/guides/python-sdk/',
    '/vi/guides/troubleshooting': '/gofile-tool/guides/troubleshooting/',
    '/vi/guides/troubleshooting/': '/gofile-tool/guides/troubleshooting/',
    '/vi/reference/automation_contract': '/gofile-tool/reference/automation_contract/',
    '/vi/reference/automation_contract/': '/gofile-tool/reference/automation_contract/',
    '/vi/reference/cli': '/gofile-tool/reference/cli/',
    '/vi/reference/cli/': '/gofile-tool/reference/cli/',
    '/vi/reference/cli-options': '/gofile-tool/reference/cli-options/',
    '/vi/reference/cli-options/': '/gofile-tool/reference/cli-options/',
    '/vi/reference/gofile_api_audit': '/gofile-tool/reference/gofile_api_audit/',
    '/vi/reference/gofile_api_audit/': '/gofile-tool/reference/gofile_api_audit/',
    '/vi/reference/gofile_api_inventory': '/gofile-tool/reference/gofile_api_inventory/',
    '/vi/reference/gofile_api_inventory/': '/gofile-tool/reference/gofile_api_inventory/',
    '/vi/reference/limits': '/gofile-tool/reference/limits/',
    '/vi/reference/limits/': '/gofile-tool/reference/limits/',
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
        root: { label: 'Tiếng Việt', lang: 'vi' },
        en: { label: 'English', lang: 'en' },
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
            { slug: 'guides/downloads', translations: { vi: 'Tải xuống từ dòng lệnh' } },
            { slug: 'guides/policy-and-guardrails', translations: { vi: 'Chính sách & hàng rào' } },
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
