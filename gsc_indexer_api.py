#!/usr/bin/env python3
# Copyright 2024-2026 AlexB-fr
# SPDX-License-Identifier: Apache-2.0
# Original source: https://github.com/AlexB-fr/IndexAuto
"""
IndexAuto API - Google Search Console URL Inspection client
Uses service account authentication to check indexing status.
"""

import json
import logging
import sqlite3
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from google.oauth2 import service_account
from googleapiclient import discovery
from googleapiclient.errors import HttpError

from domain_utils import base_host, property_host

BASE_DIR = Path(__file__).resolve().parent

# Configuration
SERVICE_ACCOUNT_FILE = str(BASE_DIR / "service-account-key.json")
DATABASE_PATH = str(BASE_DIR / "indexing.db")
CONFIG_PATH = str(BASE_DIR / "config.yaml")


def _read_config_value(key: str, default: str) -> str:
    """Read a simple 'key: value' from config.yaml (no external dependency)."""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            for raw in f:
                line = raw.split("#", 1)[0].strip()
                if line.startswith(key + ":"):
                    return line.split(":", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return default


# Default property, used to seed the first domain when the database is empty.
SITE_URL = _read_config_value("site_url", "https://example.com/")
SITEMAP_URL = _read_config_value(
    "sitemap_url", "https://example.com/sitemap.xml"
)

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


class GoogleSearchConsoleClient:
    """Client for Google Search Console URL Inspection API."""

    def __init__(self, service_account_file: str, site_url: str | None = None):
        self.site_url = site_url or SITE_URL
        self.credentials = service_account.Credentials.from_service_account_file(
            service_account_file,
            scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
        )
        self.service = discovery.build(
            "searchconsole", "v1", credentials=self.credentials
        )

    def check_url_indexing(self, url: str) -> Optional[str]:
        """Check if URL is indexed via Search Console URL Inspection API.

        Returns:
            'INDEXED', 'NOT_INDEXED', or 'NOT_VERIFIED' (or None on failure)
        """
        try:
            body = {
                "inspectionUrl": url,
                "siteUrl": self.site_url,
                "languageCode": "en-US",
            }
            response = self.service.urlInspection().index().inspect(body=body).execute()

            inspection_result = response.get("inspectionResult", {})
            index_status = inspection_result.get("indexStatusResult", {})
            coverage_state = index_status.get("coverageState", "").lower()
            indexing_state = index_status.get("indexingState", "").lower()

            logger.debug(
                f"URL: {url} | coverageState: {coverage_state} | indexingState: {indexing_state}"
            )

            if "indexed" in coverage_state and "not indexed" not in coverage_state:
                return "INDEXED"
            return "NOT_INDEXED"

        except HttpError as e:
            if e.status_code == 404:
                logger.warning(f"URL not found (404): {url}")
                return "NOT_INDEXED"
            if e.status_code in [429, 500, 502, 503, 504]:
                logger.warning(f"Transient error {e.status_code} for {url}")
                return None
            logger.error(f"HTTP error {e.status_code} checking {url}: {e}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error checking {url}: {e}")
            return None

    def inspect_url(self, url: str) -> dict:
        """Inspect a URL and return full details including the GSC inspection link."""
        try:
            body = {
                "inspectionUrl": url,
                "siteUrl": self.site_url,
                "languageCode": "en-US",
            }
            response = self.service.urlInspection().index().inspect(body=body).execute()
            inspection_result = response.get("inspectionResult", {})
            index_status = inspection_result.get("indexStatusResult", {})
            coverage_state = index_status.get("coverageState", "").lower()
            if "indexed" in coverage_state and "not indexed" not in coverage_state:
                status = "INDEXED"
            else:
                status = "NOT_INDEXED"
            link = (
                inspection_result.get("inspectionResultLink")
                or self._build_inspection_link(self.site_url)
            )
            return {
                "status": status,
                "inspection_link": link,
                "coverage_state": coverage_state,
            }
        except HttpError as e:
            logger.error(f"HTTP error inspecting {url}: {e}")
            return {
                "status": "ERROR",
                "inspection_link": self._build_inspection_link(self.site_url),
                "coverage_state": None,
            }
        except Exception as e:
            logger.error(f"Unexpected error inspecting {url}: {e}")
            return {
                "status": "ERROR",
                "inspection_link": self._build_inspection_link(self.site_url),
                "coverage_state": None,
            }

    @staticmethod
    def _build_inspection_link(site_url: str | None = None) -> str:
        """Open the GSC URL Inspection tool for the property."""
        from urllib.parse import quote

        target = site_url or SITE_URL
        return (
            "https://search.google.com/search-console/inspect"
            f"?resource_id={quote(target, safe='')}"
        )


_SCHEMA_READY = set()


class DatabaseManager:
    """Manages the indexing database."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        if db_path not in _SCHEMA_READY:
            self._ensure_tables()
            _SCHEMA_READY.add(db_path)

    @contextmanager
    def _get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA busy_timeout=10000")
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
        finally:
            conn.close()

    def _ensure_tables(self):
        """Ensure the required tables and multi-domain columns exist."""
        with self._get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS urls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE NOT NULL,
                    domain_id INTEGER NOT NULL DEFAULT 1,
                    last_status TEXT,
                    last_submitted_date TEXT,
                    last_checked_date TEXT,
                    manual_inspected_at TEXT,
                    manual_submitted_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS domains (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    host TEXT UNIQUE NOT NULL,
                    label TEXT,
                    gsc_property TEXT UNIQUE NOT NULL,
                    sitemap_url TEXT,
                    daily_limit INTEGER NOT NULL DEFAULT 12,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT,
                    last_audit_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS url_priorities (
                    url TEXT PRIMARY KEY,
                    domain_id INTEGER NOT NULL DEFAULT 1,
                    priority INTEGER NOT NULL DEFAULT 1,
                    reason TEXT,
                    source TEXT,
                    created_at TEXT,
                    updated_at TEXT,
                    group_id TEXT,
                    group_label TEXT,
                    group_rank INTEGER NOT NULL DEFAULT 1,
                    url_rank INTEGER,
                    ordered INTEGER NOT NULL DEFAULT 0
                )
                """
            )

            for col_sql in [
                "domain_id INTEGER NOT NULL DEFAULT 1",
                "manual_inspected_at TEXT",
                "manual_submitted_at TEXT",
            ]:
                try:
                    conn.execute(f"ALTER TABLE urls ADD COLUMN {col_sql}")
                except sqlite3.OperationalError:
                    pass
            for col_sql in [
                "domain_id INTEGER NOT NULL DEFAULT 1",
                "group_id TEXT",
                "group_label TEXT",
                "group_rank INTEGER NOT NULL DEFAULT 1",
                "url_rank INTEGER",
                "ordered INTEGER NOT NULL DEFAULT 0",
            ]:
                try:
                    conn.execute(f"ALTER TABLE url_priorities ADD COLUMN {col_sql}")
                except sqlite3.OperationalError:
                    pass

            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_urls_domain ON urls(domain_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_priorities_domain "
                "ON url_priorities(domain_id)"
            )

            count = conn.execute("SELECT COUNT(*) FROM domains").fetchone()[0]
            if count == 0:
                host = property_host(SITE_URL) or "www.example.com"
                conn.execute(
                    "INSERT INTO domains "
                    "(id, host, label, gsc_property, sitemap_url, daily_limit, "
                    " is_active, created_at) "
                    "VALUES (1, ?, ?, ?, ?, 12, 1, ?)",
                    (
                        host,
                        base_host(host),
                        SITE_URL,
                        SITEMAP_URL,
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )
                logger.info(f"Seeded default domain: {SITE_URL}")
            conn.commit()

    def get_domains(self) -> List[Dict]:
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute(
                """
                SELECT d.*,
                       (SELECT COUNT(*) FROM urls u WHERE u.domain_id = d.id)
                           AS url_count,
                       (SELECT COUNT(*) FROM urls u
                        WHERE u.domain_id = d.id AND u.last_status = 'INDEXED')
                           AS indexed_count
                FROM domains d
                ORDER BY d.id
                """
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_domain(self, domain_id: Optional[int] = None) -> Optional[Dict]:
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            if domain_id is None:
                row = conn.execute(
                    """
                    SELECT d.*,
                           (SELECT COUNT(*) FROM urls u WHERE u.domain_id = d.id)
                               AS url_count,
                           (SELECT COUNT(*) FROM urls u
                            WHERE u.domain_id = d.id AND u.last_status = 'INDEXED')
                               AS indexed_count
                    FROM domains d
                    ORDER BY d.is_active DESC, d.id ASC
                    LIMIT 1
                    """
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT d.*,
                           (SELECT COUNT(*) FROM urls u WHERE u.domain_id = d.id)
                               AS url_count,
                           (SELECT COUNT(*) FROM urls u
                            WHERE u.domain_id = d.id AND u.last_status = 'INDEXED')
                               AS indexed_count
                    FROM domains d
                    WHERE d.id = ?
                    """,
                    (domain_id,),
                ).fetchone()
            return dict(row) if row else None

    def add_domain(
        self,
        host: str,
        label: str,
        gsc_property: str,
        sitemap_url: str,
        daily_limit: int = 12,
    ) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO domains
                    (host, label, gsc_property, sitemap_url, daily_limit,
                     is_active, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (host, label, gsc_property, sitemap_url, daily_limit, now),
            )
            conn.commit()
            return int(cursor.lastrowid)

    def update_domain_last_audit(self, domain_id: int):
        now = datetime.now().isoformat(timespec="seconds")
        with self._get_connection() as conn:
            conn.execute(
                "UPDATE domains SET last_audit_at = ? WHERE id = ?", (now, domain_id)
            )
            conn.commit()

    def import_urls(self, domain_id: int, urls: List[str]) -> int:
        if not urls:
            return 0
        with self._get_connection() as conn:
            cursor = conn.executemany(
                "INSERT OR IGNORE INTO urls (url, domain_id, last_status) "
                "VALUES (?, ?, 'PENDING')",
                [(url, domain_id) for url in urls],
            )
            conn.commit()
            return int(cursor.rowcount or 0)

    def get_all_urls(self, domain_id: Optional[int] = None) -> List[Dict]:
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            where = ""
            params: tuple = ()
            if domain_id is not None:
                where = "WHERE u.domain_id = ?"
                params = (domain_id,)
            cursor = conn.execute(
                f"""
                SELECT u.url, u.domain_id, u.last_status, u.last_checked_date,
                       u.manual_inspected_at, u.manual_submitted_at,
                       COALESCE(p.priority, 0) AS priority,
                       p.reason AS priority_reason,
                       p.source AS priority_source,
                       p.updated_at AS priority_updated_at,
                       p.group_id AS priority_group_id,
                       p.group_label AS priority_group_label,
                       p.group_rank AS priority_group_rank,
                       p.url_rank AS priority_url_rank,
                       p.ordered AS priority_ordered
                FROM urls u
                LEFT JOIN url_priorities p
                       ON p.url = u.url AND p.domain_id = u.domain_id
                {where}
                ORDER BY u.url
                """,
                params,
            )
            return [dict(row) for row in cursor.fetchall()]

    def get_non_indexed_urls(self, domain_id: Optional[int] = None) -> List[Dict]:
        """Get URLs that are not indexed (status != 'INDEXED')."""
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            if domain_id is None:
                cursor = conn.execute(
                    "SELECT url, domain_id, last_status, last_submitted_date "
                    "FROM urls WHERE last_status != 'INDEXED'"
                )
            else:
                cursor = conn.execute(
                    "SELECT url, domain_id, last_status, last_submitted_date "
                    "FROM urls WHERE domain_id = ? AND last_status != 'INDEXED'",
                    (domain_id,),
                )
            return [dict(row) for row in cursor.fetchall()]

    def count_priorities(self, domain_id: int) -> tuple[int, int]:
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT COUNT(*), COUNT(DISTINCT COALESCE(group_id, '')) "
                "FROM url_priorities WHERE domain_id = ?",
                (domain_id,),
            ).fetchone()
            return int(row[0] or 0), int(row[1] or 0)

    def update_url_status(
        self,
        url: str,
        status: str,
        submitted_date: Optional[str] = None,
        checked_date: Optional[str] = None,
    ):
        """Update the status of a URL."""
        now = datetime.now().isoformat()
        with self._get_connection() as conn:
            if submitted_date is None:
                submitted_date = now if status == "SUBMITTED" else None
            if checked_date is None:
                checked_date = now
            conn.execute(
                """
                UPDATE urls
                SET last_status = ?,
                    last_submitted_date = COALESCE(?, last_submitted_date),
                    last_checked_date = ?
                WHERE url = ?
                """,
                (status, submitted_date, checked_date, url),
            )
            conn.commit()

    def add_url_if_not_exists(self, url: str, domain_id: int = 1):
        """Add a URL to the database if it doesn't already exist."""
        with self._get_connection() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO urls (url, domain_id) VALUES (?, ?)",
                (url, domain_id),
            )
            conn.commit()

    def mark_inspected(self, url: str):
        with self._get_connection() as conn:
            now = datetime.now().isoformat()
            conn.execute(
                "UPDATE urls SET manual_inspected_at=? WHERE url=?", (now, url)
            )
            conn.commit()

    def mark_submitted(self, url: str):
        with self._get_connection() as conn:
            now = datetime.now().isoformat()
            conn.execute(
                "UPDATE urls SET manual_submitted_at=?, last_status='SUBMITTED', "
                "last_submitted_date=?, last_checked_date=? WHERE url=?",
                (now, now, now, url),
            )
            conn.commit()

    def mark_reset(self, url: str):
        with self._get_connection() as conn:
            conn.execute(
                "UPDATE urls SET manual_submitted_at=NULL, manual_inspected_at=NULL, "
                "last_status=CASE WHEN last_status='SUBMITTED' "
                "THEN 'NOT_INDEXED' ELSE last_status END "
                "WHERE url=?",
                (url,),
            )
            conn.commit()

    def reset_stale_submissions(
        self, grace_hours=72, domain_id: Optional[int] = None
    ):
        cutoff = (datetime.now() - timedelta(hours=grace_hours)).isoformat()
        with self._get_connection() as conn:
            if domain_id is None:
                c = conn.execute(
                    """
                    UPDATE urls SET
                        manual_submitted_at = NULL,
                        manual_inspected_at = NULL,
                        last_status = 'NOT_INDEXED'
                    WHERE manual_submitted_at IS NOT NULL
                      AND manual_submitted_at < ?
                      AND last_status != 'INDEXED'
                    """,
                    (cutoff,),
                )
            else:
                c = conn.execute(
                    """
                    UPDATE urls SET
                        manual_submitted_at = NULL,
                        manual_inspected_at = NULL,
                        last_status = 'NOT_INDEXED'
                    WHERE domain_id = ?
                      AND manual_submitted_at IS NOT NULL
                      AND manual_submitted_at < ?
                      AND last_status != 'INDEXED'
                    """,
                    (domain_id, cutoff),
                )
            conn.commit()
            return c.rowcount

    def count_stale_submissions(
        self, grace_hours=72, domain_id: Optional[int] = None
    ):
        cutoff = (datetime.now() - timedelta(hours=grace_hours)).isoformat()
        with self._get_connection() as conn:
            if domain_id is None:
                c = conn.execute(
                    """
                    SELECT COUNT(*) FROM urls
                    WHERE manual_submitted_at IS NOT NULL
                      AND manual_submitted_at < ?
                      AND last_status != 'INDEXED'
                    """,
                    (cutoff,),
                )
            else:
                c = conn.execute(
                    """
                    SELECT COUNT(*) FROM urls
                    WHERE domain_id = ?
                      AND manual_submitted_at IS NOT NULL
                      AND manual_submitted_at < ?
                      AND last_status != 'INDEXED'
                    """,
                    (domain_id, cutoff),
                )
            return c.fetchone()[0]


def main():
    """Main function to check indexing status of known URLs."""
    logger.info("Starting IndexAuto API process")

    try:
        db = DatabaseManager(DATABASE_PATH)
        domain = db.get_domain()
        if not domain:
            logger.error("No domain configured")
            return 1
        gsc_client = GoogleSearchConsoleClient(
            SERVICE_ACCOUNT_FILE, domain["gsc_property"]
        )
    except Exception as e:
        logger.error(f"Failed to initialize components: {e}")
        return 1

    urls_to_process = db.get_non_indexed_urls(domain["id"])
    logger.info(f"Found {len(urls_to_process)} URLs to process for {domain['label']}")

    if not urls_to_process:
        logger.info("No URLs to process")
        return 0

    stats = {"processed": 0, "indexed": 0, "not_indexed": 0, "errors": 0}

    for i, url_data in enumerate(urls_to_process, 1):
        url = url_data["url"]
        logger.info(f"[{i}/{len(urls_to_process)}] Processing: {url}")

        status = None
        retry_count = 0
        max_retries = 3

        while status is None and retry_count < max_retries:
            status = gsc_client.check_url_indexing(url)
            if status is None:
                retry_count += 1
                if retry_count < max_retries:
                    logger.info(
                        f"Retrying in 5 seconds... (attempt {retry_count + 1}/{max_retries})"
                    )
                    time.sleep(5)
                else:
                    logger.warning(
                        f"Failed to get status for {url} after {max_retries} attempts"
                    )
                    stats["errors"] += 1
                    db.update_url_status(url, "ERROR")
                    break

        if status is None:
            continue

        stats["processed"] += 1

        if status == "INDEXED":
            logger.info(f"URL is already indexed: {url}")
            db.update_url_status(url, "INDEXED")
            stats["indexed"] += 1
        elif status == "NOT_INDEXED":
            logger.warning(f"URL is NOT indexed: {url}")
            db.update_url_status(url, "NOT_INDEXED")
            stats["not_indexed"] += 1
        else:
            logger.info(f"URL status is {status}: {url}")
            db.update_url_status(url, status or "ERROR")
            stats["errors"] += 1

        if i < len(urls_to_process):
            time.sleep(1)

    logger.info("=== Audit Complete ===")
    logger.info(f"Processed: {stats['processed']}")
    logger.info(f"Indexed: {stats['indexed']}")
    logger.info(f"Not Indexed: {stats['not_indexed']}")
    logger.info(f"Errors: {stats['errors']}")

    return 0 if stats["errors"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
