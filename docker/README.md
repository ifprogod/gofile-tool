# Running `gofile-tool` in Docker (`0.2.8`)

The repository `Dockerfile` runs as unprivileged user `10001:10001` (`WORKDIR /downloads`) and pins its base `python:3.13-slim@sha256:...` digest and build dependencies via `constraints/quality-py313-linux.txt`.

## 0. Published Image (GHCR)

Every version tag publishes this `Dockerfile` to `ghcr.io/ifprogod/gofile-tool` by `.github/workflows/docker-publish.yml`, which builds from the tag commit, checks the tag against `pyproject.toml`, and runs the image offline as a smoke test before pushing `:<tag>` and `:latest`. Pull instead of building when you just need the tool:

```bash
docker pull ghcr.io/ifprogod/gofile-tool:v0.2.8
docker run --rm --network none ghcr.io/ifprogod/gofile-tool:v0.2.8 --version
```

A `workflow_dispatch` run builds and verifies the image but never pushes it, and no registry secret is stored: the job logs in with the workflow token and uses raw `docker` commands, so no third-party action ever sees the credential.

## 1. Recommended Mode in Containers: `--auth-mode quickjs` (`0.2.8`)

When building custom container images with `pip install 'gofile-tool[quickjs,crypto,mcp]'`, `--auth-mode quickjs` (or `--auth-mode auto`) evaluates Gofile's `wt.obf.js` inside an embedded `64 MiB` QuickJS sandbox (about 80 ms per token once the script is downloaded; the first call in a process is about 210 ms including the download). It requires **zero** Chromium binaries, **zero** X11/GTK shared libraries, **zero** `/dev/shm` expansion, and works under **standard Docker default seccomp** with `--read-only` root filesystems.

## 2. Optional Chromium Sandbox Profile (`--auth-mode browser`)

When using `--auth-mode browser` inside Docker, some Linux hosts block the user namespaces required by Chromium's sandbox under Docker's default seccomp policy, returning `WEBSITE_TOKEN_UNAVAILABLE`.

The optional profile `docker/seccomp-chromium.json` is derived from Docker/Moby `v26.1.5` (`Apache-2.0`, upstream SHA-256 `9c1025c88ccaa517b648da571961838744ea2137f176bfe6a48b21294cae9c76`):
- Adds 3 rules allowing `clone` for user/PID/network namespaces while still filtering mount, UTS, IPC, and cgroup namespace flags; allows `unshare` only for the user namespace; retains `SCMP_ACT_ERRNO` default-deny, capability-gated `setns`, and `clone3` `ENOSYS` fallback (`tests/security/test_docker_seccomp.py`).
- Review this syscall expansion against your threat model before opting in. Never use `--privileged`, `CAP_SYS_ADMIN`, or `--browser-no-sandbox` as a shortcut.

```bash
docker build -t gft-local .
# Offline smoke checks (no network):
docker run --rm --network none --read-only --tmpfs /tmp gft-local --version
docker run --rm --network none --read-only --tmpfs /tmp gft-local doctor --local --json

# Browser-mode check with explicit seccomp profile:
docker run --rm --init --security-opt no-new-privileges \
  --security-opt seccomp=docker/seccomp-chromium.json \
  --shm-size 256m gft-local doctor --json
```

## 3. Mounts, Locks, Credentials & Healthcheck

- Mount a dedicated writable output directory owned by UID `10001` (`chmod 0700`, never `0777`).
- Mount `--tmpfs /tmp` so runtime POSIX locks (`/tmp/gft-locks-10001`) remain fast and ephemeral.
- Mount private token/pool files read-only (`0400`/`0600` owned by `10001`) or inject `GOFILE_TOKEN` via your container orchestrator's secret store — never bake secrets into image layers or `CMD` arguments.
- `HEALTHCHECK` runs `gft --version` offline every 60s; see [releasing](../docs/development/releasing.md) for image digest and provenance practices.
