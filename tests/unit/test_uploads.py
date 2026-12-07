from tests.support.http import Response, network


def test_upload_streaming_and_no_none_link(tmp_path, monkeypatch, g):
    f = tmp_path / "source"
    f.write_bytes(b"abc")
    s = network(monkeypatch, g, [])
    s.post.return_value = Response(
        payload={"status": "ok", "data": {"id": "abc", "size": 3, "name": "source"}}
    )
    out = g.upload(str(f))
    from requests_toolbelt.multipart.encoder import MultipartEncoder

    assert isinstance(s.post.call_args.kwargs["data"], MultipartEncoder)
    assert "link" not in out and out["public"] is None
