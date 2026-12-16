"""Client for the UniFi Site Manager API (https://api.ui.com).

Docs: https://developer.ui.com/site-manager-api/
Auth is an API key in the ``X-API-Key`` header. List endpoints page with
``pageSize`` and ``nextToken``.
"""
from __future__ import annotations

import time
from typing import Any

import httpx


class UnifiApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"UniFi API {status}: {message}")
        self.status = status


class UnifiClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.ui.com",
        *,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 3,
    ):
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"X-API-Key": api_key, "Accept": "application/json"},
            timeout=timeout,
            transport=transport,
        )
        self._max_retries = max_retries

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "UnifiClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- low level -------------------------------------------------------
    def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        for attempt in range(self._max_retries + 1):
            resp = self._http.request(method, path, **kwargs)
            if resp.status_code == 429 and attempt < self._max_retries:
                retry_after = float(resp.headers.get("Retry-After", 2 ** attempt))
                time.sleep(min(retry_after, 30))
                continue
            if resp.status_code >= 400:
                try:
                    message = resp.json().get("message", resp.text)
                except ValueError:
                    message = resp.text
                raise UnifiApiError(resp.status_code, message[:500])
            return resp.json()
        raise UnifiApiError(429, "rate limited")

    def _paged(self, path: str, params: dict | None = None, page_size: int = 100) -> list[dict]:
        params = dict(params or {})
        params["pageSize"] = page_size
        items: list[dict] = []
        while True:
            body = self._request("GET", path, params=params)
            items.extend(body.get("data") or [])
            token = body.get("nextToken")
            if not token:
                return items
            params["nextToken"] = token

    # -- Site Manager endpoints -----------------------------------------
    def list_hosts(self) -> list[dict]:
        return self._paged("/v1/hosts")

    def get_host(self, host_id: str) -> dict:
        return self._request("GET", f"/v1/hosts/{host_id}").get("data") or {}

    def list_sites(self) -> list[dict]:
        return self._paged("/v1/sites")

    def list_devices(self, host_ids: list[str] | None = None) -> list[dict]:
        """Returns one entry per host: ``{hostId, hostName, devices: [...], updatedAt}``."""
        params = {"hostIds[]": host_ids} if host_ids else None
        return self._paged("/v1/devices", params=params)

    def isp_metrics(self, interval: str = "5m", duration: str | None = "24h") -> list[dict]:
        """ISP metrics for every site the key can see.

        ``interval`` is ``5m`` or ``1h``; ``duration`` is ``24h`` (5m) or ``7d``/``30d`` (1h).
        """
        params = {"duration": duration} if duration else None
        return self._request("GET", f"/v1/isp-metrics/{interval}", params=params).get("data") or []

    def query_isp_metrics(self, sites: list[dict], interval: str = "5m") -> list[dict]:
        """ISP metrics for chosen sites only.

        ``sites``: ``[{hostId, siteId, beginTimestamp, endTimestamp}]`` (RFC 3339). Sites the key
        cannot access are skipped by the API (``status: partialSuccess``).
        """
        body = self._request("POST", f"/v1/isp-metrics/{interval}/query", json={"sites": sites})
        data = body.get("data") or {}
        return data.get("metrics", data) if isinstance(data, dict) else data

    # -- discovery -------------------------------------------------------
    def discover(self) -> dict[str, list[dict]]:
        """Consoles and their sites visible to this API key, for the operator to choose from."""
        hosts = self.list_hosts()
        sites = self.list_sites()
        by_host: dict[str, list[dict]] = {}
        for s in sites:
            by_host.setdefault(s.get("hostId"), []).append(s)
        names = {h.get("id"): host_display_name(h) for h in hosts}
        return {
            "hosts": [
                {
                    "id": h.get("id"),
                    "name": host_display_name(h),
                    "type": h.get("type"),
                    "model": hardware_model(h),
                    "ipAddress": h.get("ipAddress"),
                    "sites": [
                        {"siteId": s.get("siteId"), "name": site_label(s, names.get(h.get("id")), len(by_host.get(h.get("id"), []))),
                         "unifiName": site_display_name(s)}
                        for s in by_host.get(h.get("id"), [])
                    ],
                }
                for h in hosts
            ]
        }


def host_display_name(host: dict) -> str | None:
    rs = host.get("reportedState") or {}
    return rs.get("name") or rs.get("hostname") or (host.get("userData") or {}).get("name") or host.get("id")


def site_display_name(site: dict) -> str | None:
    meta = site.get("meta") or {}
    # "default" is the internal name of a console's first site; desc is what the UI shows.
    return meta.get("desc") or meta.get("name") or site.get("siteId")


def is_default_site(site: dict) -> bool:
    meta = site.get("meta") or {}
    return meta.get("name") == "default" or (meta.get("desc") or "").strip().lower() == "default"


def site_label(site: dict, console_name: str | None, sites_on_console: int) -> str | None:
    """The name the hub shows for a site.

    Every console has at least one site, and on most it is the single built-in site that
    UniFi calls "Default". So a site is named after its console; only consoles with several
    sites add the UniFi site name to tell them apart (the built-in site keeps the bare name).
    """
    if not console_name:
        return site_display_name(site)
    if sites_on_console <= 1 or is_default_site(site):
        return console_name
    return f"{console_name} · {site_display_name(site)}"



def hardware_model(host: dict) -> str | None:
    """The console's model from the hardware it reports. Sync replaces it with the console
    device's own, shorter model (e.g. "UCG Ultra") once the console's devices are polled."""
    rs = host.get("reportedState") or {}
    hw = rs.get("hardware") if isinstance(rs.get("hardware"), dict) else {}
    for value in (hw.get("name"), hw.get("shortname"), rs.get("hardwareName"), rs.get("model")):
        if isinstance(value, str) and value.strip():
            return value.strip()[:100]
    return None
