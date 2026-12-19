# Copyright 2024-2026 AlexB-fr
# SPDX-License-Identifier: Apache-2.0
# Original source: https://github.com/AlexB-fr/IndexAuto
"""Shared sitemap fetching helpers for IndexAuto."""

from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

MAX_SITEMAP_URLS = 5000
USER_AGENT = "IndexAuto/1.0"


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def fetch_sitemap_urls(
    url: str,
    timeout: int = 30,
    max_urls: int = MAX_SITEMAP_URLS,
    _depth: int = 0,
    _seen: set | None = None,
) -> list[str]:
    """Fetch a sitemap or sitemap index and return its URLs.

    Supports both <urlset> and <sitemapindex>. Recurses at most two levels.
    Raises on HTTP/XML errors; callers decide how to handle them.
    """
    if _seen is None:
        _seen = set()
    if url in _seen or _depth > 2 or len(_seen) > 50:
        return []
    _seen.add(url)

    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=timeout) as response:
        raw = response.read()
    root = ET.fromstring(raw)

    locs = []
    for element in root.iter():
        if _local_name(element.tag) == "loc" and element.text:
            value = element.text.strip()
            if value:
                locs.append(value)

    if _local_name(root.tag) == "sitemapindex":
        urls: list[str] = []
        for child in locs:
            urls.extend(
                fetch_sitemap_urls(
                    child,
                    timeout=timeout,
                    max_urls=max_urls,
                    _depth=_depth + 1,
                    _seen=_seen,
                )
            )
            if len(urls) >= max_urls:
                break
        return _dedupe(urls)[:max_urls]

    return _dedupe(locs)[:max_urls]


def _dedupe(urls: list[str]) -> list[str]:
    seen = set()
    result = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            result.append(url)
    return result
