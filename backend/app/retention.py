"""Pruning of time-series tables so a long-running instance doesn't grow without bound."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete

from .config import get_settings
from .models import IspMetric, SiteSnapshot

log = logging.getLogger(__name__)


def prune(session_factory, days: int | None = None) -> dict:
    days = get_settings().retention_days if days is None else days
    if days <= 0:
        return {}
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with session_factory() as s:
        out = {
            "site_snapshots": s.execute(delete(SiteSnapshot).where(SiteSnapshot.ts < cutoff)).rowcount,
            "isp_metrics": s.execute(delete(IspMetric).where(IspMetric.ts < cutoff)).rowcount,
        }
        s.commit()
    if any(out.values()):
        log.info("retention: removed rows older than %s days: %s", days, out)
    return out
