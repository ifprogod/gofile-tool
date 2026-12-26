// Launch-channel tracking links → redirect to the GitHub repo.
//
// Every shared URL is this site (ifprogod.github.io/gofile-tool/go/<channel>/), so the docs
// site's analytics (Google tag when GTAG_ID is set, Plausible when PLAUSIBLE_DOMAIN is set —
// both injected for all Starlight pages via astro.config.mjs) records the visit, then the
// browser is sent to the repo. That gives per-channel click counts: GA4 → Engagement → Pages
// (filter "/go/"), Plausible → Behavior → Pages. Channels are whitelisted here (no free-form
// paths). Fallback when no analytics env is set: watch for traffic/stars/clone spikes in the
// 48h window after each post. Add a channel by adding a key below.
//
// Both locale routes read this table: `/go/<channel>/` and `/vi/go/<channel>/`. Starlight
// emits an `hreflang="vi"` alternate and a language switcher entry for pages outside the docs
// collection, so the Vietnamese URL has to exist or the site advertises a 404.
export const CHANNELS = {
  showhn: 'Show HN',
  'reddit-python': 'Reddit · r/Python',
  'reddit-commandline': 'Reddit · r/commandline',
  'reddit-datahoarder': 'Reddit · r/DataHoarder',
  mcp: 'MCP communities',
  vn: 'Vietnamese communities',
  awesome: 'awesome lists',
  newsletter: 'Newsletters',
  linkedin: 'LinkedIn',
  x: 'X / Twitter',
  discord: 'Discord',
} as const;

/** Static paths for one channel route; shared by the English and Vietnamese pages. */
export async function channelPaths() {
  return Object.entries(CHANNELS).map(([channel, label]) => ({
    params: { channel },
    props: { label },
  }));
}
