#!/usr/bin/env python3
# Copyright 2024-2026 AlexB-fr
# SPDX-License-Identifier: Apache-2.0
# Original source: https://github.com/AlexB-fr/IndexAuto
"""
Récupère le sitemap d'un domaine, audite ses URLs via l'API Google Search Console
et met à jour indexing.db avec les résultats.

Usage:
    python fetch_and_audit.py [--domain-id ID] [--limit N]
"""

import argparse
import logging
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from google.oauth2 import service_account
from googleapiclient import discovery
from googleapiclient.errors import HttpError

from domain_utils import filter_urls_for_domain, property_host
from gsc_indexer_api import DatabaseManager
from sitemap_utils import fetch_sitemap_urls

BASE_DIR = Path(__file__).resolve().parent

# Config
SERVICE_ACCOUNT_FILE = str(BASE_DIR / "service-account-key.json")
DATABASE_PATH = str(BASE_DIR / "indexing.db")
DELAY_BETWEEN_REQUESTS = 0.3
MAX_WORKERS = 4

from logging.handlers import RotatingFileHandler

LOG_FILE = str(BASE_DIR / "audit_quotidien.log")
handler = RotatingFileHandler(
    LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
)
handler.setFormatter(
    logging.Formatter(
        "%(asctime)s - %(levelname)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
)
handler.setLevel(logging.INFO)

console = logging.StreamHandler(sys.stdout)
console.setFormatter(
    logging.Formatter(
        "%(asctime)s - %(levelname)s - %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
)
console.setLevel(logging.INFO)

logging.basicConfig(level=logging.INFO, handlers=[handler, console])
logger = logging.getLogger("fetch_audit")


def get_gsc_client():
    creds = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE,
        scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
    )
    return discovery.build("searchconsole", "v1", credentials=creds)


def check_url(client, url, site_url):
    try:
        body = {
            "inspectionUrl": url,
            "siteUrl": site_url,
            "languageCode": "en-US",
        }
        response = client.urlInspection().index().inspect(body=body).execute()
        result = response.get("inspectionResult", {})
        index_status = result.get("indexStatusResult", {})
        coverage = (index_status.get("coverageState") or "").lower()

        if "indexed" in coverage and "not indexed" not in coverage:
            return "INDEXED"
        return "NOT_INDEXED"
    except HttpError as e:
        if e.status_code == 404:
            return "NOT_INDEXED"
        if e.status_code in (429, 500, 502, 503, 504):
            logger.warning(f"Erreur {e.status_code} pour {url}, va réessayer")
            return None
        logger.error(f"Erreur HTTP {e.status_code} pour {url}: {e}")
        return None
    except Exception as e:
        logger.error(f"Erreur inattendue pour {url}: {e}")
        return None


def init_database(db_path):
    DatabaseManager(db_path)  # creates/migrates schema
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA busy_timeout=10000")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.OperationalError:
        pass
    return conn


def parse_args():
    parser = argparse.ArgumentParser(description="Audit d'indexation IndexAuto")
    parser.add_argument(
        "--domain-id", type=int, default=None, help="ID du domaine à auditer"
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Limiter le nombre d'URLs auditées"
    )
    return parser.parse_args()


def main():
    args = parse_args()
    db = DatabaseManager(DATABASE_PATH)
    domain = db.get_domain(args.domain_id)
    if not domain:
        logger.error("Aucun domaine configuré")
        sys.exit(1)

    domain_id = int(domain["id"])
    site_url = domain["gsc_property"]
    sitemap_url = domain.get("sitemap_url")
    logger.info(
        f"Domaine: {domain.get('label') or domain.get('host')} "
        f"({site_url}) | sitemap: {sitemap_url}"
    )

    if not sitemap_url:
        logger.error("Aucun sitemap configuré pour ce domaine")
        sys.exit(1)

    # 1. Récupérer les URLs depuis le sitemap
    try:
        sitemap_urls = fetch_sitemap_urls(sitemap_url, timeout=30)
    except Exception as e:
        logger.error(f"Impossible de lire le sitemap {sitemap_url}: {e}")
        sys.exit(1)
    sitemap_urls = filter_urls_for_domain(sitemap_urls, property_host(site_url))
    if not sitemap_urls:
        logger.error("Aucune URL récupérée depuis le sitemap")
        sys.exit(1)

    # 2. Initialiser la base de données
    conn = init_database(DATABASE_PATH)
    c = conn.cursor()

    existing = set()
    for row in c.execute("SELECT url FROM urls WHERE domain_id = ?", (domain_id,)):
        existing.add(row[0])

    new_urls = [u for u in sitemap_urls if u not in existing]
    for url in new_urls:
        c.execute(
            "INSERT OR IGNORE INTO urls (url, domain_id, last_status) VALUES (?, ?, ?)",
            (url, domain_id, "PENDING"),
        )
    conn.commit()
    logger.info(
        f"DB: {len(existing)} existantes, {len(new_urls)} nouvelles ajoutées "
        f"pour le domaine {domain_id}"
    )

    # 3. Auditer les URLs du domaine
    client = get_gsc_client()

    all_urls = [
        row[0]
        for row in c.execute(
            "SELECT url FROM urls WHERE domain_id = ? ORDER BY url", (domain_id,)
        )
    ]
    if args.limit:
        all_urls = all_urls[: args.limit]
    logger.info(
        f"Audit de {len(all_urls)} URLs via GSC API "
        f"(parallèle, {MAX_WORKERS} workers)..."
    )

    indexed = 0
    not_indexed = 0
    errors = 0
    done = 0
    now = datetime.now().isoformat()
    _thread_local = threading.local()

    def check_one(url):
        if not hasattr(_thread_local, "client"):
            _thread_local.client = get_gsc_client()
        worker_client = _thread_local.client
        status = check_url(worker_client, url, site_url)
        if status is None:
            time.sleep(3)
            status = check_url(worker_client, url, site_url)
        return url, status if status else "ERROR"

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(check_one, url) for url in all_urls]
        for future in as_completed(futures):
            url, status = future.result()
            done += 1
            if status == "INDEXED":
                indexed += 1
            elif status == "ERROR":
                errors += 1
            else:
                not_indexed += 1

            c.execute(
                "UPDATE urls SET last_status=?, last_checked_date=? "
                "WHERE url=? AND domain_id=?",
                (status, now, url, domain_id),
            )

            if done % 10 == 0 or done == len(all_urls):
                conn.commit()
                pct = done / len(all_urls) * 100 if all_urls else 100
                logger.info(
                    f"Progression: {done}/{len(all_urls)} ({pct:.0f}%) - "
                    f"Indexés: {indexed} | Non indexés: {not_indexed} | Erreurs: {errors}"
                )

            time.sleep(DELAY_BETWEEN_REQUESTS)

    conn.commit()
    conn.close()

    logger.info("=" * 50)
    logger.info("AUDIT TERMINÉ")
    logger.info(f"Domaine:    {domain.get('label') or domain.get('host')}")
    logger.info(f"Total URLs: {len(all_urls)}")
    logger.info(f"Indexés:    {indexed}")
    logger.info(f"Non indexés: {not_indexed}")
    logger.info(f"Erreurs:    {errors}")
    logger.info(f"DB mise à jour: {DATABASE_PATH}")
    logger.info("=" * 50)

    db.update_domain_last_audit(domain_id)

    reset_count = db.reset_stale_submissions(72, domain_id)
    if reset_count:
        logger.info(f"Soumissions obsolètes réinitialisées: {reset_count}")


if __name__ == "__main__":
    main()
