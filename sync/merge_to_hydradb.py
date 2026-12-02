"""Sync records from Merge's unified API into HydraDB knowledge."""

from __future__ import annotations

import hashlib
import json
import math
import os
import sys
import time
from dataclasses import dataclass
from typing import Any, Iterable

import requests

MERGE_BASE = "https://api.merge.dev/api"
HYDRADB_BASE = "https://api.hydradb.com"
MAX_ITEM_CHARS = 8000
MAX_ID_BYTES = 100  # HydraDB rejects the whole batch when one source id is longer
RETRIES = 4
MAX_WAIT_SECONDS = 30.0


@dataclass
class MergeConfig:
    api_key: str
    account_token: str
    base_url: str = MERGE_BASE


@dataclass
class HydraDBConfig:
    api_key: str
    database: str
    collection: str = ""
    base_url: str = HYDRADB_BASE


def _merge_headers(cfg: MergeConfig) -> dict[str, str]:
    """
    Build the Merge request headers.

    arg : cfg (MergeConfig) - Merge credentials.
    return : headers (dict) - Authorization and X-Account-Token headers.
    """
    return {
        "Authorization": f"Bearer {cfg.api_key}",
        "X-Account-Token": cfg.account_token,
    }


def _retry_wait(resp: requests.Response | None, attempt: int) -> float:
    """
    Pick how long to wait before the next try.

    arg : resp (requests.Response or None) - The failed response, or None after a network error.
    arg : attempt (int) - Zero-based number of the failed try.
    return : seconds (float) - Retry-After when it is a number of seconds, else 2**attempt; at most 30.
    """
    wait: float = 2**attempt
    if resp is not None:
        try:
            header = float(resp.headers.get("Retry-After") or wait)
        except ValueError:
            header = wait  # an HTTP-date Retry-After: use the backoff
        if math.isfinite(header):
            wait = header
    return min(max(wait, 0.0), MAX_WAIT_SECONDS)


def _request_with_retry(
    http: requests.Session,
    method: str,
    url: str,
    retries: int = RETRIES,
    **kwargs: Any,
) -> requests.Response:
    """
    Send a request, backing off on rate limits, server errors, and network errors.

    A 429, a 5xx, a timeout, or a dropped connection (also one cut in the middle
    of the response body; not a TLS error) is tried again, up to `retries` more
    times. Any other error status is raised at once. HydraDB ingest is safe to
    send again: each item has a stable id, so a repeat replaces the same source.

    arg : http (requests.Session) - Session used for the request.
    arg : method (string) - HTTP method.
    arg : url (string) - Absolute URL.
    arg : retries (int) - Maximum number of backoff retries.
    arg : kwargs (dict) - Passed to requests (headers, params, files, ...).
    return : response (requests.Response) - The successful response.
    """
    kwargs.setdefault("timeout", 30)
    for attempt in range(retries + 1):
        try:
            resp = http.request(method, url, **kwargs)
        except requests.exceptions.SSLError:
            raise  # a certificate problem does not go away on retry
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
            if attempt == retries:
                raise
            time.sleep(_retry_wait(None, attempt))
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt == retries:
                resp.raise_for_status()
            time.sleep(_retry_wait(resp, attempt))
            continue
        resp.raise_for_status()
        return resp
    raise RuntimeError("unreachable")


def fetch_records(
    cfg: MergeConfig,
    category: str,
    model: str,
    page_size: int = 100,
    modified_after: str | None = None,
    session: requests.Session | None = None,
) -> Iterable[dict[str, Any]]:
    """
    Yield every record of one Merge model, following cursor pagination.

    arg : cfg (MergeConfig) - Merge credentials.
    arg : category (string) - Merge vertical (ticketing, crm, hris, ats, ...).
    arg : model (string) - Plural object path (tickets, contacts, ...).
    arg : page_size (int) - Records per page.
    arg : modified_after (string or None) - ISO 8601 cutoff for an incremental pull.
    arg : session (requests.Session or None) - Optional reused session.
    return : records (iterable of dict) - One normalized record at a time.
    """
    http = session or requests.Session()
    url: str | None = f"{cfg.base_url}/{category}/v1/{model}"
    params: dict[str, Any] | None = {"page_size": page_size}
    if modified_after:
        params["modified_after"] = modified_after
    while url:
        resp = _request_with_retry(http, "GET", url, headers=_merge_headers(cfg), params=params)
        body = resp.json()
        for record in body.get("results", []):
            yield record
        url = body.get("next")
        params = None


def record_to_item(record: dict[str, Any], model: str) -> dict[str, Any]:
    """
    Map a Merge record to a HydraDB knowledge item.

    arg : record (dict) - A normalized Merge record.
    arg : model (string) - The model the record belongs to.
    return : item (dict) - A HydraDB knowledge item with a stable id.
    """
    rid = str(record.get("id") or record.get("remote_id") or "")
    source_id = f"merge-{model}-{rid}"
    if len(source_id.encode()) > MAX_ID_BYTES:
        digest = hashlib.sha256(source_id.encode()).hexdigest()[:40]
        source_id = f"merge-{model}-{digest}"
        if len(source_id.encode()) > MAX_ID_BYTES:
            source_id = f"merge-{digest}"
    title = (
        record.get("name")
        or record.get("subject")
        or record.get("title")
        or f"{model[:-1] if model.endswith('s') else model} {rid}"[:120]
    )
    body = record.get("description") or record.get("body") or ""
    text = f"{title}\n\n{body}".strip() if body else json.dumps(record, default=str)
    if len(text) > MAX_ITEM_CHARS:
        text = text[: MAX_ITEM_CHARS - 1] + "…"
    return {
        "id": source_id,
        "title": str(title)[:120],
        "content": {"text": text},
        "infer": True,
    }


def ingest_items(
    cfg: HydraDBConfig,
    items: list[dict[str, Any]],
    batch_size: int = 50,
    session: requests.Session | None = None,
) -> int:
    """
    Ingest knowledge items into HydraDB in batches.

    arg : cfg (HydraDBConfig) - HydraDB credentials and scope.
    arg : items (list of dict) - Knowledge items to store.
    arg : batch_size (int) - Items per ingest request.
    arg : session (requests.Session or None) - Optional reused session.
    return : sent (int) - Number of items accepted for ingestion.
    """
    http = session or requests.Session()
    sent = 0
    for start in range(0, len(items), batch_size):
        batch = items[start : start + batch_size]
        resp = _request_with_retry(
            http,
            "POST",
            f"{cfg.base_url}/context/ingest",
            headers={"Authorization": f"Bearer {cfg.api_key}", "API-Version": "2"},
            files={
                "tenant_id": (None, cfg.database),
                "sub_tenant_id": (None, cfg.collection),
                "type": (None, "knowledge"),
                "app_knowledge": (None, json.dumps(batch)),
            },
        )
        body = resp.json()
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        results = data.get("results", body.get("results"))
        if isinstance(results, list) and results:
            failed = [r for r in results if r.get("status") == "failed" or r.get("error") or r.get("error_code")]
            sent += len(batch) - len(failed)
            for r in failed:
                print(
                    f"HydraDB ingest skipped {r.get('id')}: {r.get('error') or r.get('error_code')}",
                    file=sys.stderr,
                )
        elif body.get("success", False):
            sent += len(batch)
        else:
            raise RuntimeError(f"HydraDB ingest failed: {body.get('error')}")
    return sent


def sync(
    merge: MergeConfig,
    hydradb: HydraDBConfig,
    category: str,
    model: str,
    modified_after: str | None = None,
) -> int:
    """
    Pull one Merge model and ingest it into HydraDB.

    arg : merge (MergeConfig) - Merge credentials.
    arg : hydradb (HydraDBConfig) - HydraDB credentials and scope.
    arg : category (string) - Merge vertical.
    arg : model (string) - Plural object path.
    arg : modified_after (string or None) - ISO 8601 cutoff for an incremental sync.
    return : synced (int) - Number of records ingested.
    """
    items = [
        record_to_item(r, model)
        for r in fetch_records(merge, category, model, modified_after=modified_after)
    ]
    return ingest_items(hydradb, items)


USAGE = """usage: merge-sync [category] [model]

Sync one Merge model into HydraDB knowledge. category and model default to
MERGE_CATEGORY / MERGE_MODEL, then ticketing / tickets.

Required environment: MERGE_API_KEY, MERGE_ACCOUNT_TOKEN, HYDRADB_API_KEY,
HYDRADB_DATABASE. Optional: HYDRADB_COLLECTION, MERGE_MODIFIED_AFTER.
"""

REQUIRED_ENV = ("MERGE_API_KEY", "MERGE_ACCOUNT_TOKEN", "HYDRADB_API_KEY", "HYDRADB_DATABASE")


def main() -> None:
    """
    Run a sync from environment variables and command-line arguments.

    return : none (None) - Prints the number of records synced. Exits 2 when a
        required environment variable is missing.
    """
    args = sys.argv[1:]
    if args and args[0] in ("-h", "--help"):
        print(USAGE, end="")
        sys.exit(0)
    missing = [name for name in REQUIRED_ENV if not os.environ.get(name)]
    if missing:
        print(f"merge-sync: set {', '.join(missing)}\n\n{USAGE}", end="", file=sys.stderr)
        sys.exit(2)
    category = args[0] if len(args) > 0 else os.environ.get("MERGE_CATEGORY", "ticketing")
    model = args[1] if len(args) > 1 else os.environ.get("MERGE_MODEL", "tickets")
    merge = MergeConfig(
        api_key=os.environ["MERGE_API_KEY"],
        account_token=os.environ["MERGE_ACCOUNT_TOKEN"],
    )
    hydradb = HydraDBConfig(
        api_key=os.environ["HYDRADB_API_KEY"],
        database=os.environ["HYDRADB_DATABASE"],
        collection=os.environ.get("HYDRADB_COLLECTION", ""),
    )
    count = sync(merge, hydradb, category, model, os.environ.get("MERGE_MODIFIED_AFTER"))
    print(f"Synced {count} {category}/{model} records into HydraDB.")


if __name__ == "__main__":
    main()
