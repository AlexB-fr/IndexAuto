# Copyright 2024-2026 AlexB-fr
# SPDX-License-Identifier: Apache-2.0
# Original source: https://github.com/AlexB-fr/IndexAuto

import hashlib
import http.server
import json
import logging
import os
import re
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from domain_utils import (
    base_host,
    choose_property,
    discover_sitemap,
    filter_urls_for_domain,
    list_gsc_properties,
    match_properties,
    property_host,
    service_account_email,
)
from gsc_indexer_api import DatabaseManager, GoogleSearchConsoleClient
from sitemap_utils import fetch_sitemap_urls

BASE_DIR = Path(__file__).resolve().parent

AUDIT_SCRIPT_PATH = str(BASE_DIR / "fetch_and_audit.py")
DATABASE_PATH = str(BASE_DIR / "indexing.db")
LOG_PATH = str(BASE_DIR / "debug_web_interface.log")
PRIORITIES_PATH = str(BASE_DIR / "priorities.json")
PRIORITIES_DIR = str(BASE_DIR / "priorities")
SERVICE_ACCOUNT_FILE = str(BASE_DIR / "service-account-key.json")
DEFAULT_DAILY_LIMIT = 12

logging.basicConfig(
    filename=LOG_PATH,
    level=logging.DEBUG,
    format="%(asctime)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


_PRIORITIES_LOCK = threading.Lock()
_priorities_state = {}
_priorities_meta = {}


def _clear_priorities(domain_id: int):
    conn = sqlite3.connect(DATABASE_PATH)
    conn.execute("PRAGMA busy_timeout=10000")
    try:
        with conn:
            conn.execute("DELETE FROM url_priorities WHERE domain_id = ?", (domain_id,))
    finally:
        conn.close()


def _as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("1", "true", "yes", "oui", "ordered", "ordre"):
            return True
        if v in ("0", "false", "no", "non", "unordered", "sans ordre", ""):
            return False
    return default


def _as_positive_int(value, default=None):
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return v if v > 0 else default


def _parse_priorities_data(data, default_daily_limit=DEFAULT_DAILY_LIMIT):
    """Normalize priorities.json content into DB rows + metadata.

    Returns (rows, meta). Each row:
      (url, priority, reason, source, group_id, group_label, group_rank,
       url_rank, ordered)
    created_at/updated_at are added by the caller.
    """
    if isinstance(data, list):
        top_source = ""
        top_reason = ""
        top_ordered = False
        daily_limit = default_daily_limit
        generated_at = None
        raw_groups = [{"urls": data}]
    elif isinstance(data, dict):
        top_source = str(data.get("source") or "")
        top_reason = str(data.get("reason") or "")
        top_ordered = _as_bool(data.get("ordered"), False)
        daily_limit = _as_positive_int(data.get("daily_limit"), default_daily_limit)
        generated_at = data.get("generated_at")
        if "groups" in data:
            raw = data.get("groups")
            if isinstance(raw, dict):
                expanded = []
                for key, val in raw.items():
                    if isinstance(val, dict):
                        g = dict(val)
                        g.setdefault("label", str(key))
                        g.setdefault("id", str(key))
                    elif isinstance(val, list):
                        g = {"label": str(key), "id": str(key), "urls": val}
                    else:
                        raise ValueError(f"groupe '{key}': liste ou objet attendu")
                    expanded.append(g)
                raw_groups = expanded
            elif isinstance(raw, list):
                raw_groups = raw
            else:
                raise ValueError("'groups' doit etre une liste ou un objet")
        elif "items" in data:
            items = data.get("items")
            if not isinstance(items, list):
                raise ValueError("'items' doit etre une liste")
            raw_groups = [
                {
                    "id": "items",
                    "label": "",
                    "urls": items,
                    "ordered": top_ordered,
                    "_legacy": True,
                }
            ]
        elif "urls" in data:
            raw_groups = [
                {
                    "id": data.get("id") or "g1",
                    "label": data.get("label") or "",
                    "urls": data.get("urls"),
                    "ordered": data.get("ordered", top_ordered),
                }
            ]
        else:
            raise ValueError("format attendu: liste, 'items', 'urls' ou 'groups'")
    else:
        raise ValueError("format attendu: liste ou objet JSON")

    parsed_groups = []
    for idx, raw in enumerate(raw_groups):
        if isinstance(raw, list):
            raw = {"urls": raw}
        if not isinstance(raw, dict):
            raise ValueError(f"groupe #{idx + 1}: objet ou liste attendu")
        is_legacy = bool(raw.get("_legacy"))
        urls_raw = raw.get("urls")
        if urls_raw is None and is_legacy:
            urls_raw = raw.get("items")
        if not isinstance(urls_raw, list):
            raise ValueError(f"groupe #{idx + 1}: 'urls' doit etre une liste")
        label = str(raw.get("label") or raw.get("name") or raw.get("title") or "")
        gid = str(raw.get("id") or raw.get("slug") or f"g{idx + 1}")
        gsource = str(raw.get("source") or top_source)
        greason = str(raw.get("reason") or top_reason)
        ordered = _as_bool(raw.get("ordered"), top_ordered)
        order_raw = raw.get("order", raw.get("rank"))
        explicit_order = None
        if order_raw is not None:
            try:
                explicit_order = int(order_raw)
            except (TypeError, ValueError):
                explicit_order = None

        items = []
        for item in urls_raw:
            if isinstance(item, str):
                url = item.strip()
                if not url:
                    continue
                items.append(
                    {
                        "url": url,
                        "reason": greason,
                        "source": gsource,
                        "priority": 1,
                    }
                )
            elif isinstance(item, dict):
                url = str(item.get("url") or "").strip()
                if not url:
                    continue
                prio = _as_positive_int(item.get("priority"), 1) or 1
                items.append(
                    {
                        "url": url,
                        "reason": str(item.get("reason") or greason),
                        "source": str(item.get("source") or gsource),
                        "priority": prio,
                    }
                )
        if not items:
            continue
        if is_legacy and len({it["priority"] for it in items}) > 1:
            ordered = True
        parsed_groups.append(
            {
                "idx": idx,
                "id": gid,
                "label": label,
                "source": gsource,
                "ordered": ordered,
                "explicit_order": None if is_legacy else explicit_order,
                "items": items,
                "legacy": is_legacy,
            }
        )

    has_explicit_order = any(g["explicit_order"] is not None for g in parsed_groups)
    parsed_groups.sort(
        key=lambda g: (
            g["explicit_order"]
            if g["explicit_order"] is not None
            else (10**9 if has_explicit_order else g["idx"]),
            g["idx"],
        )
    )

    rows = []
    seen = set()
    for g_rank, g in enumerate(parsed_groups, 1):
        legacy_priority_values = {it["priority"] for it in g["items"]}
        use_legacy_priority = g["legacy"] and len(legacy_priority_values) > 1
        pos = 0
        for it in g["items"]:
            url = it["url"]
            if url in seen:
                continue
            seen.add(url)
            pos += 1
            if g["legacy"]:
                priority = it["priority"]
                if g["ordered"]:
                    url_rank = it["priority"] if use_legacy_priority else pos
                else:
                    url_rank = None
            else:
                priority = g_rank
                url_rank = pos if g["ordered"] else None
            rows.append(
                (
                    url,
                    priority,
                    it["reason"],
                    it["source"],
                    g["id"],
                    g["label"],
                    g_rank,
                    url_rank,
                    1 if g["ordered"] else 0,
                )
            )

    meta = {
        "daily_limit": daily_limit,
        "source": top_source
        or next((g["source"] for g in parsed_groups if g["source"]), ""),
        "generated_at": str(generated_at) if generated_at else None,
        "groups": len(parsed_groups),
        "items": len(rows),
    }
    return rows, meta


def _default_priority_meta(domain):
    return {
        "daily_limit": int(domain.get("daily_limit") or DEFAULT_DAILY_LIMIT),
        "source": "",
        "generated_at": None,
        "groups": 0,
        "items": 0,
    }


def _domain_priority_path(domain):
    safe_host = re.sub(r"[^a-z0-9._-]+", "_", str(domain.get("host") or "").lower())
    return os.path.join(PRIORITIES_DIR, safe_host + ".json")


def _is_default_domain(domain):
    """The first domain (id 1) may use the legacy root priorities.json fallback."""
    return int(domain.get("id") or 0) == 1


def _sync_priorities_for_domain(domain):
    """Mirror the domain's priorities file into url_priorities when it changes."""
    domain_id = int(domain["id"])
    with _PRIORITIES_LOCK:
        try:
            path = _domain_priority_path(domain)
            if (
                not os.path.exists(path)
                and _is_default_domain(domain)
                and os.path.exists(PRIORITIES_PATH)
            ):
                path = PRIORITIES_PATH

            state = _priorities_state.setdefault(
                domain_id, {"path": path, "hash": None, "absent": False}
            )
            if state["path"] != path:
                state.update({"path": path, "hash": None, "absent": False})

            if not os.path.exists(path):
                if not state["absent"]:
                    _clear_priorities(domain_id)
                    state["absent"] = True
                    state["hash"] = None
                    logging.info(
                        f"Priorities file absent for {domain.get('label')}; cleared"
                    )
                _priorities_meta[domain_id] = _default_priority_meta(domain)
                return

            with open(path, "rb") as f:
                raw = f.read()
            file_hash = hashlib.sha256(raw).hexdigest()
            if file_hash == state["hash"]:
                return

            try:
                data = json.loads(raw.decode("utf-8-sig"))
                rows, meta = _parse_priorities_data(
                    data, int(domain.get("daily_limit") or DEFAULT_DAILY_LIMIT)
                )
            except Exception as e:
                logging.error(f"Priorities file invalid ({path}): {e}")
                state["hash"] = file_hash
                return

            now = datetime.now().isoformat(timespec="seconds")
            updated = meta["generated_at"] or now
            db_rows = [
                (
                    domain_id,
                    url,
                    priority,
                    reason,
                    source,
                    now,
                    updated,
                    group_id,
                    group_label,
                    group_rank,
                    url_rank,
                    ordered,
                )
                for (
                    url,
                    priority,
                    reason,
                    source,
                    group_id,
                    group_label,
                    group_rank,
                    url_rank,
                    ordered,
                ) in rows
            ]

            conn = sqlite3.connect(DATABASE_PATH)
            conn.execute("PRAGMA busy_timeout=10000")
            try:
                with conn:
                    conn.execute(
                        "DELETE FROM url_priorities WHERE domain_id = ?", (domain_id,)
                    )
                    conn.executemany(
                        "INSERT OR REPLACE INTO url_priorities "
                        "(domain_id, url, priority, reason, source, created_at, "
                        " updated_at, group_id, group_label, group_rank, url_rank, ordered) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        db_rows,
                    )
            finally:
                conn.close()
            state["hash"] = file_hash
            state["absent"] = False
            _priorities_meta[domain_id] = meta
            logging.info(
                f"Priorities synced for {domain.get('label')} from {path}: "
                f"{len(db_rows)} item(s), {meta['groups']} group(s) "
                f"(daily_limit={meta['daily_limit']})"
            )
        except Exception as e:
            logging.error(f"Priorities sync failed for {domain.get('label')}: {e}")


def _init_db():
    try:
        DatabaseManager(DATABASE_PATH)
        logging.info("DB initialized")
    except Exception as e:
        logging.error(f"DB init error: {e}")


_init_db()

status = {
    "running": False,
    "complete": False,
    "output": ["Ready..."],
    "error": None,
    "domain_id": None,
}


def safe_write(handler, data):
    try:
        handler.wfile.write(data)
        handler.wfile.flush()
        return True
    except Exception as e:
        logging.error(f"write error: {e}")
        return False


def _find_domain_for_url(db, url):
    try:
        url_host = (urlparse(url).hostname or "").lower()
    except Exception:
        return None
    for domain in db.get_domains():
        if base_host(domain.get("host") or "") == base_host(url_host):
            return domain
    return None


class IndexAutoHandler(http.server.BaseHTTPRequestHandler):
    def _send_json(self, data, code=200):
        try:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            safe_write(self, body)
        except Exception as e:
            logging.error(f"_send_json error: {e}")

    def _send_html(self, html, code=200):
        try:
            body = html.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            safe_write(self, body)
        except Exception as e:
            logging.error(f"_send_html error: {e}")

    def _send_static(self, path):
        try:
            path = path.split("?")[0].split("#")[0]
            file_path = Path(__file__).parent / path.lstrip("/")
            ext = path.rsplit(".", 1)[-1] if "." in path else ""
            mime = {
                "css": "text/css",
                "js": "application/javascript",
                "png": "image/png",
                "ico": "image/x-icon",
            }
            content = file_path.read_bytes()
            self.send_response(200)
            self.send_header("Content-type", mime.get(ext, "application/octet-stream"))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            safe_write(self, content)
        except FileNotFoundError:
            self.send_error(404)
        except Exception as e:
            logging.error(f"_send_static error: {e}")
            self.send_error(500)

    def do_GET(self):
        try:
            if self.path == "/":
                self._serve_index()
            elif self.path == "/status":
                self._serve_status()
            elif self.path.startswith("/api/domains"):
                self._serve_domains()
            elif self.path.startswith("/api/urls"):
                self._serve_urls()
            elif self.path.startswith("/api/inspect?"):
                self._serve_inspect()
            elif self.path.startswith("/api/"):
                self._send_json({"error": "not found"}, 404)
            elif self.path.startswith("/static/"):
                self._send_static(self.path)
            else:
                self.send_error(404)
        except BrokenPipeError:
            pass
        except ConnectionResetError:
            pass
        except Exception as e:
            logging.error(f"do_GET: {self.path} -> {e}")
            try:
                self.send_error(500)
            except Exception:
                pass

    def do_POST(self):
        try:
            if self.path == "/run":
                self._trigger_audit()
            elif self.path == "/api/domains":
                self._create_domain()
            elif self.path in (
                "/api/track-inspect",
                "/api/track-submit",
                "/api/track-reset",
            ):
                self._track(self.path)
            elif self.path == "/api/track-reset-all":
                self._track_reset_all()
            elif self.path == "/api/reset-stale":
                self._reset_stale()
            else:
                self._send_json({"error": "not found"}, 404)
        except BrokenPipeError:
            pass
        except ConnectionResetError:
            pass
        except Exception as e:
            logging.error(f"do_POST: {self.path} -> {e}")
            try:
                self.send_error(500)
            except Exception:
                pass

    def _read_body(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length).decode("utf-8") if length else "{}"
            return json.loads(body)
        except Exception:
            return {}

    def _serve_index(self):
        html = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>IndexAuto</title>
<link rel="stylesheet" href="/static/style.css?v=6">
</head>
<body>
<div class="card">
<div id="connBar"></div>
<div class="header">
<div><h1>IndexAuto</h1><div class="sub" id="domainLabel">Chargement...</div></div>
<div class="header-actions">
<select id="domainSelect" class="domain-select" title="Domaine"></select>
<button id="addDomainBtn" class="hdr-btn">\uff0b Domaine</button>
<button onclick="location.reload()" class="hdr-btn">\u27f3 Actualiser</button>
</div>
</div>
<div class="tabs">
<button class="tab active" onclick="showTab('urls')">Liste des URLs</button>
<button class="tab" onclick="showTab('audit')">Audit complet</button>
</div>
<div id="tab-urls">
<div class="stats" id="stats">Chargement...</div>
<div class="filter-bar">
<label><input type="checkbox" id="filterNotIdx"> Afficher uniquement les non index\u00e9es</label>
<label><input type="checkbox" id="filterPriority"> \u2605 Prioritaires uniquement</label>
<button class="reset-stale-btn" id="resetStaleBtn">\u23f0 Reset soumissions &gt;72h</button>
</div>
<div class="urls-wrap" id="urlsList"></div>
</div>
<div id="tab-audit" style="display:none">
<div class="verif-section">
<p style="font-size:13px;color:#555;margin-bottom:12px">Lance un audit complet des URLs du domaine s\u00e9lectionn\u00e9 via l'API GSC.</p>
<button class="verif-btn" id="runBtn">Lancer l'audit complet</button>
<div class="verif-output" id="verifOutput"></div>
</div>
</div>
</div>
<div id="msgInfo" class="msg-info"><p>Cliquez sur <strong>Inspect</strong> pour ouvrir l'outil d'inspection Google</p></div>
<div id="domainModal" class="modal-backdrop" style="display:none">
<div class="modal">
<h2>Ajouter un domaine</h2>
<p class="modal-help">Le compte de service doit d\u00e9j\u00e0 avoir acc\u00e8s \u00e0 la propri\u00e9t\u00e9 Search Console.<br>Compte : <code id="saEmail"></code></p>
<label>Domaine *<input id="newDomain" placeholder="ex. exemple.com" autocomplete="off"></label>
<label>Nom affich\u00e9<input id="newLabel" placeholder="optionnel"></label>
<label>Sitemap<input id="newSitemap" placeholder="d\u00e9tection automatique"></label>
<label>Limite quotidienne<input id="newDailyLimit" type="number" min="1" value="12"></label>
<div id="domainFormMsg" class="modal-msg"></div>
<div class="modal-actions">
<button id="createDomainBtn" class="verif-btn">Ajouter le domaine</button>
<button id="cancelDomainBtn" class="hdr-btn">Annuler</button>
</div>
</div>
</div>
<script src="/static/script.js?v=6"></script>
</body>
</html>"""
        self._send_html(html)

    def _serve_status(self):
        self._send_json(
            {
                "running": status["running"],
                "complete": status["complete"],
                "output": status["output"][-50:],
                "error": status["error"],
                "domain_id": status["domain_id"],
            }
        )

    def _serve_domains(self):
        try:
            db = DatabaseManager(DATABASE_PATH)
            domains = db.get_domains()
            default_domain = db.get_domain()
            self._send_json(
                {
                    "domains": domains,
                    "total": len(domains),
                    "default_domain_id": default_domain["id"]
                    if default_domain
                    else None,
                    "service_account_email": service_account_email(
                        SERVICE_ACCOUNT_FILE
                    ),
                }
            )
        except Exception as e:
            logging.error(f"_serve_domains: {e}")
            self._send_json({"error": str(e)[:200], "domains": []}, 500)

    def _serve_urls(self):
        try:
            db = DatabaseManager(DATABASE_PATH)
            qs = parse_qs(urlparse(self.path).query)
            domain_id = _as_positive_int(qs.get("domain_id", [None])[0], None)
            domain = db.get_domain(domain_id)
            if not domain:
                self._send_json({"error": "Domaine introuvable", "urls": []}, 404)
                return

            _sync_priorities_for_domain(domain)
            urls = db.get_all_urls(int(domain["id"]))
            today = datetime.now().date().isoformat()
            submitted_today = sum(
                1
                for u in urls
                if str(u.get("manual_submitted_at") or "").startswith(today)
            )
            meta = _priorities_meta.get(
                int(domain["id"]), _default_priority_meta(domain)
            )
            priority_count, priority_groups = db.count_priorities(int(domain["id"]))
            self._send_json(
                {
                    "urls": urls,
                    "total": len(urls),
                    "domain": domain,
                    "daily_limit": meta["daily_limit"],
                    "submitted_today": submitted_today,
                    "priorities_source": meta["source"],
                    "priorities_generated_at": meta["generated_at"],
                    "priority_groups": priority_groups,
                    "priority_count": priority_count,
                }
            )
        except Exception as e:
            logging.error(f"_serve_urls: {e}")
            self._send_json({"error": str(e)[:200], "urls": [], "total": 0})

    def _serve_inspect(self):
        qs = parse_qs(urlparse(self.path).query)
        url = qs.get("url", [None])[0]
        if not url:
            self._send_json({"error": "Param\u00e8tre url manquant"}, 400)
            return
        try:
            db = DatabaseManager(DATABASE_PATH)
            domain_id = _as_positive_int(qs.get("domain_id", [None])[0], None)
            domain = (
                db.get_domain(domain_id)
                if domain_id
                else _find_domain_for_url(db, url)
            )
            if not domain:
                self._send_json({"error": "Domaine introuvable pour cette URL"}, 400)
                return
            client = GoogleSearchConsoleClient(
                SERVICE_ACCOUNT_FILE, domain["gsc_property"]
            )
            result = client.inspect_url(url)
            self._send_json(result)
        except Exception as e:
            logging.error(f"Inspect {url}: {e}")
            fallback = GoogleSearchConsoleClient._build_inspection_link()
            self._send_json(
                {
                    "status": "ERROR",
                    "inspection_link": fallback,
                    "coverage_state": None,
                }
            )

    def _create_domain(self):
        data = self._read_body()
        raw_domain = str(
            data.get("domain") or data.get("host") or data.get("url") or ""
        ).strip()
        if not raw_domain:
            self._send_json({"error": "Domaine manquant"}, 400)
            return

        try:
            sites = list_gsc_properties(SERVICE_ACCOUNT_FILE)
        except Exception as e:
            logging.error(f"GSC properties: {e}")
            self._send_json(
                {"error": f"Impossible de contacter Search Console: {str(e)[:200]}"},
                502,
            )
            return

        requested_property = str(data.get("gsc_property") or "").strip()
        candidates = match_properties(raw_domain, sites)
        if requested_property:
            available = [str(s.get("siteUrl") or "") for s in sites]
            if requested_property not in available:
                self._send_json(
                    {
                        "error": "Cette propri\u00e9t\u00e9 GSC n'est pas accessible au compte de service",
                        "service_account_email": service_account_email(
                            SERVICE_ACCOUNT_FILE
                        ),
                    },
                    400,
                )
                return
            property_url = requested_property
        elif candidates:
            property_url = str(candidates[0].get("siteUrl") or "")
        else:
            email = service_account_email(SERVICE_ACCOUNT_FILE)
            self._send_json(
                {
                    "error": (
                        "Aucune propri\u00e9t\u00e9 GSC trouv\u00e9e pour ce domaine. "
                        f"Ajoutez {email} comme utilisateur de la propri\u00e9t\u00e9 "
                        "dans Search Console, puis r\u00e9essayez."
                    ),
                    "service_account_email": email,
                },
                400,
            )
            return

        host = property_host(property_url)
        if not host:
            self._send_json({"error": "Propri\u00e9t\u00e9 GSC invalide"}, 400)
            return

        db = DatabaseManager(DATABASE_PATH)
        for existing in db.get_domains():
            if str(existing.get("host") or "").lower() == host.lower():
                self._send_json(
                    {"error": f"Le domaine {host} est d\u00e9j\u00e0 configur\u00e9"},
                    409,
                )
                return
            if str(existing.get("gsc_property") or "") == property_url:
                self._send_json(
                    {"error": "Cette propri\u00e9t\u00e9 GSC est d\u00e9j\u00e0 configur\u00e9e"},
                    409,
                )
                return

        label = str(data.get("label") or "").strip() or base_host(host)
        daily_limit = _as_positive_int(data.get("daily_limit"), DEFAULT_DAILY_LIMIT)
        sitemap_url = str(data.get("sitemap_url") or "").strip()
        urls = []

        try:
            if sitemap_url:
                urls = fetch_sitemap_urls(sitemap_url, timeout=20)
                urls = filter_urls_for_domain(urls, host)
            else:
                found = discover_sitemap(property_url, host, SERVICE_ACCOUNT_FILE)
                if found:
                    sitemap_url = found["url"]
                    urls = found["urls"]
        except Exception as e:
            logging.warning(f"Sitemap for {host}: {e}")
            urls = []

        if not urls:
            self._send_json(
                {
                    "error": (
                        "Sitemap introuvable ou vide. Renseignez un sitemap "
                        "manuellement ou v\u00e9rifiez robots.txt."
                    )
                },
                400,
            )
            return

        try:
            domain_id = db.add_domain(
                host, label, property_url, sitemap_url, daily_limit
            )
            added = db.import_urls(domain_id, urls)
        except sqlite3.IntegrityError as e:
            self._send_json({"error": f"Domaine d\u00e9j\u00e0 existant: {e}"}, 409)
            return
        except Exception as e:
            logging.error(f"Create domain {host}: {e}")
            self._send_json({"error": str(e)[:200]}, 500)
            return

        domain = db.get_domain(domain_id)
        logging.info(
            f"Domain added: {host} ({property_url}) | "
            f"{added} URLs imported from {sitemap_url}"
        )
        self._send_json(
            {
                "success": True,
                "domain": domain,
                "imported": added,
                "sitemap_url": sitemap_url,
                "sitemap_total": len(urls),
            }
        )

    def _track(self, path):
        data = self._read_body()
        url = data.get("url", "")
        if not url:
            self._send_json({"error": "URL manquante"}, 400)
            return
        db = DatabaseManager(DATABASE_PATH)
        try:
            if path == "/api/track-inspect":
                db.mark_inspected(url)
            elif path == "/api/track-submit":
                db.mark_submitted(url)
            elif path == "/api/track-reset":
                db.mark_reset(url)
            self._send_json({"success": True})
        except Exception as e:
            logging.error(f"_track {path}: {e}")
            self._send_json({"error": str(e)[:200]}, 500)

    def _track_reset_all(self):
        try:
            data = self._read_body()
            domain_id = _as_positive_int(data.get("domain_id"), None)
            conn = sqlite3.connect(DATABASE_PATH)
            conn.execute("PRAGMA busy_timeout=10000")
            if domain_id:
                c = conn.execute(
                    "UPDATE urls SET manual_inspected_at=NULL, "
                    "manual_submitted_at=NULL WHERE domain_id=? AND "
                    "manual_inspected_at IS NOT NULL AND manual_submitted_at IS NULL",
                    (domain_id,),
                )
            else:
                c = conn.execute(
                    "UPDATE urls SET manual_inspected_at=NULL, "
                    "manual_submitted_at=NULL WHERE manual_inspected_at IS NOT NULL "
                    "AND manual_submitted_at IS NULL"
                )
            count = c.rowcount
            conn.commit()
            conn.close()
            self._send_json({"success": True, "reset_count": count})
        except Exception as e:
            self._send_json({"error": str(e)[:200]}, 500)

    def _reset_stale(self):
        try:
            data = self._read_body()
            domain_id = _as_positive_int(data.get("domain_id"), None)
            db = DatabaseManager(DATABASE_PATH)
            count = db.reset_stale_submissions(72, domain_id)
            self._send_json({"success": True, "reset_count": count})
        except Exception as e:
            self._send_json({"error": str(e)[:200]}, 500)

    def _trigger_audit(self):
        global status
        if status["running"]:
            self._send_json({"error": "Audit d\u00e9j\u00e0 en cours"}, 429)
            return
        data = self._read_body()
        domain_id = _as_positive_int(data.get("domain_id"), None)
        db = DatabaseManager(DATABASE_PATH)
        domain = db.get_domain(domain_id)
        if not domain:
            self._send_json({"error": "Domaine introuvable"}, 400)
            return
        status["running"] = True
        status["complete"] = False
        status["domain_id"] = domain["id"]
        status["output"] = [
            "=== IndexAuto - Audit GSC ===",
            f"Domaine: {domain.get('label') or domain.get('host')}",
            "D\u00e9marrage...",
        ]
        status["error"] = None
        thread = threading.Thread(
            target=self._run_audit, args=(int(domain["id"]),), daemon=True
        )
        thread.start()
        self._send_json({"status": "started", "domain_id": domain["id"]})

    def _run_audit(self, domain_id):
        global status
        try:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    AUDIT_SCRIPT_PATH,
                    "--domain-id",
                    str(domain_id),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                universal_newlines=True,
                bufsize=1,
            )
            for line in iter(proc.stdout.readline, ""):
                if line:
                    status["output"].append(line.rstrip("\n\r"))
                    if len(status["output"]) > 100:
                        status["output"] = status["output"][-100:]
            proc.wait()
            if proc.returncode == 0:
                status["output"].append("\n\u2705 Audit termin\u00e9")
            else:
                status["error"] = f"Code retour: {proc.returncode}"
        except Exception as e:
            status["error"] = str(e)
        finally:
            status["running"] = False
            status["complete"] = True

    def log_message(self, format, *args):
        logging.info(f"{self.client_address[0]} - {format % args}")


def main():
    os.chdir(BASE_DIR)
    port = 17999
    while True:
        try:
            with socketserver.ThreadingTCPServer(("", port), IndexAutoHandler) as httpd:
                httpd.allow_reuse_address = True
                httpd.timeout = 1
                with open("current_port.txt", "w") as f:
                    f.write(str(port))
                print(f"Serveur: http://localhost:{port}")
                httpd.serve_forever()
        except OSError as e:
            if "10048" in str(e) or "10013" in str(e):
                port += 1
                if port > 18018:
                    port = 17999
                time.sleep(1)
                continue
            logging.error(f"OS error: {e}")
            time.sleep(3)
        except Exception as e:
            logging.error(f"Server crashed: {e}")
            time.sleep(3)


if __name__ == "__main__":
    main()
