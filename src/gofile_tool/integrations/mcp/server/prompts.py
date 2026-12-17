"""MCP prompts: reusable workflow templates for hosts (no data access).

Prompts are static procedure text an MCP host can offer as one-click starting
points. They read nothing and mutate nothing, so they register for every server
regardless of network or resource grants.
"""

from .context import _ServerContext

_PRE_UPLOAD_CHECKLIST = """\
Pre-upload checklist for gofile-tool (gft):

1. Plan first: run `gft upload <path> --recursive --dry-run --json` and read
   `total`, `total_bytes`, and the per-file list. Fix surprises (extra files,
   huge sizes) with --include/--exclude/--max-size.
2. Constrain the destination: pass --folder-id FOLDER_ID for owned content;
   the default guest destination is fine for throwaway uploads.
3. Pick visibility deliberately: default private; --public publishes the file
   and its parent.
4. Large or repeated jobs: add --idempotency-key (or omit KEY for an
   auto-derived one) so a retry replays the stored result instead of uploading
   twice, and keep --job-dir for resume after a crash.
5. Verify what you sent: --verify-sample PCT re-downloads a seeded sample and
   fails the run on hash mismatch.
6. Rate comfort: --limit-rate 5M caps throughput; --stream-json emits JSONL
   progress for automation.
7. Read the envelope: `ok`, `data.files[]`, `warnings[]`, and the trailing
   `suggestion` field explain anything that failed.
"""

_DIAGNOSE_FAILURE = """\
Diagnose a gofile-tool failure:

1. Read the envelope: `error.code` is the stable contract (never parse the
   message). Exit code: 2 usage, 3 auth/not-found, 4 network/rate/deadline,
   5 integrity/partial, 6 other filesystem/internal.
2. `AUTH_REQUIRED`/`ACCESS_DENIED`: check GOFILE_TOKEN or --token-file; owner
   operations need an owner token; 401 does not confirm whether a content ID
   exists.
3. `RATE_LIMIT`/`NETWORK_ERROR`/`DEADLINE`: retry with --retries N and a
   larger --deadline; check --proxy. Ambiguous mutations are never replayed
   automatically.
4. `INTEGRITY_ERROR`: re-run `gft verify FILE --sha256 ...`; for uploads add
   --verify-sample. Do not trust a partial download.
5. `PARTIAL_FAILURE`: inspect `data.files[]` for the per-file `error.code`;
   failed entries keep their resume state under --job-dir.
6. `POLICY_DENIED`: the local gft.policy.toml refused the command; edit the
   policy or set GFT_POLICY_BYPASS=1 (audited).
7. Still stuck: re-run with --json and attach the full envelope.
"""

_SAFE_DELETE = """\
Safe deletion workflow for gofile-tool:

1. Never delete from memory of a listing: run `gft info CONTENT_ID --json`
   (or `gft tree`) immediately before deleting and confirm names/sizes.
2. Deletion requires --yes explicitly; there is no interactive prompt in
   automation. If you were not asked to delete, stop.
3. Prefer the recycle path: `gft delete` moves content to the recycle bin;
   `gft restore` recovers it. `empty-recycle` is irreversible — treat it as
   permanent destruction and require a human decision.
4. Check blast radius: delete only the exact IDs from the listing; comma-
   separated IDs are all removed in one call.
5. Policy guardrail: with `deny = ["delete", "empty-recycle"]` in
   gft.policy.toml these commands are refused unless GFT_POLICY_BYPASS=1.
6. After the run, read the envelope: `ok: true` per ID confirms removal;
   `PARTIAL_FAILURE` means some IDs remain.
"""

_SAFE_DELETE_PROMPT_ARGS = """\
Parameters you may supply: a content ID to inspect before deletion, or leave
empty for the general checklist above.
"""


def register_prompts(ctx: _ServerContext) -> None:
    """Register the static workflow prompts on `ctx.server`."""

    @ctx.server.prompt(
        name="pre-upload-checklist",
        description="Step-by-step plan-before-upload checklist for gft upload",
    )
    def pre_upload_checklist() -> str:
        """Return the pre-upload planning checklist."""
        return _PRE_UPLOAD_CHECKLIST

    @ctx.server.prompt(
        name="diagnose-failure",
        description="How to read a gft error envelope and pick the next action",
    )
    def diagnose_failure() -> str:
        """Return the failure-diagnosis procedure."""
        return _DIAGNOSE_FAILURE

    @ctx.server.prompt(
        name="safe-delete",
        description="Guardrailed deletion workflow for gft delete / empty-recycle",
    )
    def safe_delete() -> str:
        """Return the safe-deletion workflow."""
        return _SAFE_DELETE + _SAFE_DELETE_PROMPT_ARGS
