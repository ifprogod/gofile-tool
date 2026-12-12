"""Portable rejection policy, not proof of native Windows filesystem behavior.

Microsoft reserves the ISO-8859-1 superscript digits 1/2/3 in COM/LPT device names:
https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file#naming-conventions
"""

import pytest

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, safe_destination


@pytest.mark.parametrize("prefix", ["COM", "com", "CoM", "LPT", "lpt", "LpT"])
@pytest.mark.parametrize("digit", ["¹", "²", "³"])
@pytest.mark.parametrize("extension", ["", ".txt", ".tar.gz"])
def test_reserved_unicode_devices_are_rejected(prefix, digit, extension):
    with pytest.raises(GofileError) as exc:
        component(prefix + digit + extension)
    assert exc.value.code == "UNSAFE_PATH"


@pytest.mark.parametrize("device", ["COM¹", "COM²", "COM³", "LPT¹", "LPT²", "LPT³"])
@pytest.mark.parametrize("extension", ["", ".txt", ".tar.gz"])
@pytest.mark.parametrize("location", ["leaf", "parent", "legacy_parent"])
def test_remote_metadata_cannot_select_unicode_devices(tmp_path, device, extension, location):
    name = device + extension
    if location == "leaf":
        metadata = {"name": name}
    elif location == "parent":
        metadata = {"name": "safe.bin", "_parts": [name]}
    else:
        metadata = {"name": "safe.bin", "_path": name}
    with pytest.raises(GofileError) as exc:
        safe_destination(tmp_path, metadata)
    assert exc.value.code == "UNSAFE_PATH"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "name",
    ["report¹.txt", "COM¹-report.txt", "xCOM²", "LPT³-report", "COM10", "LPT0", "COM⁴", "LPT⁴"],
)
def test_non_device_unicode_and_digit_names_remain_usable(tmp_path, name):
    assert component(name) == name
    assert safe_destination(tmp_path, {"name": name}) == tmp_path / name
