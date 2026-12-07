"""Reject the whole public mutation before sending its first request."""

from unittest.mock import Mock

import pytest

from gofile_tool import Gofile, GofileError


def test_public_invalid_content_does_not_publish_parent():
    client = Gofile(token="fixture-owner", auth_mode="api")
    client.request = Mock()
    with pytest.raises(GofileError, match="Invalid content code"):
        client.set_public(content_id="../invalid", parent_id="parent")
    client.request.assert_not_called()
