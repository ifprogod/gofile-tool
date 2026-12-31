"""Gateway serving and terminal UI handlers."""

import sys
from argparse import Namespace
from typing import Any, Optional

from .security import _env_secret

# Bounded mode answers a fixed number of requests and then exits. `ThreadingHTTPServer` handles
# every request in a daemon thread that `server_close()` does not wait for, so the process could
# exit while the last accepted request was still being answered and the client would see the
# connection close without a response. Non-daemon threads are joined by `server_close()`; the
# socket timeout keeps a client that connects without sending a request from holding the
# shutdown open indefinitely.
_BOUNDED_HANDLER_TIMEOUT = 30.0


def run_serve_command(client: Any, args: Namespace, password: Optional[str]) -> dict[str, Any]:
    """Serve owned content over HTTP, WebDAV, or S3 and return the bound endpoint."""
    from gofile_tool import GofileError
    from gofile_tool.gateways import (
        create_http_gateway,
        create_s3_gateway,
        create_webdav_gateway,
    )

    proto = getattr(args, "protocol", "http")
    host = getattr(args, "bind_host", "127.0.0.1")
    port = int(getattr(args, "port", 8080))
    auth_secret = _env_secret(getattr(args, "gateway_auth_env", None), "--gateway-auth-env")
    passphrase = _env_secret(getattr(args, "key_env", None), "--key-env")
    priv_key = _env_secret(getattr(args, "identity_key_env", None), "--identity-key-env")

    if proto == "http":
        srv = create_http_gateway(
            client,
            args.target,
            host=host,
            port=port,
            password=password,
            passphrase=passphrase,
            private_key=priv_key,
            auth_secret=auth_secret,
        )
    elif proto == "webdav":
        srv = create_webdav_gateway(
            client,
            args.target,
            host=host,
            port=port,
            auth_secret=auth_secret,
        )
    else:
        access_key = auth_secret
        secret_key: Optional[str] = None
        if auth_secret and ":" in auth_secret:
            access_key, _, secret_key = auth_secret.partition(":")
        srv = create_s3_gateway(
            client,
            args.target,
            bucket_name=getattr(args, "bucket", "gofile"),
            host=host,
            port=port,
            access_key=access_key,
            secret_key=secret_key or None,
        )
    if getattr(args, "bind_test", False):
        # `--bind-test` is the readable spelling of `--serve-requests -1`; the gateway is already
        # listening, so the branch below closes it after reporting the endpoint.
        args.serve_requests = -1
    raw_host = srv.server_address[0]
    bound_host = raw_host.decode("ascii") if isinstance(raw_host, bytes) else str(raw_host)
    bound_port = int(srv.server_address[1])
    endpoint = f"http://{bound_host}:{bound_port}"
    if getattr(args, "mount", None) is not None:
        if int(getattr(args, "serve_requests", 0)) != 0:
            raise GofileError("INVALID_INPUT", "--mount cannot be combined with --serve-requests")
        try:
            return run_mount(srv, args, endpoint, proto)
        finally:
            srv.server_close()
    handler: Any = None
    previous_timeout: Any = None
    try:
        max_req = int(getattr(args, "serve_requests", 0))
        if max_req < 0:
            return {"ok": True, "protocol": proto, "endpoint": endpoint, "dry_run": True}
        if max_req > 0:
            handler = srv.RequestHandlerClass
            previous_timeout = handler.timeout
            srv.daemon_threads = False
            srv.block_on_close = True
            handler.timeout = _BOUNDED_HANDLER_TIMEOUT
            for _ in range(max_req):
                srv.handle_request()
            return {
                "ok": True,
                "protocol": proto,
                "endpoint": endpoint,
                "served_requests": max_req,
            }
        srv.serve_forever()
        return {"ok": True, "protocol": proto, "endpoint": endpoint}
    finally:
        srv.server_close()
        if handler is not None:
            # Restored only after the listener closed and joined the bounded run's handlers.
            handler.timeout = previous_timeout


def _mount_point(value: str) -> str:
    """Validate the operator's mount directory: absolute, existing, and not a symlink."""
    from pathlib import Path

    from gofile_tool import GofileError

    path = Path(value).expanduser()
    if not path.is_absolute():
        raise GofileError("INVALID_INPUT", "Mount directory must be an absolute path")
    if path.is_symlink() or not path.is_dir():
        raise GofileError("UNSAFE_PATH", "Mount directory must be an existing real directory")
    return str(path)


def _mount_command(gateway_url: str, mount_point: str, extra: list[str]) -> list[str]:
    """Build the rclone argv that mounts the local gateway on `mount_point`."""
    argv = [
        "rclone",
        "mount",
        ":webdav:",
        mount_point,
        "--webdav-url",
        gateway_url,
        "--vfs-cache-mode",
        "writes",
    ]
    return [*argv, *extra]


def run_mount(srv: Any, args: Namespace, endpoint: str, proto: str) -> dict[str, Any]:
    """Serve in a background thread and mount that gateway with rclone in the foreground.

    Gofile exposes signed, expiring download links and no rename or random write, so a native
    FUSE driver would have to fake POSIX semantics. rclone already solves that problem and
    ships a WebDAV client, so this is a supported mount path rather than a new filesystem.
    """
    import shutil
    import subprocess  # nosec B404  # rclone is the mount implementation
    import threading

    from gofile_tool import GofileError

    if proto != "webdav":
        raise GofileError("INVALID_INPUT", "--mount requires --protocol webdav")
    mount_point = _mount_point(str(args.mount))
    rclone = shutil.which("rclone")
    argv = _mount_command(
        f"{endpoint}/", mount_point, list(getattr(args, "rclone_arg", None) or [])
    )
    if getattr(args, "dry_run", False):
        # The plan is the contract: the same argv runs when the operator drops --dry-run, so a
        # reader without rclone installed can still see what it would run. `rclone_path` says
        # whether this machine could run it.
        return {
            "ok": True,
            "dry_run": True,
            "mount": mount_point,
            "rclone": argv,
            "rclone_path": rclone,
        }
    if rclone is None:
        raise GofileError(
            "MOUNT_UNAVAILABLE",
            "rclone is required for --mount; install rclone or use `gft serve` and mount the endpoint",
        )
    worker = threading.Thread(target=srv.serve_forever, name="gft-serve-mount", daemon=True)
    worker.start()
    try:
        completed = subprocess.run(argv, check=False)  # nosec B603  # fixed rclone argv, no shell
    finally:
        srv.shutdown()
        worker.join(timeout=5)
    return {
        "ok": completed.returncode == 0,
        "dry_run": False,
        "protocol": proto,
        "endpoint": endpoint,
        "mount": mount_point,
        "rclone_exit": completed.returncode,
    }


def run_tui_command(client: Any, args: Namespace, password: Optional[str]) -> dict[str, Any]:
    """Render the terminal UI snapshot, or run it interactively on a TTY."""
    from gofile_tool.cli.tui import (
        collect_tui_snapshot,
        render_tui_snapshot,
        run_interactive_tui,
    )

    if args.json or getattr(args, "once", False) or not sys.stdin.isatty():
        snap = collect_tui_snapshot(
            client,
            local_dir=args.out,
            remote_target=args.target,
            password=password,
        )
        if not args.json and getattr(args, "format", "auto") != "json":
            snap["rendered"] = render_tui_snapshot(snap, no_color=bool(args.no_color))
        return snap
    return run_interactive_tui(
        client,
        local_dir=args.out,
        remote_target=args.target,
        password=password,
        no_color=bool(args.no_color),
    )
