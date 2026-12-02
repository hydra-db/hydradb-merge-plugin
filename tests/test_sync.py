"""Offline tests for the merge-hydradb package (OSS-76).

Run from the repo root after `pip install ./sync[test]`:

    python -m pytest
"""

import importlib.metadata as md
import json

import pytest
import requests
import responses

import merge_to_hydradb as m

INGEST = "https://api.hydradb.com/context/ingest"
ACCEPTED = {
    "success": True,
    "data": {
        "results": [{"id": "merge-tickets-1", "status": "queued", "error": None, "error_code": None}],
        "success_count": 1,
        "failed_count": 0,
    },
}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    waits = []
    monkeypatch.setattr(m.time, "sleep", waits.append)
    return waits


def cfg():
    return m.HydraDBConfig(api_key="offline-key", database="db")


def app_knowledge(request):
    """Return the app_knowledge list from a multipart ingest request."""
    part = request.body.split(b'name="app_knowledge"\r\n\r\n')[1].split(b"\r\n--")[0]
    return json.loads(part)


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
    assert meta["Version"] == "0.2.0"
    assert meta["License-Expression"] == "MIT"
    assert meta["Author-email"]
    assert "merge-sync" in (meta["Description"] or meta.get_payload() or "")
    urls = dict(u.split(", ", 1) for u in meta.get_all("Project-URL"))
    assert urls["Repository"] == "https://github.com/hydra-db/hydradb-merge-plugin"
    assert urls["Issues"] == "https://github.com/hydra-db/hydradb-merge-plugin/issues"


# --- ingest retry (M2) --------------------------------------------------------


@responses.activate
def test_ingest_retries_a_5xx_then_succeeds(no_sleep):
    responses.add(responses.POST, INGEST, status=503)
    responses.add(responses.POST, INGEST, json=ACCEPTED, status=202)
    assert m.ingest_items(cfg(), [item()]) == 1
    assert len(responses.calls) == 2
    assert no_sleep == [1]


@responses.activate
def test_ingest_honours_retry_after_on_429(no_sleep):
    responses.add(responses.POST, INGEST, status=429, headers={"Retry-After": "7"})
    responses.add(responses.POST, INGEST, json=ACCEPTED, status=202)
    assert m.ingest_items(cfg(), [item()]) == 1
    assert no_sleep == [7.0]


@responses.activate
def test_retry_after_as_http_date_falls_back_to_backoff(no_sleep):
    responses.add(responses.POST, INGEST, status=429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})
    responses.add(responses.POST, INGEST, json=ACCEPTED, status=202)
    assert m.ingest_items(cfg(), [item()]) == 1
    assert no_sleep == [1]


@responses.activate
def test_ingest_retries_a_connection_error(no_sleep):
    responses.add(responses.POST, INGEST, body=requests.ConnectionError("reset"))
    responses.add(responses.POST, INGEST, json=ACCEPTED, status=202)
    assert m.ingest_items(cfg(), [item()]) == 1
    assert len(responses.calls) == 2


@responses.activate
def test_ingest_gives_up_after_the_last_retry(no_sleep):
    for _ in range(5):
        responses.add(responses.POST, INGEST, status=502)
    with pytest.raises(requests.HTTPError):
        m.ingest_items(cfg(), [item()])
    assert len(responses.calls) == 5
    assert no_sleep == [1, 2, 4, 8]


@responses.activate
def test_ingest_does_not_retry_a_400(no_sleep):
    responses.add(responses.POST, INGEST, status=400, json={"success": False, "error": {"code": "INVALID_INPUT"}})
    with pytest.raises(requests.HTTPError):
        m.ingest_items(cfg(), [item()])
    assert len(responses.calls) == 1
    assert no_sleep == []


@responses.activate
def test_retried_ingest_sends_the_same_batch(no_sleep):
    responses.add(responses.POST, INGEST, status=500)
    responses.add(responses.POST, INGEST, json=ACCEPTED, status=202)
    m.ingest_items(cfg(), [item("42")])
    sent = [app_knowledge(c.request) for c in responses.calls]
    assert sent[0] == sent[1] and sent[0][0]["id"] == "merge-tickets-42"


# --- accepted-item count on the real v2 response shape --------------------------


@responses.activate
def test_count_reads_v2_data_results_and_reports_failed_items(capsys):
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
    responses.add(responses.POST, INGEST, json=body, status=202)
    assert m.ingest_items(cfg(), [item("1"), item("2")]) == 1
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
def test_cli_end_to_end_with_mocked_apis(monkeypatch, capsys):
    monkeypatch.setenv("MERGE_API_KEY", "mk")
    monkeypatch.setenv("MERGE_ACCOUNT_TOKEN", "mt")
    monkeypatch.setenv("HYDRADB_API_KEY", "hk")
    monkeypatch.setenv("HYDRADB_DATABASE", "db")
    monkeypatch.setattr(m.sys, "argv", ["merge-sync", "ticketing", "tickets"])
    responses.add(responses.GET, "https://api.merge.dev/api/ticketing/v1/tickets",
                  json={"results": [{"id": "1", "name": "T", "description": "d"}], "next": None})
    responses.add(responses.POST, INGEST, status=503)
    responses.add(responses.POST, INGEST, json=ACCEPTED, status=202)
    m.main()
    assert "Synced 1 ticketing/tickets records into HydraDB." in capsys.readouterr().out
    assert app_knowledge(responses.calls[-1].request)[0]["id"] == "merge-tickets-1"


@responses.activate
def test_retry_after_that_is_not_a_finite_number_falls_back_to_backoff(no_sleep):
    responses.add(responses.POST, INGEST, status=503, headers={"Retry-After": "nan"})
    responses.add(responses.POST, INGEST, json=ACCEPTED, status=202)
    assert m.ingest_items(cfg(), [item()]) == 1
    assert no_sleep == [1]


@responses.activate
def test_tls_errors_are_not_retried(no_sleep):
    responses.add(responses.POST, INGEST, body=requests.exceptions.SSLError("bad certificate"))
    with pytest.raises(requests.exceptions.SSLError):
        m.ingest_items(cfg(), [item()])
    assert len(responses.calls) == 1 and no_sleep == []


@responses.activate
def test_a_response_cut_mid_body_is_retried_with_the_same_batch(no_sleep):
    responses.add(responses.POST, INGEST, body=requests.exceptions.ChunkedEncodingError("connection closed mid-body"))
    responses.add(responses.POST, INGEST, json=ACCEPTED, status=202)
    assert m.ingest_items(cfg(), [item("7")]) == 1
    sent = [app_knowledge(c.request) for c in responses.calls]
    assert len(sent) == 2 and sent[0] == sent[1]
