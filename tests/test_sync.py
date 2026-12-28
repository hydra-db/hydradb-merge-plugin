"""Offline tests for the merge-hydradb package (OSS-76).

Run from the repo root after `pip install ./sync[test]`:

    python -m pytest
"""

import importlib.metadata as md
import json
import types

import pytest
import requests
import responses

import merge_to_hydradb as m
from conftest import error


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    waits = []
    monkeypatch.setattr(m, "time", types.SimpleNamespace(sleep=waits.append))
    return waits


@pytest.fixture
def cfg(hydradb):
    return m.HydraDBConfig(api_key="offline-key", database="db", base_url=hydradb.url)


def console_scripts():
    eps = md.entry_points()
    group = eps.select(group="console_scripts") if hasattr(eps, "select") else eps.get("console_scripts", [])
    return {ep.name: ep.value for ep in group}


def item(rid="1"):
    return m.record_to_item({"id": rid, "name": "Ticket", "description": "Printer jam"}, "tickets")


# --- packaging (M1, M5) -------------------------------------------------------


def test_console_script_merge_sync_runs_main():
    assert console_scripts().get("merge-sync") == "merge_to_hydradb:main"


def test_package_metadata_is_complete():
    meta = md.metadata("merge-hydradb")
    assert meta["Version"] == "0.2.1"
    assert meta["License-Expression"] == "MIT"
    assert meta["Author-email"]
    assert "merge-sync" in (meta["Description"] or meta.get_payload() or "")
    urls = dict(u.split(", ", 1) for u in meta.get_all("Project-URL"))
    assert urls["Repository"] == "https://github.com/hydra-db/hydradb-merge-plugin"
    assert urls["Issues"] == "https://github.com/hydra-db/hydradb-merge-plugin/issues"


# --- ingest through the TypeScript SDK ------------------------------------------


def test_ingest_sends_scope_and_knowledge_through_the_sdk(hydradb, cfg):
    cfg.collection = "tickets"
    assert m.ingest_items(cfg, [item("5")]) == 1
    call = hydradb.calls[0]
    assert call["path"] == "/context/ingest"
    assert call["auth"] == "Bearer offline-key"
    assert call["fields"]["database"] == "db"
    assert call["fields"]["collection"] == "tickets"
    assert call["fields"]["type"] == "knowledge"
    assert hydradb.sent()[0]["id"] == "merge-tickets-5"


def test_ingest_names_the_plugin_and_its_version(hydradb, cfg):
    m.ingest_items(cfg, [item("5")])
    assert hydradb.calls[0]["client"] == f"hydradb-merge-plugin/{md.version('merge-hydradb')}"


def test_no_collection_sends_no_collection_field(hydradb, cfg):
    m.ingest_items(cfg, [item()])
    assert "collection" not in hydradb.calls[0]["fields"]


def test_missing_sdk_names_the_install_command(monkeypatch, cfg, tmp_path):
    monkeypatch.setattr(m, "SDK_DIR", tmp_path)
    with pytest.raises(m.HydraDBError, match="npm install --prefix"):
        m.ingest_items(cfg, [item()])


def test_missing_node_is_reported(monkeypatch, cfg):
    monkeypatch.setattr(m.shutil, "which", lambda name: None)
    with pytest.raises(m.HydraDBError, match="Node.js 22"):
        m.ingest_items(cfg, [item()])


# --- ingest retry (M2) --------------------------------------------------------


def test_ingest_retries_a_5xx_then_succeeds(hydradb, cfg, no_sleep):
    hydradb.replies = [error(503)]
    assert m.ingest_items(cfg, [item()]) == 1
    assert len(hydradb.calls) == 2
    assert no_sleep == [1]


def test_ingest_honours_retry_after_on_429(hydradb, cfg, no_sleep):
    hydradb.replies = [error(429, {"Retry-After": "7"})]
    assert m.ingest_items(cfg, [item()]) == 1
    assert no_sleep == [7.0]


def test_retry_after_as_http_date_falls_back_to_backoff(hydradb, cfg, no_sleep):
    hydradb.replies = [error(429, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})]
    assert m.ingest_items(cfg, [item()]) == 1
    assert no_sleep == [1]


def test_retry_after_that_is_not_a_finite_number_falls_back_to_backoff(hydradb, cfg, no_sleep):
    hydradb.replies = [error(503, {"Retry-After": "nan"})]
    assert m.ingest_items(cfg, [item()]) == 1
    assert no_sleep == [1]


def test_ingest_retries_a_dropped_connection_with_the_same_batch(hydradb, cfg, no_sleep):
    hydradb.replies = ["drop"]
    assert m.ingest_items(cfg, [item("7")]) == 1
    assert len(hydradb.calls) == 2 and hydradb.sent(0) == hydradb.sent(1)


def test_ingest_retries_when_nothing_listens(cfg, no_sleep):
    cfg.base_url = "http://127.0.0.1:9"
    with pytest.raises(m.HydraDBError) as exc:
        m.ingest_items(cfg, [item()])
    assert exc.value.transient and no_sleep == [1, 2, 4, 8]


def test_ingest_gives_up_after_the_last_retry(hydradb, cfg, no_sleep):
    hydradb.replies = [error(502)] * 5
    with pytest.raises(m.HydraDBError) as exc:
        m.ingest_items(cfg, [item()])
    assert exc.value.status == 502
    assert len(hydradb.calls) == 5
    assert no_sleep == [1, 2, 4, 8]


def test_ingest_does_not_retry_a_400(hydradb, cfg, no_sleep):
    hydradb.replies = [error(400, code="INVALID_INPUT")]
    with pytest.raises(m.HydraDBError, match="INVALID_INPUT") as exc:
        m.ingest_items(cfg, [item()])
    assert exc.value.status == 400
    assert len(hydradb.calls) == 1
    assert no_sleep == []


def test_errors_never_echo_the_api_key(hydradb, cfg):
    hydradb.replies = [(401, {"success": False, "error": {"code": "UNAUTHORIZED", "message": "bad key offline-key"}}, {})]
    with pytest.raises(m.HydraDBError) as exc:
        m.ingest_items(cfg, [item()])
    assert "offline-key" not in str(exc.value) and "[redacted]" in str(exc.value)


def test_retried_ingest_sends_the_same_batch(hydradb, cfg, no_sleep):
    hydradb.replies = [error(500)]
    m.ingest_items(cfg, [item("42")])
    assert hydradb.sent(0) == hydradb.sent(1) and hydradb.sent(0)[0]["id"] == "merge-tickets-42"


# --- accepted-item count on the real v2 response shape --------------------------


def test_count_reads_v2_data_results_and_reports_failed_items(hydradb, cfg, capsys):
    body = {
        "success": True,
        "data": {
            "results": [
                {"id": "merge-tickets-1", "status": "queued", "error": None, "error_code": None},
                {"id": "merge-tickets-2", "status": "failed", "error": "bad", "error_code": "INVALID_INPUT"},
            ],
            "success_count": 1,
            "failed_count": 1,
        },
    }
    hydradb.replies = [(202, body, {})]
    assert m.ingest_items(cfg, [item("1"), item("2")]) == 1
    assert "merge-tickets-2" in capsys.readouterr().err


# --- ids the API accepts ---------------------------------------------------------


def test_long_ids_are_shortened_to_a_stable_id_under_100_bytes():
    rid = "x" * 150
    a = m.record_to_item({"id": rid, "name": "T"}, "tickets")["id"]
    b = m.record_to_item({"id": rid, "name": "T"}, "tickets")["id"]
    assert a == b and len(a.encode()) <= 100 and a.startswith("merge-tickets-")
    assert m.record_to_item({"id": "y" * 150, "name": "T"}, "tickets")["id"] != a


def test_short_ids_do_not_change():
    assert m.record_to_item({"id": "123", "name": "T"}, "tickets")["id"] == "merge-tickets-123"


# --- CLI ------------------------------------------------------------------------


def test_cli_names_the_missing_variables(monkeypatch, capsys):
    for name in ("MERGE_API_KEY", "MERGE_ACCOUNT_TOKEN", "HYDRADB_API_KEY", "HYDRADB_DATABASE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(m.sys, "argv", ["merge-sync"])
    with pytest.raises(SystemExit) as exc:
        m.main()
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "MERGE_API_KEY" in err and "HYDRADB_DATABASE" in err


def test_cli_help(monkeypatch, capsys):
    monkeypatch.setattr(m.sys, "argv", ["merge-sync", "--help"])
    with pytest.raises(SystemExit) as exc:
        m.main()
    assert exc.value.code == 0
    assert "merge-sync [category] [model]" in capsys.readouterr().out


@responses.activate
def test_cli_end_to_end_with_mocked_apis(monkeypatch, capsys, hydradb):
    monkeypatch.setenv("MERGE_API_KEY", "mk")
    monkeypatch.setenv("MERGE_ACCOUNT_TOKEN", "mt")
    monkeypatch.setenv("HYDRADB_API_KEY", "hk")
    monkeypatch.setenv("HYDRADB_DATABASE", "db")
    monkeypatch.setenv("HYDRADB_BASE_URL", hydradb.url)
    monkeypatch.setattr(m.sys, "argv", ["merge-sync", "ticketing", "tickets"])
    responses.add(responses.GET, "https://api.merge.dev/api/ticketing/v1/tickets",
                  json={"results": [{"id": "1", "name": "T", "description": "d"}], "next": None})
    responses.add_passthru(hydradb.url)
    hydradb.replies = [error(503)]
    m.main()
    assert "Synced 1 ticketing/tickets records into HydraDB." in capsys.readouterr().out
    assert hydradb.sent()[0]["id"] == "merge-tickets-1"


MERGE_TICKETS = "https://api.merge.dev/api/ticketing/v1/tickets"


@responses.activate
def test_merge_reads_do_not_retry_tls_errors(no_sleep):
    responses.add(responses.GET, MERGE_TICKETS, body=requests.exceptions.SSLError("bad certificate"))
    with pytest.raises(requests.exceptions.SSLError):
        list(m.fetch_records(m.MergeConfig("mk", "mt"), "ticketing", "tickets"))
    assert len(responses.calls) == 1 and no_sleep == []


@responses.activate
def test_merge_reads_retry_a_response_cut_mid_body(no_sleep):
    responses.add(responses.GET, MERGE_TICKETS, body=requests.exceptions.ChunkedEncodingError("closed mid-body"))
    responses.add(responses.GET, MERGE_TICKETS, json={"results": [{"id": "1"}], "next": None})
    assert [r["id"] for r in m.fetch_records(m.MergeConfig("mk", "mt"), "ticketing", "tickets")] == ["1"]
    assert no_sleep == [1]


@pytest.mark.parametrize(
    ("sdk_version", "supported"),
    [("2.1.8", True), ("2.1.11", True), ("2.2.0", True), ("2.10.0", True)]
    + [(v, False) for v in ("2.1.7", "2.1.9", "2.1.10", "3.0.0", "2.2.0-beta.1", None)],
)
def test_supported_sdk_versions(sdk_version, supported):
    from merge_to_hydradb import _sdk_supported

    assert _sdk_supported(sdk_version) is supported
