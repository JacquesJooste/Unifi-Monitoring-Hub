"""Widget query engine for native dashboards.

The browser never sends SQL. A widget describes what it wants (source, metric,
aggregation, grouping, time range); this module validates it against a fixed
catalogue and builds the SQL. Calculated widgets combine several named queries
with an arithmetic expression such as ``A / B * 100``.
"""
from __future__ import annotations

import ast
import operator
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Float, Integer, cast, extract, func, select
from sqlalchemy.orm import Session

from ..models import AlarmEvent, Device, IspMetric, SiteSnapshot

# -- catalogue -----------------------------------------------------------------
SOURCES: dict[str, dict[str, Any]] = {
    "site_health": {
        "label": "Site health (polled)",
        "model": SiteSnapshot,
        "time": "ts",
        "metrics": {
            "total_devices": "Devices",
            "offline_devices": "Offline devices",
            "pending_update_devices": "Devices with updates pending",
            "wifi_clients": "Wi-Fi clients",
            "wired_clients": "Wired clients",
            "guest_clients": "Guest clients",
            "critical_notifications": "Critical notifications",
            "wan_uptime_pct": "WAN uptime %",
            "tx_retry_pct": "Wi-Fi TX retry %",
        },
        "dimensions": {"site_id": "Site", "isp_name": "ISP"},
        "default_agg": "avg",
    },
    "isp": {
        "label": "ISP quality",
        "model": IspMetric,
        "time": "ts",
        "metrics": {
            "avg_latency_ms": "Average latency (ms)",
            "max_latency_ms": "Max latency (ms)",
            "packet_loss_pct": "Packet loss %",
            "download_kbps": "Download (kbps)",
            "upload_kbps": "Upload (kbps)",
            "uptime_pct": "Uptime %",
            "downtime_s": "Downtime (s)",
        },
        "dimensions": {"site_id": "Site", "isp_name": "ISP"},
        "default_agg": "avg",
    },
    "alarms": {
        "label": "Alarms (webhooks)",
        "model": AlarmEvent,
        "time": "received_at",
        "metrics": {},
        "dimensions": {"severity": "Severity", "alarm_name": "Alarm", "site_id": "Site", "device_name": "Device",
                       "source": "Source", "event_key": "Event key"},
        "default_agg": "count",
    },
    "devices": {
        "label": "Devices (current inventory)",
        "model": Device,
        "time": None,
        "metrics": {},
        "dimensions": {"status": "Status", "model": "Model", "product_line": "Product line", "site_id": "Site",
                       "host_id": "Console", "version": "Firmware", "update_available": "Update available"},
        "default_agg": "count",
    },
}

BUCKETS = {"5m": 300, "15m": 900, "1h": 3600, "6h": 21600, "1d": 86400}
AGGS = {"avg": func.avg, "sum": func.sum, "min": func.min, "max": func.max}
MAX_POINTS = 400


class QuerySpec(BaseModel):
    source: Literal["site_health", "isp", "alarms", "devices"]
    metric: str = "count"
    agg: Literal["avg", "sum", "min", "max", "count", "last"] = "avg"
    group_by: str | None = Field(default=None, description='"time", a dimension, or none for a single value')
    split_by: str | None = Field(default=None, description="With group_by=time: one series per value of this dimension")
    bucket: str = "auto"
    range_hours: float = Field(default=24, gt=0, le=24 * 400)
    site_ids: list[str] = Field(default_factory=list, max_length=500)
    filters: dict[str, str] = Field(default_factory=dict)
    limit: int = Field(default=20, ge=1, le=200)

    @field_validator("bucket")
    @classmethod
    def _bucket(cls, v: str) -> str:
        if v != "auto" and v not in BUCKETS:
            raise ValueError(f"bucket must be auto or one of {sorted(BUCKETS)}")
        return v

    def check(self) -> None:
        src = SOURCES[self.source]
        if self.metric != "count" and self.metric not in src["metrics"]:
            raise ValueError(f"unknown metric {self.metric!r} for {self.source}")
        if self.metric == "count" and self.agg not in ("count",):
            self.agg = "count"
        if self.metric != "count" and self.agg == "count":
            raise ValueError("use metric 'count' to count rows")
        for dim in [d for d in (self.split_by, *self.filters) if d]:
            if dim not in src["dimensions"]:
                raise ValueError(f"unknown dimension {dim!r} for {self.source}")
        if self.group_by not in (None, "time") and self.group_by not in src["dimensions"]:
            raise ValueError(f"cannot group {self.source} by {self.group_by!r}")
        if self.group_by == "time" and not src["time"]:
            raise ValueError(f"{self.source} is current state only; it has no history to plot over time")


class WidgetQuery(BaseModel):
    queries: dict[str, QuerySpec] = Field(min_length=1, max_length=6)
    expression: str | None = Field(default=None, max_length=200)

    @field_validator("queries")
    @classmethod
    def _names(cls, v: dict) -> dict:
        for name in v:
            if not (len(name) == 1 and name.isupper()):
                raise ValueError("query names are single capital letters: A, B, C…")
        return v


# -- safe arithmetic ---------------------------------------------------------------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def compile_expression(expr: str, names: set[str]):
    """Parse ``A / B * 100`` style formulas. Only numbers, query names and + - * / ( ) are allowed."""
    try:
        tree = ast.parse(expr, mode="eval").body
    except SyntaxError as exc:
        raise ValueError(f"invalid expression: {exc.msg}") from exc

    def check(node):
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            check(node.left), check(node.right)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            check(node.operand)
        elif isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            pass
        elif isinstance(node, ast.Name) and node.id in names:
            pass
        else:
            raise ValueError("expressions may only use numbers, query names (A, B…) and + - * / ( )")

    check(tree)

    def evaluate(values: dict[str, float | None], node=tree) -> float | None:
        if isinstance(node, ast.Constant):
            return float(node.value)
        if isinstance(node, ast.Name):
            return values.get(node.id)
        if isinstance(node, ast.UnaryOp):
            v = evaluate(values, node.operand)
            return None if v is None else -v
        left, right = evaluate(values, node.left), evaluate(values, node.right)
        if left is None or right is None:
            return None
        if isinstance(node.op, ast.Div) and right == 0:
            return None
        return _OPS[type(node.op)](left, right)

    return evaluate


# -- execution ---------------------------------------------------------------------
def _bucket_seconds(spec: QuerySpec) -> int:
    if spec.bucket != "auto":
        return BUCKETS[spec.bucket]
    target = spec.range_hours * 3600 / 120
    for seconds in sorted(BUCKETS.values()):
        if seconds >= target:
            return seconds
    return BUCKETS["1d"]


def _epoch_bucket(session: Session, col, seconds: int):
    if session.get_bind().dialect.name == "postgresql":
        epoch = func.floor(extract("epoch", col) / seconds) * seconds
    else:
        epoch = cast(cast(func.strftime("%s", col), Integer) / seconds, Integer) * seconds
    return cast(epoch, Float)


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(float(epoch), timezone.utc).isoformat()


def _round(v):
    return None if v is None else round(float(v), 3)


def run_query(session: Session, spec: QuerySpec, now: datetime | None = None) -> dict:
    spec.check()
    src = SOURCES[spec.source]
    model = src["model"]
    now = now or datetime.now(timezone.utc)
    where = []
    if src["time"]:
        where.append(getattr(model, src["time"]) >= now - timedelta(hours=spec.range_hours))
    if spec.site_ids:
        where.append(model.site_id.in_(spec.site_ids))
    for dim, value in spec.filters.items():
        where.append(getattr(model, dim) == value)

    if spec.metric == "count":
        value = func.count()
    elif spec.agg == "last":
        value = None
    else:
        value = AGGS[spec.agg](getattr(model, spec.metric))

    if spec.agg == "last":
        return _run_last(session, spec, model, src, where)

    if spec.group_by == "time":
        seconds = _bucket_seconds(spec)
        b = _epoch_bucket(session, getattr(model, src["time"]), seconds).label("b")
        cols = [b] + ([getattr(model, spec.split_by).label("s")] if spec.split_by else [])
        rows = session.execute(select(*cols, value.label("v")).where(*where).group_by(*cols).order_by(b)).all()
        series: dict[str, list] = {}
        for r in rows:
            name = str(r.s) if spec.split_by and r.s is not None else ("(none)" if spec.split_by else spec.metric)
            series.setdefault(name, []).append([_iso(r.b), _round(r.v)])
        out = [{"name": k, "data": v[-MAX_POINTS:]} for k, v in series.items()]
        out.sort(key=lambda s: -sum(p[1] or 0 for p in s["data"]))
        return {"kind": "timeseries", "bucket_seconds": seconds, "series": out[: spec.limit]}

    if spec.group_by:
        dim = getattr(model, spec.group_by)
        rows = session.execute(
            select(dim.label("k"), value.label("v")).where(*where).group_by(dim).order_by(value.desc()).limit(spec.limit)
        ).all()
        return {"kind": "categories", "rows": [{"key": "(none)" if r.k is None else str(r.k), "value": _round(r.v)} for r in rows]}

    return {"kind": "value", "value": _round(session.execute(select(value).where(*where)).scalar())}


def _run_last(session: Session, spec: QuerySpec, model, src, where) -> dict:
    """Latest value per group (e.g. current clients per site)."""
    if not src["time"]:
        raise ValueError("'last' needs a source with history")
    tcol = getattr(model, src["time"])
    key = getattr(model, spec.group_by) if spec.group_by not in (None, "time") else model.site_id
    latest = select(key.label("k"), func.max(tcol).label("t")).where(*where).group_by(key).subquery()
    rows = session.execute(
        select(key.label("k"), getattr(model, spec.metric).label("v"))
        .join(latest, (key == latest.c.k) & (tcol == latest.c.t))
    ).all()
    by_key: dict[str, float] = {}
    for r in rows:
        by_key.setdefault("(none)" if r.k is None else str(r.k), r.v)
    if spec.group_by in (None, "time"):
        vals = [v for v in by_key.values() if v is not None]
        # Across sites, "latest" of a count adds up (e.g. clients on all sites now).
        total = sum(vals) if spec.metric.endswith(("clients", "devices", "notifications")) else (sum(vals) / len(vals) if vals else None)
        return {"kind": "value", "value": _round(total) if vals else None}
    rows_out = sorted(({"key": k, "value": _round(v)} for k, v in by_key.items()), key=lambda r: -(r["value"] or 0))
    return {"kind": "categories", "rows": rows_out[: spec.limit]}


def run_widget(session: Session, wq: WidgetQuery) -> dict:
    return _label_sites(session, _run_widget(session, wq))


def _label_sites(session: Session, result: dict) -> dict:
    """Show site names (as the hub shows them, renames included) instead of hub site keys."""
    from ..hublayer import load_layer

    layer = load_layer(session)
    names = {sid: layer.site_name(sid) for sid in layer.sites}
    if not names:
        return result
    for s in result.get("series", []):
        s["name"] = names.get(s["name"], s["name"])
    for r in result.get("rows", []):
        r["key"] = names.get(r["key"], r["key"])
    return result


def _run_widget(session: Session, wq: WidgetQuery) -> dict:
    results = {name: run_query(session, spec) for name, spec in wq.queries.items()}
    if not wq.expression:
        if len(results) == 1:
            return next(iter(results.values()))
        return _merge(results)
    evaluate = compile_expression(wq.expression, set(results))
    kinds = {r["kind"] for r in results.values()}
    if len(kinds) != 1:
        raise ValueError("a calculation needs queries of the same shape (all values, all categories or all over time)")
    kind = kinds.pop()
    if kind == "value":
        return {"kind": "value", "value": _round(evaluate({n: r["value"] for n, r in results.items()}))}
    if kind == "categories":
        keys = list(dict.fromkeys(row["key"] for r in results.values() for row in r["rows"]))
        maps = {n: {row["key"]: row["value"] for row in r["rows"]} for n, r in results.items()}
        return {"kind": "categories", "rows": [{"key": k, "value": _round(evaluate({n: m.get(k) for n, m in maps.items()}))} for k in keys]}
    # Time series: combine series with the same name; a single-series query applies to every series.
    names = list(dict.fromkeys(s["name"] for r in results.values() for s in r["series"]))
    series = []
    for name in names:
        per_query = {}
        for n, r in results.items():
            match = next((s for s in r["series"] if s["name"] == name), None)
            if match is None and len(r["series"]) == 1:
                match = r["series"][0]
            per_query[n] = dict(match["data"]) if match else {}
        stamps = sorted(set().union(*per_query.values()))
        data = [[t, _round(evaluate({n: m.get(t) for n, m in per_query.items()}))] for t in stamps]
        series.append({"name": name if len(names) > 1 else wq.expression, "data": data})
    bucket = max(r.get("bucket_seconds", 0) for r in results.values())
    return {"kind": "timeseries", "bucket_seconds": bucket, "series": series}


def _merge(results: dict[str, dict]) -> dict:
    """Several queries without an expression: show them side by side, labelled by query name."""
    kinds = {r["kind"] for r in results.values()}
    if kinds == {"timeseries"}:
        series = []
        for n, r in results.items():
            for s in r["series"]:
                series.append({**s, "name": f"{n}: {s['name']}" if len(r["series"]) > 1 else n})
        return {"kind": "timeseries", "bucket_seconds": max(r["bucket_seconds"] for r in results.values()), "series": series}
    if kinds == {"value"}:
        return {"kind": "categories", "rows": [{"key": n, "value": r["value"]} for n, r in results.items()]}
    raise ValueError("queries shown together must have the same shape")


def catalogue() -> dict:
    return {
        "sources": {
            k: {"label": v["label"], "metrics": v["metrics"], "dimensions": v["dimensions"],
                "has_history": bool(v["time"]), "default_agg": v["default_agg"]}
            for k, v in SOURCES.items()
        },
        "buckets": list(BUCKETS),
        "aggregations": ["avg", "sum", "min", "max", "last", "count"],
    }

