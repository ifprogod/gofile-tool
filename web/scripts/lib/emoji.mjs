// Material Design emoji shortcodes -> unicode, applied to synced pages and
// page titles (the same table MkDocs Material used).
export const EMOJI = {
  ':material-console:': '💻',
  ':language-python:': '🐍',
  ':material-server:': '🖥️',
  ':material-shield-check:': '🛡️',
  ':material-flash:': '⚡',
  ':material-database:': '🗄️',
  ':material-download:': '⬇️',
  ':material-rocket-launch:': '🚀',
  ':material-frequently-asked-questions:': '❓',
  ':material-robot:': '🤖',
  ':material-cloud-upload:': '☁️',
  ':material-shield-lock:': '🔒',
  ':material-book-open-variant:': '📖',
  ':material-star-four-points:': '✨',
  ':material-server-network:': '🌐',
  ':account:': '👤',
  ':tree:': '🌳',
};

/** Replace every known shortcode in `text`; unknown shortcodes stay verbatim. */
export function applyEmoji(text) {
  let out = text;
  for (const [code, emoji] of Object.entries(EMOJI)) out = out.split(code).join(emoji);
  return out;
}
