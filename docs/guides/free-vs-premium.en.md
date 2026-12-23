# Free vs Premium accounts

Gofile has two free shapes — auto-created **guest** accounts and registered **standard**
accounts — and two paid shapes: a **Premium subscription** and **Premium pay-as-you-go
credit**. This page records what each tier allows, what `gft` does on each tier, and what a
live test session measured, so scripts fail for the right reason and operators pick the
right tier.

**Sources:** the official [FAQ](https://gofile.io/faq), [API reference](https://gofile.io/api)
and [Premium page](https://gofile.io/premium), fetched on 2026-12-23, plus a same-host test
run against a guest account and a pay-as-you-go Premium account on the same day.

## Tier limits at a glance

| | Guest / standard (free) | Premium subscription | Premium pay-as-you-go |
| --- | --- | --- | --- |
| Storage | Ephemeral: kept ~10 days without downloads (each download resets the clock); expired content may move to cold storage | 3 TB permanent | Unlimited, billed at $3 / TB / month |
| Monthly traffic | 100 GB / 30 days, counted **per IP address** | 5 TB | $2 / TB |
| Cost | $0 (ad-supported) | $7.50 / month billed yearly ($9 month-to-month) | $10 / month minimum usage |
| Stored contents | 10,000 cap (`error-limits`, HTTP 403) | Scales with the plan | Scales with the plan |
| Bandwidth | Never throttled (official) | Never throttled, priority servers | Never throttled, priority servers |
| Direct links | Not available | Up to 100 per content: expiry, IP allowlist, domain rules, HTTP basic auth | Same |
| API surface | Upload, create folder, update, delete, account details | Every endpoint | Every endpoint |

Free-tier traffic is counted by IP address: on a shared office or VPN address, other
people's downloads count against your 100 GB. Exceeding the allowance temporarily
restricts some download functionality until usage falls back.

## What `gft` does on each tier

| Command or path | Guest / standard | Premium | Notes |
| --- | --- | --- | --- |
| `upload`, `mkdir`, `rename`, `set`, `delete` | yes | yes | Free endpoints — verified on both tiers |
| `account`, `quota` | yes | yes | `gft account` warns on free tiers since PR #114; `gft quota` prints credit fields on premium |
| `info`, `tree` (default auth mode) | yes | yes | Served through the website-token path, not the Premium-only listing API |
| `info`, `tree --auth-mode api` | no — `ACCESS_DENIED` (`error-notPremium`, HTTP 401) | yes | `GET /contents/{id}` is badged Premium |
| `search` | no — same error | yes | Premium-only endpoint, no website fallback |
| `copy`, `move`, `import` | no — same error | yes | Premium-only endpoints |
| `direct-link`, `update-link`, `delete-link` | no — same error | yes | Direct links are a Premium feature; a guest create returns `401 error-notPremium`, a premium create returns a permanent link |
| Download of your own content | yes | yes | Free tiers download through the website-token flow |
| Multi-segment download (`--segments`) | yes, up to the CDN range limit | yes | See rate limits below |

On a free tier the failure arrives as `ACCESS_DENIED` with
`api_status: error-notPremium`. Since PR #114 the message names the Premium-only
operations (listings, search, copy, move, import, direct links) and points at
`gft account` for the token's tier. Quota overruns (`error-limits`) name the
10,000-content cap and point at `gft quota`.

## Rate limits and what we observed

- Limits are enforced **per endpoint, both per IP address and per account**; exceeding
  them returns HTTP 429 `error-rateLimit`, which `gft` maps to the retryable
  `RATE_LIMIT` code. Repeated abuse can get the originating IP temporarily blocked
  (official).
- In the 2026-12-23 session, single-file downloads at `--segments 32` and
  `--segments 64` hit `429 Download service temporarily unavailable`; `--segments 16`
  was stable. Lower `--segments` when the CDN pushes back — the error suggestion says
  the same.
- Recursive uploads of 200 × 1 MB files peaked at ~23 MB/s aggregate regardless of
  `--upload-workers 64` versus `256` (serial `--upload-workers 1` took 50 s against
  8.5 s), so worker count buys latency, not unlimited throughput.

## Measured performance (same host, 2026-12-23)

| Operation | Guest | Premium |
| --- | --- | --- |
| Upload 100 MB | 37.4 MB/s | 30.6 MB/s |
| Upload 500 MB | 58.7 MB/s | 59.1 MB/s |
| Upload 2 GB | 21.2 MB/s (96 s) | 27.3 MB/s (75 s) |
| Download 500 MB, `--segments 1` | 32.4 MB/s | 36.8 MB/s |
| Download 500 MB, `--segments 16` | passed on retry after one 429 | 25.0 MB/s |
| Recursive upload of 200 × 1 MB | 8.5 s (`--upload-workers 64`) | 8.7 s (`--upload-workers 256`) |
| Anonymous download via direct link | not available on free | 56–71 MB/s |

No file-size ceiling appeared at 2 GB on either tier, and the official documentation
publishes no fixed per-file cap for free uploads. Speeds come from one datacenter host;
residential networks will differ, but both tiers ran in the same range here.

## Pricing recap (2026-12)

- **Free:** $0, ad-supported, ephemeral storage, 100 GB / 30-day traffic counted per IP.
- **Subscription:** $7.50 / month billed yearly (or $9 month-to-month) → 3 TB permanent
  storage, 5 TB monthly traffic, every Premium feature.
- **Pay-as-you-go credit:** $3 / TB / month storage plus $2 / TB traffic, $10 minimum
  monthly usage — the model behind `premiumType: credit` accounts; `gft quota` prints
  the balance and rates.

## See also

- [Troubleshooting](troubleshooting.md) — error-code lookup for `RATE_LIMIT`,
  `ACCESS_DENIED` and friends
- [FAQ](faq.md) — token pooling and premium quota questions
- [CLI workflows](cli-workflows.md) — schedules and the config-driven daemon
- [Gofile API compatibility](gofile-api-compatibility.md) — how the tool maps upstream
  responses
