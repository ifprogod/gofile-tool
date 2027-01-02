# rclone and gofile-tool

Two tools, two directions — pick the one that matches your workflow:

| Direction | Use when |
| --- | --- |
| rclone's official Gofile backend | You live in rclone and want Gofile as one more remote (copy, sync, mount) |
| `gft serve` as an rclone WebDAV / S3 endpoint | You want to sync Gofile content with other rclone services without downloading it first |
| `gft serve --mount DIR` | You just want the content to appear as a local directory and can install `rclone` |

## 1. rclone's official Gofile backend

rclone `>= 1.76.1` ships an official `gofile` backend that needs exactly one thing from gofile-tool: your account token.

```bash
# Export the same account token gft uses (or create a guest account):
gft login --export-token ./account.token      # existing account
gft guest --export-token ./guest.token        # fresh guest account

# Register it once with rclone:
rclone config
#   New remote -> name: gofile -> type: gofile
#   access_token -> paste the contents of account.token

# Then Gofile behaves like any rclone remote:
rclone lsf gofile:
rclone copy gofile:MyFolder ./local --transfers 8
rclone mount gofile: /mnt/gofile --daemon
rclone sync ./local gofile:MyFolder --dry-run   # preview first
```

- The backend hashes with MD5 (rclone `>= 1.76.1`); run `rclone backend help gofile` for every config key.
- Gofile account tokens rotate: when rclone starts failing with auth errors, re-export the token (`gft login --export-token`) and update the remote. See [website token rotation](gofile-token-rotation.md).
- For two-way mirrors with conflict handling, `rclone bisync gofile: ./local` runs on the same remote — read the bisync caveats first.

## 2. `gft serve` as an rclone WebDAV / S3 endpoint

`gft serve` exposes Gofile content — and writes back through it — as a local gateway. rclone consumes that gateway as a WebDAV or S3 remote, which is the shortest path between Gofile and any of rclone's other backends:

```bash
# Terminal A - gateway over the Gofile content (read and write):
gft serve CONTENT_ID --protocol webdav --port 8080 --auth-mode quickjs

# Terminal B - point rclone at the gateway:
rclone config
#   New remote -> name: gfile-dav -> type: webdav
#   url -> http://127.0.0.1:8080 -> vendor -> Other

# Gofile -> another service:
rclone sync gfile-dav: s3:my-bucket/backup --dry-run

# Another service -> Gofile (PUT uploads through the gateway):
rclone copy ./local gfile-dav:
```

- `--protocol s3` serves an S3-compatible endpoint instead (`--bucket` names the bucket; pass `ACCESS_KEY:SECRET_KEY` through `--gateway-auth-env`).
- The gateway binds `127.0.0.1` by default. When you expose it beyond localhost, set `--gateway-auth-env` (Bearer/Basic or `ACCESS_KEY:SECRET_KEY`) — never run an open gateway on a public interface.
- The gateway is a local process, not a daemon: keep it running for the duration of the rclone job.
- `--auth-mode quickjs|browser|api` controls how the gateway itself authenticates to Gofile; see the [troubleshooting guide](troubleshooting.md), section 3.

- Not sure rclone is installed? `gft doctor --local --json` reports an `RCLONE` check: `ok` when `rclone` is on `PATH`, `warning` with the install link when it is not. It only looks the binary up, it never runs it, and it reports presence rather than the resolved path so the report stays safe to paste into an issue. `gft doctor --local --fix-plan` then lists the install commands.

## 3. `gft serve --mount`: one command when you just want a directory

`0.2.8` added `--mount DIR` to `gft serve`: it starts the WebDAV gateway, mounts it with rclone, and stays in the
foreground until rclone exits — the two-terminal setup of §2 in a single command.

```bash
# Mount owned content at /mnt/gofile, then use it like any directory:
gft serve CONTENT_ID --protocol webdav --mount /mnt/gofile --token-file ./acc1.token --auth-mode quickjs

# See exactly which rclone command would run, without mounting anything:
gft serve CONTENT_ID --protocol webdav --mount /mnt/gofile --dry-run --json

# Pass rclone flags through (repeatable):
gft serve CONTENT_ID --protocol webdav --mount /mnt/gofile \
  --rclone-arg=--dir-cache-time=30s --rclone-arg=--vfs-cache-max-size=2G
```

The argv it runs is fixed and checkable:

```text
rclone mount :webdav: /mnt/gofile --webdav-url http://127.0.0.1:<port>/ --vfs-cache-mode writes [--rclone-arg …]
```

| Situation | What happens |
| --- | --- |
| `rclone` is not installed | `MOUNT_UNAVAILABLE` before anything is mounted; `--dry-run` still prints the argv and reports `rclone_path: null` |
| `--protocol http` or `s3`, a relative directory, or `--serve-requests` | `INVALID_INPUT` |
| the directory is a symlink or does not exist | `UNSAFE_PATH` |
| rclone exits | the gateway shuts down, and the envelope reports `rclone_exit` (non-zero is `ok: false`) |

- Why this is a wrapper and not a filesystem of its own: Gofile hands out signed, expiring download links and has
  no rename or random write, so a POSIX filesystem would have to fake semantics that rclone's VFS layer already
  models honestly. The mount inherits rclone's caching rules — reads are range requests, writes go through
  `--vfs-cache-mode writes`.
- `--mount` needs `--protocol webdav`; use §2 (`--protocol s3`) when you specifically want an S3 endpoint.
- Verified in this repository: the refusal codes and the dry-run argv are covered by tests
  (`tests/unit/cli/test_command_handlers.py`), and the mount path is exercised against a fake rclone. A real
  rclone mount in CI is still open — tracked in issue #206.

Pick the official backend (direction 1) for day-to-day file access; pick `gft serve` (direction 2) when you need rclone's sync engine against other cloud services; pick `--mount` (direction 3) when you want the content to look like a local directory without writing `rclone config` yourself.
