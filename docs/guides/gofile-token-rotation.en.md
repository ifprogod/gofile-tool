# Gofile website token rotation in 2026 — and why downloaders keep breaking (`0.2.4`)

Several Gofile tools died in 2026 for the same reason: they hardcoded one way of obtaining the `X-Website-Token` header, and the site changed. This page explains what the token is, what actually changed, how to verify your own toolchain against it, and what `gofile-tool` does differently — with numbers measured on `2026-12-16`, not guesses.

- Vietnamese version: [Website token của Gofile đổi khi nào và vì sao tool tải vỡ](gofile-token-rotation.vi.md).
- Related: [Troubleshooting §3 `WEBSITE_TOKEN_UNAVAILABLE`](troubleshooting.vi.md) · [Installation extras](installation.vi.md).

> **Unofficial client.** `gofile-tool` is an independent project, not affiliated with or endorsed by gofile.io. Everything below was measured against the public site script with a dummy token; no account or API call was made.

## 1. What the website token is

Gofile's web app mints an `X-Website-Token` header by **executing part of its own JavaScript** (`wt.obf.js`, "website token") in the browser. Anything that talks to Gofile outside the official apps — scripts, CLIs, downloaders — must reproduce that step or get rejected.

Rejections do not always look like auth errors. The same broken token surfaces as:

| Symptom the service returns | What it really means |
|---|---|
| HTTP `401`/`403` + `error-notPremium` | Classified `ACCESS_DENIED` — the service can answer this for content that does not exist, so it does **not** confirm existence |
| `error-notPremium` without `401`/`403` | `PREMIUM_REQUIRED` — a genuine tier restriction |
| HTTP `401` + `error-token` / `error-wrongToken` | Missing or stale website token |
| Tool hangs then dies with "browser timed out" | The old Chromium-based mint path no longer completes in time |

## 2. What changed (and keeps changing)

- The site script `wt.obf.js` is **obfuscated and re-rolled**; hardcoding extraction logic from an old copy is a time bomb. Measured on `2026-12-16`, the public script was `35,321` bytes.
- The script's expected execution environment tightened over time: sandboxing, fetch timing, and header expectations all shifted. Projects that launched a real browser per request collapsed first — one well-known uploader records **BROKEN since 3/2026** because it relied on the old token path (see the [ecosystem list](../ecosystem/gofile-projects.md)).
- Downstream breakage follows a pattern: token minting fails → the client retries the same failing path → requests hit rate limits or auth walls → users see "Gofile changed again" although the actual fault is a stale minting strategy.

## 3. How `gofile-tool` mints the token (measured)

`gofile-tool` offers three auth modes; the recommended one executes `wt.obf.js` in an **embedded QuickJS sandbox inside the process** — no Chromium, no X11, no network beyond the script fetch:

| Mode | Mechanism | Measured cost (this machine, `2026-12-16`, n=7, dummy token, no API) |
|---|---|---|
| `--auth-mode quickjs` | QuickJS evaluates `wt.obf.js` in-process, `64 MiB` RAM cap | fetch `127.6 ms` median · eval `82.7 ms` median · **total `208.9 ms` median** |
| `--auth-mode browser` | headless Chromium via Playwright | hundreds of ms plus a ~300 MB browser install; times out in restricted containers |
| `--auth-mode api` | skips website tokens entirely | ~0 ms; account/tier permissions still apply |

Those numbers reproduce the project's published claims (~80 ms eval / ~210 ms first call) from the raw public script. Tokens are cached in-process for up to 10 minutes, so a long transfer pays the cost once, not per request. `--auth-mode auto` (the default) prefers QuickJS and falls back to browser.

## 4. Audit your own toolchain in five minutes

```bash
gft doctor --local --json
gft doctor --auth-mode quickjs --json
```

- `doctor --local` is fully offline: it reports which extras (`quickjs`, `playwright`, `cryptography`, `mcp`) are installed and never touches the network or creates accounts.
- `doctor --auth-mode quickjs` exercises the token path that actually matters.
- If a real request then fails with `WEBSITE_TOKEN_UNAVAILABLE` (exit `6`), read [troubleshooting §3](troubleshooting.vi.md): install `[quickjs]`, pass `--auth-mode quickjs`, and drop `--browser-no-sandbox` workarounds.

For other tools you depend on, the equivalent questions are: *do they still execute the current `wt.obf.js`, or a cached copy? Do they launch a browser per request? Was the project updated after 3/2026?* If the answer to the last question is "no", assume it is broken.

## 5. Design rules that survive the next rotation

1. **Never hardcode token extraction.** Fetch and execute the *current* script (QuickJS) or delegate to a maintained browser path.
2. **Treat `error-notPremium` carefully.** Only the variant without `401`/`403` means "tier limit"; with them it is an access error that leaks nothing about content existence.
3. **Fail with an error code, not a stack trace.** `gofile-tool` maps every failure to a stable `error.code` + exit code (`WEBSITE_TOKEN_UNAVAILABLE` → `6`, `AUTH_REQUIRED` → `3`, …) so pipelines can branch on codes, not strings.
4. **Cache the token, but expire it.** Ten minutes matches the site's own tolerance; never persist website tokens to disk by default.
5. **Keep a dry-run path.** `--auth-mode api` plus offline planning (`gft upload --dry-run`) lets CI validate most of a pipeline even when token minting is down.

## 6. Related reading

- [Frequently asked questions](faq.en.md) · [Upload from the command line](cli-upload.en.md)
- [Installation: the `[quickjs]` extra](installation.vi.md) · [Python SDK auth parameters](python-sdk.en.md)
- [Ecosystem of Gofile tools — what still works](../ecosystem/gofile-projects.md)
