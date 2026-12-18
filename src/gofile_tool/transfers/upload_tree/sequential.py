"""Sequential (`workers=1`) directory upload executor."""

from typing import cast

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import normalize_code

from .common import _JobRun
from .ledger import _checkpoint, _create_folder_remote


def run_sequential(run: _JobRun) -> None:
    """Create every missing folder, then upload every pending file, one mutation at a time."""
    client, root, end, plan, state = run.client, run.root, run.end, run.plan, run.state
    for directory in plan["directories"]:
        if directory in state["directories"]:
            continue
        parent, _, name = directory.rpartition("/")
        state["inflight"] = {"kind": "mkdir", "path": directory}
        _checkpoint(run.journal, state)
        folder_id = _create_folder_remote(client, state["directories"][parent], name, end)
        state["directories"][directory] = folder_id
        state["inflight"] = None
        _checkpoint(run.journal, state, dir_done=(directory, folder_id))
    for item in plan["files"]:
        path = item["path"]
        record = state["files"][path]
        if record["state"] == "done":
            run.results.append({"file": path, "ok": True, "skipped": True, "file_id": record["id"]})
            if run.on_event:
                run.on_event(
                    {
                        "event": "file_done",
                        "file": path,
                        "ok": True,
                        "skipped": True,
                        "file_id": record["id"],
                    }
                )
            continue
        state["inflight"] = {"kind": "upload", "path": path}
        _checkpoint(run.journal, state)
        parent = path.rpartition("/")[0]
        result = client.upload(
            root / path,
            folder_id=normalize_code(state["directories"][parent]),
            _end=end,
            expected=cast(dict[str, int], dict(item["source_identity"], size=item["size"])),
        )
        if not result.get("verified_remote") or result.get("sha256") != record["sha256"]:
            raise GofileError(
                "INTEGRITY_ERROR", "Remote upload not verified; reconciliation required"
            )
        fid = normalize_code(result["file_id"])
        record.update(state="done", id=fid)
        state["inflight"] = None
        _checkpoint(run.journal, state, file_done=(path, fid))
        run.results.append(dict(result, file=path))
        if run.on_event:
            run.on_event(
                {
                    "event": "file_done",
                    "file": path,
                    "ok": True,
                    "skipped": False,
                    "file_id": fid,
                    "size": result.get("size"),
                    "sha256": result.get("sha256"),
                }
            )
