"""Content visibility: `set-public` can make content private again; `public` policy."""

from __future__ import annotations

from typing import Any

import pytest

from gofile_tool.api.contents import ContentMixin
from gofile_tool.cli import commands as commands_mod
from gofile_tool.cli.command_help import (
    command_help_text,
    semantic_option_dests,
)
from gofile_tool.cli.option_policy import reject_unused_options
from gofile_tool.cli.parser import build_parser
from gofile_tool.errors import GofileError

CONTENT_ID = "11111111-2222-3333-4444-555555555555"


class _Owner:
    token = "tok"
    deadline = 30.0

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, Any]] = []
        self.public_calls: list[tuple[Any, Any, Any, bool]] = []

    def require_owner(self) -> None:
        return None

    def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        self.requests.append((method, path, kwargs.get("json")))
        return {"status": "ok"}

    def set_public(
        self,
        content_id: Any = None,
        code: Any = None,
        parent_id: Any = None,
        *,
        public: bool = True,
    ) -> bool:
        self.public_calls.append((content_id, code, parent_id, public))
        return public


def test_set_public_can_make_content_private_again() -> None:
    owner = _Owner()
    assert ContentMixin.set_public(owner, CONTENT_ID) is True
    assert ContentMixin.set_public(owner, CONTENT_ID, public=False) is False
    assert ContentMixin.set_public(owner, parent_id=CONTENT_ID, public=False) is False
    assert owner.requests == [
        (
            "PUT",
            f"/contents/{CONTENT_ID}/update",
            {"attribute": "public", "attributeValue": True, "recursive": True},
        ),
        (
            "PUT",
            f"/contents/{CONTENT_ID}/update",
            {"attribute": "public", "attributeValue": False, "recursive": True},
        ),
        (
            "PUT",
            f"/contents/{CONTENT_ID}/update",
            {"attribute": "public", "attributeValue": False, "recursive": True},
        ),
    ]
    with pytest.raises(GofileError) as bad:
        ContentMixin.set_public(owner, CONTENT_ID, public="false")  # type: ignore[arg-type]
    assert bad.value.code == "INVALID_INPUT"


def test_public_command_supports_private_and_is_allowed_by_the_policy() -> None:
    parser = build_parser()
    args = parser.parse_args(["public", CONTENT_ID, "--private"])
    assert args.private is True
    owner = _Owner()
    assert commands_mod.execute(owner, args, None, {}) == {"public": False}
    assert owner.public_calls == [(None, CONTENT_ID, None, False)]

    args = parser.parse_args(["public", CONTENT_ID])
    assert commands_mod.execute(owner, args, None, {}) == {"public": True}
    assert owner.public_calls[-1] == (None, CONTENT_ID, None, True)

    reject_unused_options(parser, ["public", CONTENT_ID, "--private"], "public")
    assert "private" in semantic_option_dests("public")
    assert "--private" in command_help_text("public")
    with pytest.raises(GofileError):
        reject_unused_options(parser, ["tree", CONTENT_ID, "--private"], "tree")
