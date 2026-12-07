"""File-backed Gofile double for the real `git lfs` custom-transfer integration test.

`git lfs push` / `git lfs pull` start the transfer agent as a separate process, so the
double keeps its state on disk: `state.json` holds folders and file metadata, and
`blobs/<file id>` holds the payloads. Only the surface used by
`gofile_tool.integrations.git_lfs.run_git_lfs_agent` is implemented.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Iterator, Optional, Union


class _Response:
    def __init__(self, status: int, body: bytes) -> None:
        self.status_code = status
        self._body = body

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def iter_content(self, chunk_size: int = 1 << 20) -> Iterator[bytes]:
        for offset in range(0, len(self._body), chunk_size):
            yield self._body[offset : offset + chunk_size]


class _Session:
    def __init__(self, client: "FileBackedGofile") -> None:
        self._client = client

    def __enter__(self) -> "_Session":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def get(self, url: str, headers: Optional[dict[str, str]] = None, **kw: Any) -> _Response:
        body = self._client.blob_for_url(url)
        return _Response(200 if body is not None else 404, body or b"")


class FileBackedGofile:
    """Minimal persistent Gofile service double (`info`, `manage`, `upload`, `session`)."""

    token = "tok-lfs"
    deadline = 600.0

    def __init__(self, root: Union[str, os.PathLike[str]], root_folder_id: str) -> None:
        self.root = Path(root)
        (self.root / "blobs").mkdir(parents=True, exist_ok=True)
        self.state_path = self.root / "state.json"
        self.folders: dict[str, dict[str, Any]] = {}
        self.files: dict[str, dict[str, Any]] = {}
        if self.state_path.is_file():
            saved = json.loads(self.state_path.read_text(encoding="utf-8"))
            self.folders = dict(saved["folders"])
            self.files = dict(saved["files"])
        self._seq = len(self.files)
        if root_folder_id not in self.folders:
            self.folders[root_folder_id] = {
                "id": root_folder_id,
                "name": root_folder_id,
                "children": {},
            }
            self._save()

    def _save(self) -> None:
        temporary = self.state_path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps({"folders": self.folders, "files": self.files}), encoding="utf-8"
        )
        os.replace(temporary, self.state_path)

    def require_owner(self) -> None:
        return None

    def remaining(self, end: float) -> float:
        return max(0.1, end - time.monotonic())

    def close(self) -> None:
        return None

    def manage(self, action: str, target: Optional[str] = None, **kw: Any) -> dict[str, Any]:
        if action != "mkdir":
            raise ValueError(f"unsupported management action: {action}")
        folder_id = f"dir{len(self.folders) + 1}"
        name = str(kw["value"])
        self.folders[folder_id] = {"id": folder_id, "name": name, "children": {}}
        self.folders[str(target)]["children"][folder_id] = {
            "id": folder_id,
            "name": name,
            "type": "folder",
        }
        self._save()
        return {"status": "ok", "data": {"id": folder_id}}

    def info(self, code: str, page: int = 1, page_size: int = 1000, **kw: Any) -> dict[str, Any]:
        folder = self.folders.get(code)
        if folder is None:
            raise ValueError(f"unknown folder: {code}")
        children = dict(folder["children"])
        offset = (page - 1) * page_size
        window = dict(list(children.items())[offset : offset + page_size])
        return {
            "data": {"id": code, "name": folder["name"], "type": "folder", "children": window},
            "metadata": {"hasNextPage": offset + page_size < len(children)},
        }

    def upload(
        self,
        path: Union[str, os.PathLike[str]],
        folder_id: Optional[str] = None,
        public: bool = False,
        **kw: Any,
    ) -> dict[str, Any]:
        source = Path(path)
        data = source.read_bytes()
        self._seq += 1
        file_id = f"file{self._seq}"
        (self.root / "blobs" / file_id).write_bytes(data)
        url = f"https://store1.gofile.io/download/{file_id}/{source.name}"
        entry = {
            "id": file_id,
            "name": source.name,
            "type": "file",
            "size": len(data),
            "md5": hashlib.md5(data, usedforsecurity=False).hexdigest(),
            "link": url,
        }
        self.files[file_id] = entry
        self.folders[str(folder_id)]["children"][file_id] = entry
        self._save()
        return {"ok": True, "file_id": file_id, "folder_id": folder_id}

    def session(self) -> _Session:
        return _Session(self)

    def blob_for_url(self, url: str) -> Optional[bytes]:
        for entry in self.files.values():
            if entry["link"] == url:
                return (self.root / "blobs" / str(entry["id"])).read_bytes()
        return None


def main(argv: list[str]) -> int:
    """Run the Git LFS custom transfer agent against the file-backed double."""
    from gofile_tool.integrations.git_lfs import run_git_lfs_agent

    folder_id = argv[0]
    state = os.environ["GFT_LFS_STATE"]
    run_git_lfs_agent(lambda: FileBackedGofile(state, folder_id), folder_id, sys.stdin, sys.stdout)
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised as a subprocess
    sys.exit(main(sys.argv[1:]))
