import os

_PROXY_NAMES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
)


def test_pytest_removes_ambient_proxy_variables():
    assert all(name not in os.environ for name in _PROXY_NAMES)
