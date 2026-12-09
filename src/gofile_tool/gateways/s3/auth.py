"""SigV4 request signing and timestamp formatting."""

import hashlib
import hmac
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

SIGV4_SCHEME = "AWS4-HMAC-SHA256"


def _verify_sigv4(headers: Any, method: str, path: str, access_key: str, secret_key: str) -> bool:
    """Return True when the request carries a valid AWS SigV4 signature for `access_key`."""
    scheme, _, rest = str(headers.get("Authorization", "")).partition(" ")
    if scheme != SIGV4_SCHEME:
        return False
    fields = dict(part.strip().split("=", 1) for part in rest.split(",") if "=" in part)
    cred = fields.get("Credential", "").split("/")
    signed = fields.get("SignedHeaders", "")
    signature = fields.get("Signature", "")
    amz_date = str(headers.get("x-amz-date", ""))
    payload_hash = str(headers.get("x-amz-content-sha256", ""))
    if len(cred) != 5 or cred[0] != access_key or cred[4] != "aws4_request":
        return False
    datestamp, region, service = cred[1], cred[2], cred[3]
    if not signed or len(signature) != 64 or not amz_date.startswith(datestamp):
        return False
    if not payload_hash:
        return False
    names = [n.strip().lower() for n in signed.split(";") if n.strip()]
    canonical_headers = "".join(f"{n}:{str(headers.get(n, '')).strip()}\n" for n in names)
    parsed = urlsplit(path)
    pairs = sorted(
        f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}"
        for k, vals in parse_qs(parsed.query, keep_blank_values=True).items()
        for v in vals
    )
    canonical_request = "\n".join(
        [
            method,
            parsed.path,
            "&".join(pairs),
            canonical_headers,
            ";".join(names),
            payload_hash,
        ]
    )
    scope = f"{datestamp}/{region}/{service}/aws4_request"
    to_sign = "\n".join(
        [
            SIGV4_SCHEME,
            amz_date,
            scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    key = hmac.new(
        ("AWS4" + secret_key).encode("utf-8"), datestamp.encode("utf-8"), hashlib.sha256
    ).digest()
    for part in (region, service, "aws4_request"):
        key = hmac.new(key, part.encode("utf-8"), hashlib.sha256).digest()
    expected = hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def _iso_utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
