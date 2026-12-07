"""Property-based fuzzing: 1,000+ deterministic generated examples per run."""

import string
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from gofile_tool.errors import GofileError
from gofile_tool.filesystem.paths import component, normalize_code, safe_destination


@settings(max_examples=400, derandomize=True)
@given(st.text(min_size=0, max_size=300))
def test_name_either_rejected_or_single_safe_component(name):
    try:
        accepted = component(name)
    except GofileError:
        return
    assert accepted == name
    assert not any(c in name for c in "/\\:")
    assert name not in (".", "..")
    assert len(name.encode("utf-8")) <= 255


@settings(max_examples=400, derandomize=True)
@given(st.text(alphabet=string.ascii_letters + string.digits + "-", min_size=1, max_size=128))
def test_code_url_round_trip(code):
    assert normalize_code(code) == code
    assert normalize_code("https://gofile.io/d/" + code) == code


@settings(max_examples=300, derandomize=True)
@given(
    st.lists(
        st.text(alphabet=string.ascii_letters + string.digits, min_size=1, max_size=20), max_size=8
    )
)
def test_valid_paths_stay_under_root(parts):
    root = Path.cwd() / "property-test-root"
    path = safe_destination(root, {"name": "fixture", "_parts": ["p_" + p for p in parts]})
    assert (
        path.is_relative_to(root.resolve())
        if hasattr(path, "is_relative_to")
        else str(path).startswith(str(root.resolve()))
    )


@settings(max_examples=250, derandomize=True)
@given(st.binary(max_size=2048))
def test_gftenc03_arbitrary_input_fails_closed(data):
    import io

    from gofile_tool.transfers import envelope

    try:
        envelope.decrypt_stream(
            io.BytesIO(data), io.BytesIO(), passphrase="pw", private_key="11" * 32
        )
    except GofileError:
        return


@settings(max_examples=250, derandomize=True)
@given(st.binary(max_size=1024), st.binary(max_size=64))
def test_gftenc03_malformed_json_header_fails_closed(header, tail):
    import io
    import struct

    from gofile_tool.transfers import envelope

    stream = envelope.MAGIC_V3 + struct.pack(">I", len(header)) + header + tail
    try:
        envelope.decrypt_stream(
            io.BytesIO(stream), io.BytesIO(), passphrase="pw", private_key="11" * 32
        )
    except GofileError:
        return
