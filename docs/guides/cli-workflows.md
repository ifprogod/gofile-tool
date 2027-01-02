# CLI workflows: high-throughput transfers, sync, encryption, backup, and operations (`0.2.8`)

This guide covers version **`0.2.8`**. [CLI reference](../reference/cli.md) · [Generated option catalog](../reference/cli-options.md) · [Automation contract](../reference/automation-contract.md).
Examples use `--json` wherever a machine-readable result is wanted; drop it for Rich tables. No example passes a raw token on the command line.

## 1. Discover commands offline before executing

```bash
gft commands --group transfer
gft commands --group manage
gft commands --search archive --json
gft examples sync
gft help stream-upload
gft help skill
```

Discovery is 100% offline (`data.network_access` is `false`) and never creates network clients, accounts, or credentials. `gft commands --json` lists the `75` catalogued commands; `gft commands --count` prints only how many match the active filters; `gft examples` prints one runnable example per command.

| Group | Commands in `0.2.8` |
|---|---|
| `transfer` | `download` (`dl`, `d`), `upload` (`up`, `u`), `sync`, `watch` (`wt`), `repo` (`rp`), `pack-upload` (`pu`), `pack-download` (`pd`), `archive-upload` (`au`), `archive-download` (`ad`), `archive-extract` (`ae`), `stream-upload` (`su`), `stream-download` (`sd`), `git-lfs`, `batch`, `queue` (`q`), `check` (`ck`) |
| `inspect` | `info` (`i`, `ls`), `tree`, `links`, `pack-inspect` (`pi`), `verify`, `quota`, `tui` |
| `account` | `guest`, `login`, `register`, `account`, `servers` |
| `manage` | `mkdir`, `rename`, `set`, `copy`, `clone` (`cl`), `move`, `import`, `search`, `dedup` (`dd`), `lifecycle` (`lc`), `public`, `delete` (`rm`), `restore`, `empty-recycle` |
| `links` | `direct-link`, `update-link`, `delete-link`, `serve` (`sv`) |
| `crypto` | `encrypt` (`enc`), `decrypt` (`dec`), `keygen` (`kg`), `sign`, `verify-sig` |
| `local` | `doctor`, `job-status`, `job-reconcile` (`reconcile`), `clean-locks`, `history`, `state`, `webui` (`ui`), `cleanup`, `skill` (`sk`), `plugin`, `schema`, `completion`, `profile` (`pf`, `config`, `profiles`), `commands`, `examples`, `version`, `env`, `support-bundle`, `mcp`, `link-info`, `update-check` |
| `legacy` | `stop-tor` (compatibility notice only; Tor is never managed) |

The parser also accepts eleven expansion commands that the catalogue does not list: `daemon`, `cache`, `backup-run` (`bj`), `backup-drill` (`bd`), `schedule` (`sch`), `schedule-recipe`, `plugin-list`, `controlplane-user-add`, `audit-verify`, `envelope-encrypt` (`encm`), `envelope-decrypt` (`decm`). See [section 8](#8-backup-jobs-storage-plugins-control-plane-envelopes-and-web-console).

Every help page carries a description, the command's own options, and a copy-pasteable `Example:` line: `77` registry commands plus the nine front-end commands (`check`, `profile`, `queue`, `skill`, `plugin`, `mcp`, `commands`, `examples`, `state`). `gft help` adapts to the terminal that renders it - below `72` columns each invocation moves onto its own line with the text indented underneath, entries are separated by a blank line, and a prose line wider than the terminal is wrapped at word boundaries. Example lines are never wrapped, so they can always be pasted back into a shell.

## 2. Browser-free QuickJS auth & Multi-Account TokenPool

```bash
# Create a guest token, request an email sign-in link, and log in an existing token:
gft guest --export-token ./acc1.token --json
gft guest --export-token ./acc2.token --json
gft register --email you@example.com --json  # sends a sign-in link; no token is exported
# Log multiple accounts into a pool (0600):
gft login --token-file ./owner.token --export-token ./owner.copy.token --json
# Combined quota check (volume + rolling 30-day ipTraffic):
gft quota --token-pool ./pool.tokens --auth-mode quickjs --json
```

`register` is a mutating request. If its response is ambiguous, the client does not replay it; check the mailbox and avoid blind manual retries to prevent duplicate sign-in emails.

- `--auth-mode quickjs` / `--auth-mode auto` runs `wt.obf.js` inside an embedded QuickJS sandbox (`64 MiB` RAM, `8 MiB` script ceiling; ~80 ms script evaluation, the first call ~210 ms including the `wt.obf.js` download, then cached for up to 10 minutes per process; zero browser or X11/GTK dependencies).
- `--token-pool FILE` (`0600`, at most `1 MiB` and `10,000` tokens) rotates across Gofile tokens automatically on HTTP `429 RATE_LIMIT`.
- Credentials: `--token-file FILE` (`0600`), `--token-keyring service:account` (needs `[keyring]`), `--token-stdin` (one ASCII line; rejected with stdin/stdout commands), or `GOFILE_TOKEN`. Use only one of `--token-file`, `--token-pool`, `--token-keyring` (more than one is `INVALID_INPUT`); `--token-stdin` cannot be combined with `--token-file`, `--token-pool`, `--token-keyring`, or `GOFILE_TOKEN`; `GOFILE_TOKEN` is read only when no explicit source is given.
- `--export-token FILE` is create-only (`0600` on POSIX; `--force` overwrites). Guest `upload`, `archive-upload`, and `stream-upload` require `--export-token` to preserve management credentials; with `upload --dry-run` it is ignored with a warning because planning mints no credentials.
- `gft guest` always mints a new guest account regardless of any environment token; `gft login` verifies an existing token and saves it to a private file.

## 3. Segmented downloads, UNIX pipes, encrypted archives & zero-disk pack

```bash
# 32-worker / 16-segment parallel Range download with a resumable segment bitmap:
gft dl CONTENT_ID -o ./downloads -w 32 --segments 16 --resume-segments --auth-mode quickjs --token-pool ./pool.tokens --json

# Zero-disk UNIX pipe streaming (stdin -> Gofile -> stdout) with SHA-256 + MD5 check:
tar -czf - ./logs | gft stream-upload --name logs.tar.gz --folder-id FOLDER_ID --upload-region fastest --token-file ./acc1.token --auth-mode quickjs --json
gft stream-download CONTENT_ID --token-file ./acc1.token --auth-mode quickjs > ./logs.tar.gz

# Directory .tar.gz + GFTENC01 AES-256-GCM encryption + SafeTarExtractor extraction:
GFT_KEY='passphrase' gft archive-upload ./src --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./acc1.token --auth-mode quickjs --json
GFT_KEY='passphrase' gft archive-download CONTENT_ID -o ./restored --key-env GFT_KEY --token-file ./acc1.token --auth-mode quickjs --json

# Zero-temp-disk _SliceStream chunking with Reed-Solomon parity, reassembly and inspection:
gft pack-upload ./vm.raw --chunk-size 64MiB -w 16 --parity-shards 4 --folder-id FOLDER_ID --token-file ./acc1.token --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored_vm -w 16 --segments 8 --direct-unpack --token-file ./acc1.token --auth-mode quickjs --json
gft pack-inspect CONTENT_ID --verify-pubkey 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef --token-file ./acc1.token --auth-mode quickjs --json

# One member of an indexed .tar + .gftidx.json archive over HTTP Range:
gft archive-upload ./src --folder-id FOLDER_ID --archive-compression none --token-file ./acc1.token --auth-mode quickjs --json
gft archive-extract FOLDER_ID --member docs/report.pdf -o ./extracted --token-file ./acc1.token --auth-mode quickjs --json
```

- `--segments 1..128` only applies to files `>= 2 MiB` (`>= 1 MiB` per segment; smaller files use one stream). `--resume-segments` persists a `.part.gftseg` bitmap so an interrupted transfer continues where it stopped.
- `--limit-rate 20MiB/s` (alias `--rate`) caps aggregate bandwidth; `--adaptive-rate` enables AIMD pacing.
- `--strict` turns unsafe remote names into `UNSAFE_PATH` instead of a warning-and-skip.
- `--no-verify` degrades to size-only validation; the default checks hashes, and `--verify` overrides the profile's choice.
- `archive-upload --archive-compression none` without encryption also publishes a `.gftidx.json` index for `archive-extract`; `zstd` needs the `[zstd]` extra.
- `pack-upload --parity-shards 0..64` adds Reed-Solomon GF(2^8) parity shards; `pack-inspect` reports intact, missing, and recoverable shards without downloading the payload.
- `gft public CONTENT_ID` updates the selected content's public attribute; actual read access remains server-controlled and may depend on folder inheritance. Before relying on privacy for a child inside a public folder, test with a disposable folder and a separate reader account. This audit did not run a live visibility test.

## 4. Four-mode sync, `watch`, dedup, cloud clone & `lifecycle`

```bash
# Push new/changed files to Gofile (default mode):
gft sync ./dataset --folder-id FOLDER_ID -w 16 --auth-mode quickjs --token-file ./acc1.token --json
# Pull remote changes into a local directory (TARGET is a content code, -o is the destination):
gft sync CONTENT_ID -o ./dataset --pull -w 16 --auth-mode quickjs --token-file ./acc1.token --json
# Mirror push (deletes remote files that no longer exist locally — requires --yes):
gft sync ./dataset --folder-id FOLDER_ID --mirror --yes -w 16 --auth-mode quickjs --token-file ./acc1.token --json
# Non-destructive two-way merge:
gft sync ./dataset --folder-id FOLDER_ID --bidirectional -w 16 --auth-mode quickjs --token-file ./acc1.token --json

# Watch a directory and push increments (default 1 cycle; 0 = run continuously):
gft watch ./dataset --folder-id FOLDER_ID --watch-interval 5 --max-cycles 0 --hash-cache ./dataset.hash.sqlite3 --token-file ./acc1.token --auth-mode quickjs --json

# Audit a folder and drop duplicate copies (size, md5) you own:
gft dedup FOLDER_ID --recursive --auth-mode quickjs --token-file ./acc1.token --json
gft dedup FOLDER_ID --recursive --apply --yes --auth-mode quickjs --token-file ./acc1.token --json

# Server-side copy from a public share code into your folder (0 bytes of local bandwidth):
gft clone SHARE_CODE --destination FOLDER_ID --auth-mode quickjs --token-file ./acc1.token --json

# Content lifecycle: audit expiry, extend retention, heal from a local mirror:
gft lifecycle FOLDER_ID --lifecycle-action audit --warn-days 14 --token-file ./acc1.token --auth-mode quickjs --json
gft lifecycle FOLDER_ID --lifecycle-action keepalive --extend-days 30 --yes --token-file ./acc1.token --auth-mode quickjs --json
gft lifecycle ./dataset --lifecycle-action heal --folder-id FOLDER_ID --token-file ./acc1.token --auth-mode quickjs --json
```

- `sync --pull` takes the remote code as `TARGET` and does not use `--folder-id`; `--mirror` applies to push only and needs `--yes` (except with `--dry-run`); `--bidirectional` needs `--folder-id` and cannot be combined with `--pull` or `--mirror`.
- `--hash-cache FILE` is a SQLite cache of `(device, inode, size, mtime_ns)` shared by `sync`, `watch` and `lifecycle`.
- A push re-uploads a changed file and then removes the superseded remote copy, so each local path maps to exactly one remote object; a pull that meets several objects with the same path downloads the newest and warns about the older ones.
- `lifecycle heal` re-uploads local files that are missing or altered remotely and never deletes remote-only files (it does not use `--mirror`); `keepalive` moves the expiry date, so it requires `--yes`.

## 5. Ten-million-file SQLite WAL uploads, `gft queue`, and `gft check`

```bash
gft upload ./lake --recursive --folder-id FOLDER_ID --job-dir ./lake.job --journal-backend sqlite --upload-workers 32 --auth-mode quickjs --token-file ./acc1.token --json
gft job-status --job-dir ./lake.job --json
gft job-status --job-dir ./lake.job --summary --json
gft job-reconcile --job-dir ./lake.job --apply --auth-mode quickjs --token-file ./acc1.token --json
gft queue add CONTENT_ID --queue-dir ./queue --out ./downloads --workers 16
gft queue list --queue-dir ./queue
gft queue drain --queue-dir ./queue --jobs 8 --token-file ./acc1.token --auth-mode quickjs
gft ck links.txt -x --token-file ./acc1.token --budget 20GiB -j 8 -w 16 --auth-mode quickjs
```

- `--journal-backend json` (default, `state.part.json` `<= 512 MiB`) or `sqlite` (`state.sqlite3`, O(1) incremental WAL transactions). `--resume` continues a job after verifying completed files; `job-reconcile` resolves uncertain `inflight` records, and only with `--apply` writes a timestamped backup (reported as `backup`) before clearing `inflight`.
- `job-status` returns the whole decoded snapshot (`directories`, `files`, `inflight`); `--summary` returns only `directory_count`, `file_count`, `states` (files per state), and `inflight`, so a million-file SQLite journal stays inspectable without reading a file row.
- `gft queue` prints the v1 envelope and accepts `--json`; the action payload sits under `data.result` next to `data.action` and `data.queue_schema_version: 1`, and a terminal without `--json` shows a table. Execution options require `run`, `drain`, or `worker` (the worker does not accept `--resume`); `run` executes exactly one job, `drain --jobs 1..128` runs in parallel, and a failed job returns `PARTIAL_FAILURE`. The foreground `worker` processes jobs serially until stopped.
- `gft check` downloads only with `-x/--execute`; `-n/--dry-run` is an offline preview. `-b/--budget` (alias `--max-bytes`) caps admitted payload, `-U/--unlimited` removes the ceiling, `--continue-on-error` / `--fail-fast` decide what happens after a target fails, and `--offset N` skips the first N unique targets.

## 6. FastCDC backup repository (`repo`), Git LFS, and local gateway (`serve`)

```bash
# Initialise a repository (add --key-env for an encrypted one), back up, list, check, restore:
gft repo FOLDER_ID --repo-action init --token-file ./acc1.token --auth-mode quickjs --json
gft repo ./dataset --repo-action backup --folder-id FOLDER_ID --tag nightly -w 16 --token-file ./acc1.token --auth-mode quickjs --json
gft repo FOLDER_ID --repo-action snapshots --token-file ./acc1.token --auth-mode quickjs --json
gft repo FOLDER_ID --repo-action check --token-file ./acc1.token --auth-mode quickjs --json
gft repo FOLDER_ID --repo-action restore --snapshot-id latest -o ./restored -w 16 --token-file ./acc1.token --auth-mode quickjs --json

# Print a Git LFS custom transfer agent config snippet:
gft git-lfs FOLDER_ID --lfs-mode config --token-file ./acc1.token --auth-mode quickjs --json

# Local gateway: HTTP 206 Range / WebDAV / S3:
gft serve CONTENT_ID --protocol http --bind-host 127.0.0.1 --port 8080 --gateway-auth-env GFT_GATEWAY_SECRET --token-file ./acc1.token --auth-mode quickjs
gft serve CONTENT_ID --protocol s3 --bucket gofile --port 9000 --serve-requests -1 --token-file ./acc1.token --auth-mode quickjs --json
gft serve CONTENT_ID --protocol webdav --mount /mnt/gofile --rclone-arg=--dir-cache-time=30s --token-file ./acc1.token --auth-mode quickjs
```

- `repo` defaults to `--repo-action snapshots`; `backup` needs both `SOURCE_DIR` and `--folder-id`; its result has `ok`, `snapshot_id`, `tag`, `encrypted`, `signed`, `file_count`, `total_bytes`, `uploaded_chunks`, `uploaded_plain_bytes`, `deduped_chunks`, and `dedup_saved_bytes`. `init` with `--key-env` creates an encrypted repository, which then requires `--key-env` for `backup`, `snapshots`, `restore`, and `check` (`AUTH_REQUIRED` otherwise); a plaintext repository rejects a passphrase (`INVALID_INPUT`). `--sign-key-env` signs snapshots, `--verify-pubkey` verifies on restore, `--prune --yes` deletes orphan chunks.
- `serve --mount DIR`: runs the WebDAV gateway in a background thread and executes
  `rclone mount :webdav: DIR --webdav-url <endpoint>/ --vfs-cache-mode writes` in the foreground, so owned content
  appears as a local directory without a natively implemented filesystem — Gofile hands out signed, expiring download
  links and has no rename or random write, which rclone's VFS layer already models. It needs `rclone` on `PATH`
  (`MOUNT_UNAVAILABLE` when missing), `--protocol webdav` only, an existing absolute directory that is not a symlink
  (`UNSAFE_PATH`), and cannot be combined with `--serve-requests`; when rclone exits, the gateway shuts down and the
  command returns `rclone_exit`. `--rclone-arg` appends flags to the rclone argv (repeatable) and `--dry-run` prints that
  argv without mounting anything.
- `serve --serve-requests N`: `0` serves continuously, `-1` is a bind test, `N > 0` serves exactly N requests. `--port 0` picks an ephemeral port. `--gateway-auth-env` holds a Bearer/Basic secret, or `ACCESS_KEY:SECRET_KEY` for the S3 protocol.

## 7. Encryption, asymmetric keys, signatures, and multi-recipient envelopes

```bash
# Local encryption (GFTENC01 = PBKDF2; GFTENC02 = Argon2id or an X25519 recipient):
GFT_KEY='passphrase' gft encrypt ./report.pdf -o ./report.pdf.gftenc --key-env GFT_KEY --json
GFT_KEY='passphrase' gft encrypt ./report.pdf -o ./report.pdf.gftenc --key-env GFT_KEY --kdf argon2id --encrypt-filenames --json
GFT_KEY='passphrase' gft decrypt ./report.pdf.gftenc -o ./report.pdf --key-env GFT_KEY --json

# Generate keys, sign a manifest, verify it:
gft keygen --key-type ed25519 -o ./signing.json --json
gft keygen --key-type x25519 -o ./recipient.json --json
GFT_SIGN_KEY='<private hex>' gft sign ./manifest.json --sign-key-env GFT_SIGN_KEY -o ./manifest.signed.json --force --json
gft verify-sig ./manifest.signed.json --verify-pubkey 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef --json

# GFTENC03 envelope for multiple passphrases and X25519 recipients:
GFT_KEY='passphrase' gft envelope-encrypt ./report.pdf -o ./report.pdf.gftenc03 --key-env GFT_KEY --recipient 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef --json
GFT_KEY='passphrase' gft envelope-decrypt ./report.pdf.gftenc03 -o ./report.pdf --key-env GFT_KEY --json
```

- `encrypt` / `decrypt` require an explicit `-o FILE` and refuse an existing destination (`COLLISION`). `GFTENC01` uses PBKDF2-HMAC-SHA256 (`200,000` iterations); `GFTENC02` adds Argon2id (`--kdf argon2id`) or an X25519 recipient (`--recipient-pubkey`). `--encrypt-filenames` deterministically encrypts the output file name to `gftn_…` and needs `--key-env`.
- `keygen -o FILE` writes a JSON object (`algorithm`, `public_key`, `private_key`), not raw hex. Private keys should only cross the process boundary through environment variables (`--sign-key-env`, `--identity-key-env`).
- Every `--verify-pubkey`, `--recipient`, and `--recipient-pubkey` value is exactly 64 hex characters (32 bytes), the form `gft keygen` prints in `public_key`; a shorter value is `INVALID_INPUT`. The repeating pattern in the examples is a placeholder.
- `envelope-encrypt` accepts `--key-env`, repeatable `--passphrase-env`, and repeatable `--recipient HEX`; without `-o` the output defaults to `<input>.gftenc03`. `envelope-decrypt` needs one passphrase or one private key; the default output is `<input>.plain`.

## 8. Backup jobs, storage plugins, control plane, envelopes, and web console

```bash
# Declarative backup job spec (JSON, or TOML on Python 3.11+ with tomli):
gft backup-run ./nightly.json --token-file ./acc1.token --auth-mode quickjs --json
gft backup-drill ./nightly.json -o ./drill --token-file ./acc1.token --auth-mode quickjs --json
gft schedule ./nightly.json --once --token-file ./acc1.token --auth-mode quickjs --json

# Storage plugins, control-plane RBAC, and hash-chain audit:
gft plugin-list --json
gft controlplane-user-add alice --role operator --audit-log ./audit.jsonl --json
gft audit-verify ./audit.jsonl --json

# Local read-only web console (token from GFT_WEB_TOKEN or generated per process):
gft webui --once --json
```

- A job spec requires `name`, `source`, `folder_id` and accepts `compression` (`gz`, `st`, `xz`, `none`), `schedule` (`30s`, `5m`, `2h`, `1d`, or seconds), `include`, `exclude`, `min_size`, `max_size`, `max_files`, `retention`, `verify`, `storage` (`gofile`, `local`, `s3`, `sftp`, `webdav`, or a registered plugin) and `storage_options`. Unknown fields fail with `SCHEMA_ERROR`; credentials never live in the spec.
- `backup-drill` restores the latest backup into an isolated directory and compares every file by SHA-256 without touching the source. `schedule` runs on the spec's interval: `--once` for a single run, `--max-cycles N` to bound the cycles (`0` = continuous).
- `controlplane-user-add` prints a one-time token and stores only its SHA-256 digest; `audit-verify` returns `INTEGRITY_ERROR` on a broken hash chain. `webui` binds loopback only unless `--allow-remote` is combined with a strong `GFT_WEB_TOKEN`; wildcard binds are always refused.
- The web console is a read-only dashboard over the journal tree: `/api/jobs` summarizes every job journal under `--root` (counts by state, backend, modification time) and `/api/history?size=&sha256=&md5=` answers the same lookup as `gft history`. Both require the token header, the shell itself carries no data, and nothing in the console writes, repairs, or deletes a journal.

### Recurring commands without a job spec (`gft schedule-recipe`)

```bash
# Daily health check at 03:00 as a user systemd timer (service + timer pair printed as JSON):
gft schedule-recipe doctor --json | jq -r '.data.units[] | "\(.filename)\n\(.content)"'

# Queue drain every 10 minutes as a launchd agent:
gft schedule-recipe queue-drain --platform launchd --every 10m --json

# Mirror sync every 15 minutes as a Windows scheduled task:
gft schedule-recipe sync-mirror --platform windows --every 15m \
  --folder-id FOLDER_ID --local-dir /srv/mirror --json

# Run the daemon itself under a supervisor (one long-lived service, restarts on crash):
gft schedule-recipe daemon --config-file /etc/gofile-tool/daemon.json --json
```

- `schedule-recipe` renders the unit files plus the exact install steps and keeps no state — your service manager owns the schedule afterwards. Every recipe embeds a real `gft` command line, so a broken command line can never be scheduled.
- Recipes: `doctor` (daily `03:00` by default), `queue-drain` (every `5m`), `sync-mirror` (every `15m`; requires `--folder-id` and `--local-dir`), and `daemon` (one long-lived `gft daemon run --config-file FILE`). Override with `--every DURATION` or `--at HH:MM` (mutually exclusive); `--unit-name` renames the generated unit.
- `daemon` is the only service recipe: it requires `--config-file` (a config-less `gft daemon run` is rejected) and refuses `--every`/`--at`, because the daemon owns the per-job intervals. It renders `Type=simple` with `Restart=always`/`RestartSec=5s` and `KillSignal=SIGTERM` on systemd, `RunAtLoad`/`KeepAlive` on launchd, and a `/sc onstart /rl highest` task on Windows. `~` in the config path is expanded for you; use an absolute path in the rendered unit.
- Platforms: `systemd` (default; `.service` + `.timer`, `systemctl --user enable --now`), `launchd` (plist into `~/Library/LaunchAgents/`), `windows` (`schtasks /create` in a `.cmd`).

### Have I uploaded this before? (`gft history`)

Job journals already record the remote id and digests of every uploaded file, but one journal at a time. `gft history` joins all of them read-only, so a re-run, a mirror rebuild, or an audit can answer "where did these bytes go" without re-uploading anything:

```bash
# Hash one local file and look it up across every journal under the state root:
gft history ./big.iso --root ~/.local/state/gofile-tool --json

# Query explicitly when the file is gone but the digests are known:
gft history --root /srv/gft/jobs --size 4718592 --sha256 HEX --limit 5 --json
```

- SQLite journals are opened `mode=ro`, JSON snapshots are only decoded; the command never takes a writer lock, never repairs, and never deletes.
- The walk stops at depth `4`, skips vendor directories (`node_modules`, `.venv`, `__pycache__`, ...) and refuses symlinked journals; corrupt, locked, or foreign journals are listed under `journals_skipped` with a reason instead of failing the query.
- Matches carry the journal path, backend, job-relative `path`, `state`, `file_id`, both digests, `size`, and the journal modification time, newest journal first.

### What is on this machine before I run anything? (`gft state`)

`gft state` is the read-only answer to "what would `cleanup`, `queue drain`, `cache`, or `clean-locks` touch?" It opens no client, reads no token, and creates nothing — a fresh machine reads all-missing instead of failing:

```bash
gft state --format plain                            # table: kind, entries, bytes, path
gft state --queue-dir ./queue --job-dir ./jobs --json
```

- Roots: upload job journals (`--job-dir`, default `$XDG_STATE_HOME/gofile-tool/jobs`), the persistent download queue (`--queue-dir`, listed only when you name it), lock directories (`--lock-dir`, default the cache `download-checks` directory), the blob cache (`--cache-dir`, default `$XDG_CACHE_HOME/gofile-tool/blobs`), the profiles file, the plugin allowlist, and the policy file.
- Each root reports `exists`, `entries`, `bytes`, `newest` (epoch seconds of the newest file), `symlinks` (counted, never followed), and `truncated`. `totals` adds `roots`, `missing`, `entries`, `bytes`, and `truncated`.
- The walk stops at `MAX_ENTRIES` (`200,000`) per root, so a mistaken `--job-dir $HOME` cannot turn an inspection into a filesystem scan; a capped walk says `truncated: true` instead of reporting a short count as if it were complete.
- A root that is a symlink is reported as `symlink: true` with zero entries: `gft state` never follows a link out of the directory you named.

### One process, many schedules (`gft daemon`)

Save this as `daemon.json` — every job is an exact command line plus an interval:

```json
{
  "version": 1,
  "jobs": [
    {"name": "mirror", "command": ["gft", "sync", "--mirror", "--folder-id", "FID", "/srv/mirror"], "interval": "15m", "timeout": "30m"},
    {"name": "drain",  "command": ["gft", "queue", "drain"], "interval": "5m"},
    {"name": "check",  "command": ["gft", "doctor", "--local"], "interval": "1d"}
  ]
}
```

```bash
gft daemon run --config-file ./daemon.json --json     # SIGTERM stops cleanly after the current pass
gft daemon status --json                              # totals plus runs/failures/last entry per job
```

- `gft daemon` reuses the declarative scheduler: one loop, each due job runs as a subprocess with its optional `timeout`, and every run appends a line to `$XDG_STATE_HOME/gofile-tool/daemon/journal.jsonl` (override the root with `XDG_STATE_HOME`). `gft ...` commands resolve through the running interpreter, so the daemon needs no `PATH` entry for `gft`.
- The daemon logs to stderr/journald and journals results — it never manages processes, renders no service files, and `status` is a pure journal read. Use `gft schedule-recipe daemon --config-file FILE` for the supervised unit, or plain `schedule-recipe` when you prefer one timer per command instead.
- Config is `.json` or `.toml` (`version: 1`, non-empty `jobs`, unique `name`, non-empty `command` argv, `interval` like `30s`/`5m`/`2h`/`1d`, optional `timeout`); unknown fields fail with `SCHEMA_ERROR`.

## 9. Terminal controls, Profiles (`16 MiB`), and Bundled Agent Skill (`gft skill`)

```bash
gft commands --format rich --theme violet --width 120 --rows 30 --compact
gft profile init
gft profile validate
gft profile resolve fast --json
gft -p fast download CONTENT_ID -o ./downloads
gft skill check --json
gft skill install -o ~/.claude/skills --json
gft doctor --local --json
```

| Control | Contract (`0.2.8`) |
|---|---|
| `--theme cyan/violet/ocean/mono` | Fixed accent palette; `mono` disables color |
| `--width 40..1000` | Rich output width, default terminal auto-detection |
| `--rows 1..100000` | Rich table row ceiling (default 50); never truncates `--json` or `plain` |
| `--compact` | One-line status header instead of a panel |
| `--lang en/vi` or `GFT_LANG` | Localizes `error.message` and `warnings` only — every runtime message raised by an error constructor has a Vietnamese rendering, fixed sentences from the catalog and interpolated ones from the template catalog (`tools/quality/check_i18n_coverage.py` fails when a new message lands untranslated) |
| `gft profile` (`pf`, `config`) | `~/.config/gofile-tool/profiles.json` (or `$XDG_CONFIG_HOME/gofile-tool/profiles.json` when that variable is set to an absolute path; `--config` to change), `{"version": 1, "profiles": {name: {command, target?, options}}}`, regular non-symlink file up to `16 MiB`; profile names match `[A-Za-z0-9_-]{1,64}`; never stores raw secrets or consent (`token`, `token-pool`, `password`, `value`, `execute`, `yes`, `force`, `apply`, `overwrite`, `token-stdin`, `help`, `version`, `export-token`, `browser-no-sandbox` are rejected); `gft profile init` writes the file `0600` with two sample profiles, `weekly` and `fast` |
| `-p NAME` / `--profile NAME` | Expands a profile for any command; explicit flags override profile options and the typed command must match the profile's `command` |
| `gft skill` (`sk`) | `show`, `path`, `check`, `install -o DIR [--force]` (default `./.agents/skills`) for AI coding agents |
| `gft doctor --local` | Offline preflight: version, Python, platform, filesystem guard, installed extras, and the `PLATFORM_SUPPORT`, `OUTPUT_DIRECTORY`, `PROXY_CONFIGURATION`, `BROWSER_SANDBOX`, `TOKEN_PROVIDER`, `RCLONE` checks; `--network-only` probes fixed HTTPS endpoints without creating an account and `--network-strict` exits `4` when one is unreachable |

## 10. Quick reference

- **Environment**: `GOFILE_TOKEN`, `GOFILE_PROXY`, `GOFILE_PROXY_PREFIX`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `GFT_LANG`, `NO_COLOR`, `GOFILE_PASSWORD` (`gft-mcp`), `GFT_WEB_TOKEN` (`gft webui`). Reverse-proxy prefixes route only through an operator-trusted HTTPS endpoint; TLS verification remains enabled. Every other secret is passed by variable name: `--password-env`, `--key-env`, `--identity-key-env`, `--sign-key-env`, `--gateway-auth-env`, `--webhook-secret-env`, `--passphrase-env`. `GFT_KEY` and `GFT_SIGN_KEY` are caller-chosen example names only.
- **Exit codes**: `0` success; `2` `INVALID_INPUT` / `UNSAFE_PATH` / `COLLISION`; `3` `AUTH_REQUIRED` / `ACCESS_DENIED` / `NOT_FOUND` / `PREMIUM_REQUIRED` / `PASSWORD_REQUIRED` / `CONTENT_EXPIRED` / `CONTENT_FROZEN`; `4` `NETWORK_ERROR` / `RATE_LIMIT` / `DEADLINE` / `BUSY`; `5` `PARTIAL_FAILURE` / `INTEGRITY_ERROR`; `130` `CANCELLED`; `6` for every other code.
- **Retries**: GET requests, uploads rejected with `429`/`5xx` or never sent, and guest creation with `--retry-guest`. An ambiguous mutation is never replayed.
- Full details: [Automation contract](../reference/automation-contract.md) · [Runtime limits](../reference/limits.md) · [Troubleshooting](troubleshooting.md).
