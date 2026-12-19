# Copyright 2024-2026 AlexB-fr
# SPDX-License-Identifier: Apache-2.0
# Original source: https://github.com/AlexB-fr/IndexAuto
"""Domain and Google Search Console property helpers for IndexAuto."""

import json
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from google.oauth2 import service_account
from googleapiclient import discovery
from googleapiclient.errors import HttpError

from sitemap_utils import fetch_sitemap_urls

SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
COMMON_SITEMAP_PATHS = (
    "/sitemap.xml",
    "/sitemap_index.xml",
    "/wp-sitemap.xml",
)


def service_account_email(key_path: str) -> str:
    try:
        with open(key_path, encoding="utf-8") as f:
            return str(json.load(f).get("client_email") or "")
    except Exception:
        return ""


def gsc_service(key_path: str):
    credentials = service_account.Credentials.from_service_account_file(
        key_path, scopes=SCOPES
    )
    return discovery.build("searchconsole", "v1", credentials=credentials)


def list_gsc_properties(key_path: str) -> list[dict]:
    """Return the Search Console properties visible to the service account."""
    service = gsc_service(key_path)
    response = service.sites().list().execute()
    return response.get("siteEntry", [])


def property_host(property_url: str) -> str:
    """Host for a URL-prefix property, or domain for a sc-domain property."""
    value = (property_url or "").strip()
    if value.lower().startswith("sc-domain:"):
        return value.split(":", 1)[1].strip().strip("/").lower()
    if "://" not in value:
        value = "https://" + value
    return (urlparse(value).hostname or "").lower()


def base_host(host: str) -> str:
    value = (host or "").strip().lower().strip(".")
    if value.startswith("www."):
        value = value[4:]
    return value


def normalize_domain_input(value: str) -> tuple[str, str]:
    """Return (kind, host) for a domain, URL or sc-domain property input."""
    raw = (value or "").strip()
    if not raw:
        return "empty", ""
    if raw.lower().startswith("sc-domain:"):
        return "domain", property_host(raw)
    if "://" in raw:
        parsed = urlparse(raw)
        return "url", (parsed.hostname or "").lower()
    host = raw.split("/", 1)[0].strip().strip(".").lower()
    return "host", host


def _property_rank(site_url: str, host: str) -> tuple[int, str]:
    """Lower rank = preferred property for the requested domain."""
    if site_url.lower().startswith("sc-domain:"):
        return (0, site_url)
    parsed = urlparse(site_url)
    prop_host = (parsed.hostname or "").lower()
    scheme = parsed.scheme.lower()
    if prop_host == host:
        return (1 if scheme == "https" else 3, site_url)
    if base_host(prop_host) == base_host(host):
        return (2 if scheme == "https" else 4, site_url)
    return (9, site_url)


def match_properties(value: str, sites: list[dict]) -> list[dict]:
    """Return GSC properties that match a domain/URL input, best first."""
    kind, host = normalize_domain_input(value)
    if not host:
        return []
    candidates = []
    for site in sites:
        site_url = str(site.get("siteUrl") or "")
        if not site_url:
            continue
        if site_url.lower() == value.strip().lower():
            candidates.append(site)
            continue
        if site_url.lower().startswith("sc-domain:"):
            if base_host(property_host(site_url)) == base_host(host):
                candidates.append(site)
            continue
        prop_host = property_host(site_url)
        if prop_host == host or base_host(prop_host) == base_host(host):
            candidates.append(site)
    candidates.sort(key=lambda s: _property_rank(str(s.get("siteUrl") or ""), host))
    return candidates


def choose_property(value: str, sites: list[dict]) -> str | None:
    candidates = match_properties(value, sites)
    if not candidates:
        return None
    return str(candidates[0].get("siteUrl") or "") or None


def filter_urls_for_domain(urls: list[str], host: str) -> list[str]:
    """Keep URLs whose host shares the same base domain as the property."""
    target = base_host(host)
    result = []
    for url in urls:
        try:
            url_host = (urlparse(url).hostname or "").lower()
        except Exception:
            continue
        if base_host(url_host) == target:
            result.append(url)
    return result


def _sitemap_candidates_from_gsc(property_url: str, key_path: str) -> list[str]:
    try:
        service = gsc_service(key_path)
        entries = (
            service.sitemaps().list(siteUrl=property_url).execute().get("sitemap", [])
        )
    except HttpError:
        return []
    candidates = []
    for entry in entries:
        path = str(entry.get("path") or "").strip()
        if path.startswith("https://"):
            candidates.append(path)
    return candidates


def _sitemap_candidates_from_robots(host: str) -> list[str]:
    candidates = []
    hosts = []
    for value in (host, base_host(host), "www." + base_host(host)):
        if value and value not in hosts:
            hosts.append(value)
    for value in hosts:
        try:
            req = Request(
                f"https://{value}/robots.txt", headers={"User-Agent": "IndexAuto/1.0"}
            )
            with urlopen(req, timeout=10) as response:
                text = response.read().decode("utf-8", errors="replace")
        except Exception:
            continue
        for line in text.splitlines():
            if line.strip().lower().startswith("sitemap:"):
                candidate = line.split(":", 1)[1].strip()
                if candidate.startswith(("http://", "https://")):
                    candidates.append(candidate)
    return candidates


def discover_sitemap(property_url: str, host: str, key_path: str) -> dict | None:
    """Find a usable sitemap for a property.

    Returns {"url": str, "urls": list[str]} or None. Tries GSC first, then
    robots.txt, then common sitemap paths.
    """
    candidates = []
    for value in _sitemap_candidates_from_gsc(property_url, key_path):
        candidates.append(value)
    for value in _sitemap_candidates_from_robots(host):
        candidates.append(value)
    for path in COMMON_SITEMAP_PATHS:
        candidates.append(f"https://{base_host(host)}{path}")
        candidates.append(f"https://{host}{path}")

    seen = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        try:
            urls = fetch_sitemap_urls(candidate, timeout=15)
        except Exception:
            continue
        urls = filter_urls_for_domain(urls, host)
        if urls:
            return {"url": candidate, "urls": urls}
    return None
