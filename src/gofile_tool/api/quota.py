"""Compute account storage and sliding 30-day `ipTraffic` usage metrics."""

from datetime import date, timedelta
from typing import Any, Optional

FREE_TRAFFIC_REFERENCE_BYTES = 100_000_000_000  # ~100 GB / 30 days observed free-tier IP cap


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _count(value: Any) -> int:
    """Treat malformed, boolean or negative remote counters as zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return 0
    return int(value)


def compute_quota(client: Any, *, today: Optional[date] = None) -> dict[str, Any]:
    """Query account details and summarize storage plus 30-day sliding IP traffic."""
    raw = _mapping(client.manage("account"))
    data = _mapping(raw.get("data"))
    stats = _mapping(data.get("statsCurrent"))
    ip_traffic = _mapping(data.get("ipTraffic"))

    anchor = today or date.today()
    rolling_30d = 0
    today_bytes = 0
    daily: list[dict[str, Any]] = []
    for offset in range(30):
        day = anchor - timedelta(days=offset)
        year = _mapping(ip_traffic.get(str(day.year)))
        month = _mapping(year.get(str(day.month)))
        b = _count(month.get(str(day.day)))
        rolling_30d += b
        if offset == 0:
            today_bytes = b
        if b > 0:
            daily.append({"date": day.isoformat(), "bytes": b})

    pct = round((rolling_30d / FREE_TRAFFIC_REFERENCE_BYTES) * 100.0, 2)
    # Free accounts are measured against the observed ~100 GB / 30-day IP cap;
    # premium pay-as-you-go accounts are billed instead of capped, so the free-tier
    # reference does not apply and the credit balance/rates are reported instead.
    is_premium = data.get("tier") == "premium"
    return {
        "account_id": data.get("id"),
        "tier": data.get("tier"),
        "root_folder": data.get("rootFolder"),
        "storage_bytes": _count(stats.get("storage")),
        "file_count": _count(stats.get("fileCount")),
        "folder_count": _count(stats.get("folderCount")),
        "ip_traffic_today_bytes": today_bytes,
        "ip_traffic_30d_bytes": rolling_30d,
        "free_tier_reference_cap_bytes": None if is_premium else FREE_TRAFFIC_REFERENCE_BYTES,
        "free_tier_reference_used_pct": None if is_premium else pct,
        "credit": data.get("credit"),
        "credit_currency": data.get("currency"),
        "premium_type": data.get("premiumType"),
        "credit_min_monthly_price": data.get("creditMinMonthlyPrice"),
        "credit_storage_rate_per_tb_month": data.get("creditStorageRate"),
        "credit_traffic_rate_per_tb": data.get("creditTrafficRate"),
        "active_days": daily,
    }


def compute_pool_quota(
    client_factory: Any, tokens: list[str], *, today: Optional[date] = None
) -> dict[str, Any]:
    """Aggregate storage and 30-day `ipTraffic` across a multi-account token pool."""
    accounts: list[dict[str, Any]] = []
    total_storage = 0
    total_files = 0
    total_folders = 0
    total_today = 0
    total_30d = 0
    for idx, tok in enumerate(tokens):
        with client_factory(tok) as sub_client:
            q = compute_quota(sub_client, today=today)
        q["pool_index"] = idx
        accounts.append(q)
        total_storage += q["storage_bytes"]
        total_files += q["file_count"]
        total_folders += q["folder_count"]
        total_today += q["ip_traffic_today_bytes"]
        total_30d += q["ip_traffic_30d_bytes"]
    pool_cap = FREE_TRAFFIC_REFERENCE_BYTES * max(1, len(accounts))
    return {
        "pool_size": len(accounts),
        "total_storage_bytes": total_storage,
        "total_file_count": total_files,
        "total_folder_count": total_folders,
        "total_ip_traffic_today_bytes": total_today,
        "total_ip_traffic_30d_bytes": total_30d,
        "pool_reference_cap_bytes": pool_cap,
        "pool_reference_used_pct": round((total_30d / pool_cap) * 100.0, 2),
        "accounts": accounts,
    }
