# Gofile API cross-reference and compatibility (`0.2.7`, from the `0.2.4` audit snapshot of 2026-12-04)

Reference: the [official Gofile API documentation](https://gofile.io/api) and the code in `src/gofile_tool/`. The changes under audit shipped in `0.2.5`; the audit itself is based on source `0.2.4`.

> **Timing & evidence caveat:** `gofile.io/api` returns content describing email registration, `deleteAfterExpiry`, `maxdepth` and delete responses, but the web-search index shows a page age of `2026-12-14`, after the audit date `2026-12-04`. That snapshot cannot be treated as evidence that the API had the same semantics on the audit date. No live or authenticated calls were made in that audit pass. The repo records a Live E2E run on `2026-12-02`, but that run was not repeated and its original logs/artifacts were not inspected.
>
> **Documentation refresh (`2026-12-19`):** this page was reviewed for date and scope clarity only. No live API or authenticated call was made; the `2026-12-04` audit cutoff is retained, and current upstream behavior remains unverified here.

Endpoint inventory and the CLI/SDK/MCP/web matrix: [gofile-api-inventory (Vietnamese)](https://ifprogod.github.io/gofile-tool/reference/gofile-api-inventory/) · [audit report (Vietnamese)](https://ifprogod.github.io/gofile-tool/reference/gofile-api-audit/) separates findings and evidence classes. Verification status: [verification.md](../development/verification.md).

## 1. Gofile API cross-reference vs `gofile-tool 0.2.4` behavior

| Area | Gofile.io service behavior & implementation in `gofile-tool 0.2.4` |
|---|---|
| **Bearer token & token pool** | The Bearer token represents account authority and is sent in the `Authorization` header. `TokenPool` (`--token-pool FILE`, up to `10,000` tokens / `1 MiB`, file `0600`) rotates to a backup token on HTTP `429` and aggregates statistics via `gft quota --token-pool`. |
| **Website token (`X-Website-Token`)** | The Gofile website computes `X-Website-Token` with the script `https://gofile.io/js/wt.obf.js`. `QuickJSTokenProvider` (`--auth-mode quickjs` / `auto`) fetches that script (no redirects, `8 MiB` cap, with `User-Agent` and `Accept-Language`) and executes it in an embedded QuickJS sandbox: `64 MiB` RAM, `0.5–5 s` time limit, no OS/filesystem/network bindings. `BrowserTokenProvider` (Playwright Chromium) runs the same script on an `about:blank` page; `--auth-mode api` skips it entirely. |
| **Upload & upload regions** | `POST https://upload.gofile.io/uploadfile` or the regional cluster `upload-{eu-par,na-phx,na-nyc,ap-tyo,ap-syd,ap-sgp,ap-hkg,sa-sao}.gofile.io`. `1 MiB` streamed read buffer, reused TCP/TLS connections (`HTTPAdapter(64, 1024)`), `--upload-region fastest` measures latency in parallel and picks the fastest host, `stream-upload` reads straight from `stdin`. |
| **Metadata reads, pagination & HTTP Range** | The API reference snapshot fetched during the audit lists `page`, `pageSize`, `sortField`, `sortDirection`, `contentFilter`, `maxdepth` (`1..16`) and marks direct API listing as Premium; the snapshot has the date skew warned about at the top of this page. `ContentMixin.info` uses `website=True` with Bearer auth and sends lowercase `maxdepth`; the client defaults to `sortField=name`, `sortDirection=1`, differing from the snapshot default `createTime`, `-1`. `walk`'s `MAX_DEPTH=1024` is a separate local traversal cap. The download code supports HTTP Range/segmented transfer in loopback tests only — not a confirmation of Gofile's live CDN behavior. |
| **Quota & `ipTraffic`** | `GET /accounts/getid` + `GET /accounts/{id}` return `statsCurrent` and the year/month/day `ipTraffic` tree. `gft quota` computes a rolling 30-day traffic total for one or more accounts, with `free_tier_reference_cap_bytes` (`100,000,000,000` bytes — an observed reference marker, not a service commitment). `AsyncGofile.account()` now returns full metadata, matching the sync SDK. |
| **Server listing** | The worktree calls `GET /servers` without owner auth from the CLI and both SDKs. This endpoint does not appear in the fetched API reference snapshot; treat it as an undocumented / not-live-verified code path. |
| **Folder management, copy, clone, dedup** | Source maps `createFolder`, `update`, `copy`, `move`, `import`, `search`, `delete`; the API reference snapshot marks `copy`/`move`/`import`/`search` as Premium, but this was not verified with a live account/action during the audit. `clone` resolves a share code then invokes server-side copy. The snapshot describes `deleteAfterExpiry` only for `expiry`, for Premium folder owners; guest/standard content is deleted at expiry regardless of the flag. The snapshot does not list `recursive` in the update payload and only describes `public` for folders; the code still sends `recursive` and some workflows may send updates with a file ID. Verify before changing the contract. The repo records a smoke test `2026-12-02`, not re-run. |
| **Email registration** | The API reference snapshot says `POST /accounts` needs no token: an empty body creates a guest, a body with `email` creates a standard account and sends a sign-in link carrying a token. `gft register --email`, `Gofile.create_account()` and `AsyncGofile.create_account()` build the email payload; the mutation is never auto-replayed. The email send/response was not checked with a live request, and the snapshot has the date skew. |
| **Content deletion** | The API reference snapshot shows `{status: "ok", data: {}}`; the sync/async clients were fixed to accept an empty mapping or to require `status: "ok"` when per-ID outcomes exist. Wire tests confirm the local client logic; the service response was never called live. |
| **Experimental endpoints (`restore`, `empty-recycle`)** | The API reference snapshot does not list recycle/restore endpoints. The repo records HTTP `404`/`400` in the `2026-12-02` E2E pass; not re-run in the audit. The client stays backward compatible and emits a warning `Upstream Gofile recycle/restore endpoint is experimental and may be unavailable` when the command completes; failures return the error envelope. |
| **Safe `api_status` allowlist** | Reflects only the 15 fixed labels (`ok`, plus known API statuses `error-rateLimit`, `error-notPremium`, `error-token`, `error-wrongToken`, `error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`, `error-limits`, `error-field`, `error-contentsId`, `error-tags`, `error-rootFolder`, `error-protectedFolder`); unknown strings injected by a proxy/gateway are masked as `null`. Field errors map to `INVALID_INPUT`, root/protected folder errors to `ACCESS_DENIED`. Response bodies are never echoed in error messages. |

## 2. Service response → error code mapping

Check order inside `decode_response` (first match wins):

| Condition | `error.code` | `retryable` |
|---|---|---|
| HTTP `2xx` and `status == "ok"` | *(success)* | — |
| `error-owner`, `error-notOwner`, `error-limits`, `error-rootFolder`, `error-protectedFolder` | `ACCESS_DENIED` | no |
| `error-field`, `error-contentsId`, `error-tags` | `INVALID_INPUT` | no |
| HTTP `429` or `error-rateLimit` | `RATE_LIMIT` | **yes** |
| HTTP `>= 500` | `NETWORK_ERROR` | **yes** |
| `error-notPremium` with HTTP `401`/`403` | `ACCESS_DENIED` | no |
| `error-notPremium` (any other code) | `PREMIUM_REQUIRED` | no |
| HTTP `401`/`403`, or `error-token`, `error-wrongToken`, `error-accountId` | `ACCESS_DENIED` | no |
| HTTP `404` or `error-notFound` | `NOT_FOUND` | no |
| Non-JSON body | `SCHEMA_ERROR` | no |
| Everything else | `API_ERROR` | no |

Note: `error-notPremium` with `401`/`403` counts as a generic access denial, it does **not** confirm whether the content code exists and does not identify the precise cause.

## 3. Dependency & Python matrix

- **Python**: `>=3.11` for the entire project and all extras. The source is checked with `mypy --strict`; Ruff retains a conservative `py39` syntax target to avoid unnecessary syntax-only churn.
- **Static & security checks**: `mypy --strict` clean across all `279` runtime modules; `ruff` clean; `bandit` 0 warnings. See [testing](../development/testing.md).
- **Runtime dependencies**: `requests>=2.31,<3`, `PySocks>=1.7.1,<2`, `requests-toolbelt>=1.0,<2`, `rich>=13.7,<16`, `defusedxml>=0.7,<1`. Full extras list: [installation](installation.md).

## 4. Deliberately not implemented

- `POST /accounts/{accountId}/resettoken` (invalidate the current token): reachable only through `gft reset-token`, which requires `--yes`; it is never called implicitly by another command because the old token stops working at once and no replacement is issued.
- Automatic mutation replay after bytes were sent: off by default. GETs and uploads have their own retry-safe policies; the guest `POST /accounts` replays only with `--retry-guest`. Email registration `POST /accounts` never auto-replays, even with that flag, because the link may already have been sent if the response was lost.
- Tor management: `stop-tor` is a compatibility notice only; the tool never starts or stops a Tor service.
