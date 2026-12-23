# Gofile API compatibility audit report

**Audit cutoff:** `2026-12-04` · **code baseline:** commit `2e482d2` + unreleased worktree · **status:** offline audit, not live-confirmed.

> **Time caveat:** the [`gofile.io/api`](https://gofile.io/api) document was fetched for cross-checking; the web-search index of that lookup recorded page age `2026-12-14`, after the `2026-12-04` audit cutoff. The snapshot is used as retrieved reference content and does **not** prove those semantics existed on the audit day. The repo records one Live E2E run `2026-12-02`; that run was not re-executed and its original logs/artifacts were not inspected. The original audit made no API request, no email registration, no Premium operation and no authenticated live test.
>
> **Documentation review (`2026-12-19`):** this page's historical cutoff is unchanged. The refresh was offline and documentation-only; no external API calls or authenticated tests were performed, so current service behavior remains unverified.

## 1. Method and evidence levels

| Label | Evidence | Can conclude | Cannot conclude |
|---|---|---|---|
| **D** | Content of the official API page was fetched | The page returned endpoint, parameter, status and response examples as of snapshot time | Current or historical service behaviour at `2026-12-04` |
| **S** | Reading the worktree source, e.g. `api/management.py`, `api/transport/response.py`, `client/`, `async_client.py`, CLI, MCP, gateway | Method/path/body/header the client intends to send; limits and branches in code | Whether the server accepts the payload, entitlements, whether email was sent, or whether a remote mutation completed |
| **T** | Unit tests, HTTP loopback/wire tests, service doubles | Client behaviour before/after receiving a fake response; method/path/body/auth; retry rules and local test replacement | Correctness of responses/permissions from Gofile production, TLS/CDN or live upload regions |
| **L** | Live Gofile observation | **No new L in this audit.** | Confirms no remote operation in this worktree |

The detailed endpoint inventory and capability matrix live in [gofile_api_inventory.en.md](gofile_api_inventory.en.md). SDK/error-code cross-checking lives in [gofile-api-compatibility.en.md](../guides/gofile-api-compatibility.en.md).

## 2. Key findings

### Upgraded in the worktree

1. **Email registration:** added `register --email`, `Gofile.create_account(email)` and `AsyncGofile.create_account(email)` on `POST /accounts`; the registration request carries no Bearer token, the response is redacted, and it is never auto-replayed because the email/link may already have been sent even if the response was lost.
2. **Expiry:** added `deleteAfterExpiry` only for `set expiry` with a boolean type check; the CLI requires `--yes` for expiry and has `--delete-after-expiry`; the sync/async SDK exposes `delete_after_expiry`.
3. **Listing depth:** separated the API request limit `maxdepth=1..16` from the local traversal ceiling `MAX_DEPTH=1024`; the code sends exactly the query parameter name `maxdepth`.
4. **Delete response:** sync/async clients accept the documented empty object `data: {}`; if the server returns a per-ID map, `status: "ok"` is required for every requested ID.
5. **API error labels:** the decoder only reflects fixed labels; added the field/root/protected-folder labels seen in the snapshot, mapping field to `INVALID_INPUT` and root/protected folder to `ACCESS_DENIED`. Unknown labels stay masked; the body is never echoed.
6. **Replacement via the gateway:** switched WebDAV PUT and S3 PutObject/CompleteMultipart from **delete the old object before upload** to **upload the new one first, then delete the old ID**. A failed upload leaves the old object intact. If deleting the old one fails/is unconfirmed after a successful new upload, the gateway returns a partial/502 error, keeps the new object and states that duplicates may remain; it does not attempt to delete the new object because the old DELETE result may be ambiguous.
7. **Async SDK:** added parity for account details, registration, management wrappers and listing options; transfer/management paths without their own HTTP/2 continue to run through the synchronous client inside `asyncio.to_thread`.

These changes are verified by offline/loopback tests; they create no **L** evidence.

### Differences to keep explicit in the docs

| Item | Snapshot content **D** | Source behaviour **S** | Audit conclusion |
|---|---|---|---|
| `GET /contents/{id}` | Premium badge for direct API listing; snapshot states `maxdepth` 1–16, default sort `createTime` / direction `-1` | `ContentMixin.info` uses the website-token flow (`website=True`), sends `maxdepth` when specified, and always sends the client defaults `sortField=name`, `sortDirection=1` | Do not call this a confirmed direct-API Premium bypass. Client defaults differ from documented defaults; record it as explicit client behaviour, not live-tested. |
| `PUT /contents/{id}/update` | Snapshot describes attributes and `deleteAfterExpiry`; does not list `recursive`; `public` applies to folders | `manage`/`set_public` send `recursive`; `set_public` and `upload(public=True)` may send an update for a file content ID with the same parent folder | Payload/object does not yet match the snapshot description. Do not drop `recursive` or change `public` semantics based only on a post-cutoff snapshot; confirm upstream before changing the contract. |
| `POST /contents/createFolder` | `folderName` and `public` optional; omitting `public` inherits from the parent | CLI/SDK generic `mkdir` requires a name and sends `public: false` | Deliberately never self-publishes; differs from inherit behaviour if the API omits the field. |
| `GET /servers` | Not present in the fetched API reference snapshot | `servers` calls `GET /servers` without an owner token | Keep as an endpoint the code has but the reference snapshot does not list; not live-verified. |
| `DELETE /contents` | Success example returns `{ "status": "ok", "data": {} }`; deletes may go to a recycle bin if the account has the feature | Client accepts `{}` or full per-ID results; permanent deletion cannot be inferred from a success response | Do not describe `delete` as permanent; recoverability is decided by service configuration. |
| `POST /contents/copy`, `PUT /contents/move`, `POST /contents/import`, `GET /contents/search`, direct links | Snapshot tags these endpoints Premium | Code has wrappers/CLI; folder passwords are hashed before sending; `auth` in the direct-link payload is sensitive data | Code surface exists; actual entitlements and payloads depend on upstream and were not checked live. |
| Account reset / recycle | Snapshot has a reset-token endpoint; notes guest reset may lose access; recycle endpoints were dropped from the reference while in beta | Reset-token is implemented owner-scope only (pure revoke, no replacement; PR #116); restore/recycle remain legacy routes in the code | Guest resets are unrecoverable by design; do not assert recycle routes exist in the public API. |

### Object replacement and the error window

Before the change, WebDAV PUT, S3 PutObject and S3 multipart completion called DELETE on the current object **before** uploading the replacement. If the next upload failed, the old data was already gone. The worktree now uploads first and DELETEs the old ID afterwards. Loopback tests cover both situations: an upload failure keeps the old object; a DELETE failure after upload keeps both versions and returns a partial notice. This is not an atomic transaction: if the DELETE committed but the response was lost, only the replacement may remain; if the DELETE did not commit, duplicate name/key may exist. This audit made no live release claims.

## 3. Workflow surface matrix

| Workflow | CLI `gft` | Sync SDK `Gofile` | Async SDK `AsyncGofile` | MCP | Web surfaces in the repo |
|---|---|---|---|---|---|
| Guest / account / email | `guest`, `account`, `register --email`, `servers` | `new_account`, `account`, `create_account`, `servers` | Same group; account/register use direct async requests, guest/quota delegated via thread | `gofile_quota` (no registration/account profile tool) | `webui` is local health/metrics only; `serve` needs an owner token |
| Listing / metadata | `info`, `tree`, `links`, workflow download/sync/dedup/clone | `info`, `walk`, transfer/management workflows | `info`/`walk`, listing options forwarded via thread | `gofile_info` page/page-size only; `gofile_tree` has include/exclude and a max-files cap | WebDAV PROPFIND/GET/HEAD; S3 List/GET/HEAD; not a Gofile admin UI |
| Upload | file/tree/stream/archive/pack/sync/repo/Git LFS; upload-region | `upload`, `upload_tree`, `stream_upload`, `archive_upload`, `pack_upload`, sync/repo | `upload`, `pack_upload`, sync push; no dedicated wrappers for archive/stream/tree/repo/Git LFS | `gofile_upload` one file inside the read-root into the configured folder scope | WebDAV PUT; S3 PutObject/UploadPart/CompleteMultipart |
| Download | file/tree/stream/archive/pack/sync/queue/check | download/stream/archive/pack/sync | transfer wrappers run via thread | `gofile_download` inside the granted download-root | WebDAV GET/HEAD; S3 GET/HEAD and Range |
| Management mutation | mkdir/rename/set/public/copy/move/import/search/delete/direct-link; confirmation per operation | wrapper methods + `manage` | wrapper methods + `manage` via thread for management | No delete/publish/direct-link exposed; MCP upload can write content | WebDAV MKCOL/DELETE; S3 DELETE; gateway exposes no attribute update |
| Backup / repository / local UI | sync/repo/lifecycle/watch, `serve`, `webui` | sync/repo methods | sync push/pull and quota via thread; no repo-specific wrapper in async | pack/repo tools only enabled by flag and token scope | `webui` never calls Gofile; `serve` is a WebDAV/S3 gateway for granted folders |

**MCP policy:** remote tools require a token present at startup and the matching allow flag; no guest is created automatically. `gofile_info` does not expose the SDK's sort/filter/max-depth; `gofile_tree` caps file count/size. Tree/account/upload/download tools may not be enabled at once. **Web UI:** a local status page, no Gofile quota and no content-admin UI. **Gateway:** performs Gofile requests on behalf of local WebDAV/S3 clients; server-side entitlement/token rules still apply.

## 4. Gaps and next verification

1. Use disposable account/content and only with explicit approval to test live: email registration (was the email/link sent), `maxdepth`/sorting, `recursive`, `public` folder-vs-file, the `public: false` folder-creation payload, `/servers`, upload response fields and HTTP Range from the storage host.
2. Check Premium entitlements only with a suitable account; never use `error-notPremium`/HTTP `401` as proof that content exists or does not exist.
3. Inspect the original output/logs/artifacts of the `2026-12-02` Live E2E run before reusing any figure/claim from the README/verification docs.
4. If upstream confirms different `recursive` or `public` semantics, update contract tests and docs before changing code; never guess from a post-cutoff `gofile.io/api` snapshot.
5. Gateway replacement cannot guarantee an atomic rename on Gofile. If a DELETE goes unconfirmed, an operator must inspect the folder/key to clean duplicates safely.

## 5. Offline reproduction

```bash
PYTHONPATH=src python -m pytest -q tests/integration/test_management_wire.py
PYTHONPATH=src python -m pytest -q tests/unit/gateways/test_webdav.py tests/unit/gateways/test_s3_write_paths.py tests/unit/gateways/test_s3_multipart.py
python tools/dev.py check
```

The gate above only checks worktree quality and test doubles/loopback; it never calls the Gofile service.
