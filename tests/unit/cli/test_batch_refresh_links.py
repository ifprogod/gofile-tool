"""`gft batch --refresh-links` forwards the flag to the client."""

from argparse import Namespace

from gofile_tool.cli.extended_commands import _download_batch


def test_batch_download_forwards_refresh_links(tmp_path):
    """F008: gft batch --refresh-links passes refresh_links through to client.download."""
    list_file = tmp_path / "targets.txt"
    list_file.write_text("AbCdEf\n", encoding="utf-8")
    captured = {}

    class StubClient:
        def walk(self, code, *, password):
            return []

        def download(self, code, outdir, **kwargs):
            captured["code"] = code
            captured["outdir"] = outdir
            captured.update(kwargs)
            return [{"file": "x.bin", "ok": True}]

        def manage(self, *a, **kw):
            return {}

    args = Namespace(
        target=str(list_file),
        out=str(tmp_path / "dl"),
        workers=2,
        no_verify=False,
        dry_run=False,
        refresh_links=True,
        include=None,
        exclude=None,
        min_size=0,
        max_size=None,
        max_files=100,
    )
    res = _download_batch(StubClient(), args, password=None)
    assert res["failed"] == 0
    assert captured["refresh_links"] is True
