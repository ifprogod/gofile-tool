"""Transport connection pool: lease and close."""

from gofile_tool import Gofile


def test_persistent_connection_pool_lease_and_close() -> None:
    with Gofile(token="tok", auth_mode="api") as g:
        with g.session() as s1:
            raw1 = s1
        with g.session() as s2:
            raw2 = s2
        assert raw1 is raw2
    assert g._pooled_session is None
