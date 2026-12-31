# Cookbook: ten recipes for the jobs people actually run

Every recipe is a copy-paste command line that this release parses, and each one names the guardrail that applies. Nothing here needs a second machine, a GUI, or a service account — but the same commands work unchanged from `gft schedule-recipe` when you want the OS to own the schedule.

**Before the first recipe:** `gft login` (or `gft guest`) once, so the account token exists, and `gft doctor --local --fix-plan` once, to confirm the local environment:

```bash
gft doctor --local --fix-plan
```

`--fix-plan` prints one entry per failing check with the exact commands that resolve it, so a red check is a next action rather than a mystery.

## 1. Back up a photo library, one way, and never re-upload what is already there

```bash
gft sync ./photos --folder-id AbCdEf123 --include "**/*.jpg" --dry-run
gft sync ./photos --folder-id AbCdEf123 --include "**/*.jpg"
```

`sync` diffs by MD5 and size, so a rerun uploads only what changed. Keep `--hash-cache ./photos.hashcache` between runs to skip re-hashing unchanged files; `--dry-run` prints the plan without touching the network.

## 2. Two-way sync with a conflict rule you can read

```bash
gft sync ./notes --folder-id AbCdEf123 --bidirectional --dry-run
gft sync ./notes --folder-id AbCdEf123 --bidirectional
```

`--bidirectional` merges both directions by MD5/size; a file changed on both sides is resolved by the documented rule rather than by the last writer. Always run the `--dry-run` pass first — it lists the changes each direction would make.

## 3. Share a file temporarily, then take it back

```bash
gft upload ./report.pdf --folder-id AbCdEf123 --public   # upload and publish in one call
gft links AbCdEf123                                      # see exactly what the share exposes
gft delete AbCdEf123 --yes                               # take it back down when done
```

Uploads are private unless you publish them: `--public` does the publish in the same call, and `gft public --private` reverses it. `gft links` prints the download URLs and the per-link selection limit, so you can see what a recipient gets before you send it. Expiry is a `set` attribute — `gft set AbCdEf123 --attribute ATTRIBUTE --value JSON` with `--delete-after-expiry` for the premium "delete after access expires" switch — and `gft lifecycle --folder-id AbCdEf123` audits what is expiring and extends keepalive windows.

## 4. Download a large share and resume it after a network drop

```bash
gft dl AbCdEf123 -o ./incoming --resume --segments 4 --resume-segments
```

`--resume` skips files already completed, and `--resume-segments` keeps a `.part.gftseg` bitmap so an interrupted multi-segment file continues where it stopped. `gft dl AbCdEf123 -o ./incoming --dry-run` shows the selection before anything is written.

## 5. Browse or mount remote content without downloading it first

```bash
gft serve AbCdEf123 --protocol webdav --port 8080
```

`gft serve` exposes the content as HTTP Range, WebDAV, or S3 over loopback; rclone (or the file manager's "Connect to Server") mounts that endpoint, so nothing is copied until a file is read. See [rclone and gofile-tool](rclone.md) for the `rclone mount` / `rclone serve` wiring and the token handling.

## 6. Encrypted archive of a directory, one deterministic file

```bash
export GFT_KEY="$(cat ~/.secrets/backup.key)"
gft archive-upload ./documents --folder-id AbCdEf123 --key-env GFT_KEY --dry-run
gft archive-upload ./documents --folder-id AbCdEf123 --key-env GFT_KEY
```

The directory becomes a deterministic `.tar.gz` (optionally wrapped in `GFTENC01`), so the same tree produces the same archive and deduplication stays effective. The passphrase is read from the environment variable you name, never from the command line.

## 7. Snapshot repository: keep history, restore any point

```bash
gft repo AbCdEf123 --repo-action init --key-env GFT_KEY
gft repo ./data --repo-action backup --folder-id AbCdEf123 --tag nightly --key-env GFT_KEY
gft repo AbCdEf123 --repo-action snapshots --key-env GFT_KEY
gft repo AbCdEf123 --repo-action restore --snapshot-id latest -o ./restored --key-env GFT_KEY
```

`repo` stores content-defined chunks, so a second snapshot uploads only the changed chunks. `--tag` labels the snapshot, and `restore` rebuilds one snapshot into an empty directory.

## 8. Let the OS run the schedule (systemd, launchd, or Windows Task Scheduler)

```bash
gft schedule-recipe sync-mirror --platform systemd --every 15m --folder-id AbCdEf123 --json
gft schedule-recipe queue-drain --platform systemd --every 10m --json
gft schedule-recipe doctor --platform launchd --at 03:00 --json
```

`schedule-recipe` renders a verified unit, timer, or scheduled task and prints it — it does not install anything, so you review the file before `systemctl --user enable --now`. Available recipes: `sync-mirror`, `queue-drain`, `doctor`, and the long-running `daemon`, which renders `Restart=always` on systemd and `KeepAlive` on launchd. `--platform windows` renders a `schtasks` command file.

## 9. Drain an offline queue at a capped rate

```bash
gft queue drain --queue-dir ./queue --workers 2 --jobs 2 --limit-rate 4194304
```

`queue drain` processes the journaled jobs in a directory: it survives a restart, keeps the queue's own order, and `--limit-rate` takes bytes per second (here 4 MiB/s) so a nightly drain does not saturate the line. `gft queue drain --queue-dir ./queue` with no jobs is a no-op, which makes it safe to schedule every few minutes.

## 10. Point an AI agent at the same account, read-only

```bash
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --allow-account
```

That starts the MCP server on stdio with six tools and **no** write capability: `gofile_plan_upload` and `gofile_job_status` are always on, and `--allow-network --allow-account` adds `gofile_info`, `gofile_quota`, `gofile_dedup`, and `gofile_search`. Destructive verbs (`delete`, `rename`, `move`, `public`) are not exposed over MCP at all. For the full 12-tool surface, the resource and prompt list, and the directory-publishing flags, read [the MCP guide](mcp.md).

## Also worth knowing

- Every command accepts `--json` for a versioned envelope, and `--lang vi` (or `GFT_LANG=vi`) localizes messages for every command that takes the global flag. The seven frontend commands (`check`, `queue`, `profile`, `skill`, `plugin`, `commands`, `examples`) name it as unsupported and exit `2` instead of ignoring it.
- `gft tui` is a dual-pane terminal explorer with a quota dashboard; `gft webui --root DIR` serves a read-only local web console for the journals in `DIR`.
- `gft doctor --local --fix-plan` is the first command to run when something looks wrong, and `gft support-bundle` collects the same facts into one file for a bug report.
