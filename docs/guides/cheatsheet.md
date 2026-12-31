# One-page command cheat sheet: the 10 commands you use every day

Ten copy-paste lines for the everyday workflows; full explanations live in the
[quickstart](quickstart.md) and the [CLI reference](../reference/cli.md).

## 1. Install

```bash
pipx install 'gofile-tool[quickjs,crypto,mcp]'
```

Isolated install with every commonly used extra; run `gft doctor` afterwards to check the local setup.

## 2. Upload

```bash
gft upload ./report.pdf --public --json
```

Send one file and read the content id from the JSON `data.id` field.

## 3. Download

```bash
gft download CONTENT_ID -o ./downloads --json
```

Fetch a link back to disk with size and hash verification.

## 4. Info

```bash
gft info CONTENT_ID
```

Metadata for one link; use `gft tree CONTENT_ID` to walk its children instead.

## 5. Sync

```bash
gft sync ./local-folder --folder-id FOLDER_ID
```

Incrementally push local changes to a folder by MD5/size diff.

## 6. Queue

```bash
gft queue add CONTENT_ID --queue-dir ./gft-queue
```

Enqueue a durable download; drain it later with `gft queue drain --queue-dir ./gft-queue`.

## 7. Check

```bash
gft check ./links.txt -x --budget 2GiB --json
```

Verify a list of links under a byte budget; payloads are not retained.

## 8. Profile

```bash
gft profile init
```

Create the local JSON profile that flags can override per run.

## 9. Skill

```bash
gft skill install
```

Install the official bundled Agent Skill for Claude, Cursor and friends.

## 10. Doctor

```bash
gft doctor
gft doctor --local --json
```

Inspect local configuration, browser readiness and fixed network endpoints. `--local` runs only the six offline checks (`PLATFORM_SUPPORT`, `OUTPUT_DIRECTORY`, `PROXY_CONFIGURATION`, `BROWSER_SANDBOX`, `TOKEN_PROVIDER`, `RCLONE`), creates no network client and reads no credential.

*Not on this page:* `gft serve` — the HTTP 206 / WebDAV / S3 gateways, including `--mount DIR` to expose content as a local directory — see the [rclone bridge](rclone.md) and [CLI workflows](cli-workflows.md).

