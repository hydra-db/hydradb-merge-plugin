import types

import pytest

import merge_to_hydradb as m
from conftest import error


@pytest.fixture
def waits(monkeypatch):
    values = []
    monkeypatch.setattr(m, "time", types.SimpleNamespace(sleep=values.append))
    return values


@pytest.mark.parametrize("header", ["31", "90", "120.5"])
@pytest.mark.parametrize("status", [429, 503])
def test_long_retry_after_returns_original_error_without_replaying(hydradb, waits, header, status):
    hydradb.replies = [error(status, {"Retry-After": header}, "RATE_LIMITED")]
    cfg = m.HydraDBConfig(api_key="offline-key", database="db", base_url=hydradb.url)
    item = m.record_to_item({"id": "1", "name": "Ticket"}, "tickets")
    with pytest.raises(m.HydraDBError, match="RATE_LIMITED") as failure:
        m.ingest_items(cfg, [item])
    assert failure.value.status == status
    assert failure.value.retry_after == header
    assert len(hydradb.calls) == 1
    assert waits == []


@pytest.mark.parametrize("header,expected", [("0", 0), ("7", 7), ("30", 30), ("invalid", 1), ("nan", 1), ("inf", 1)])
def test_short_or_malformed_header_keeps_existing_bounded_retry(hydradb, waits, header, expected):
    hydradb.replies = [error(429, {"Retry-After": header})]
    cfg = m.HydraDBConfig(api_key="offline-key", database="db", base_url=hydradb.url)
    item = m.record_to_item({"id": "1", "name": "Ticket"}, "tickets")
    assert m.ingest_items(cfg, [item]) == 1
    assert waits == [expected]
    assert len(hydradb.calls) == 2
    assert hydradb.sent(0) == hydradb.sent(1)


def test_claimable_402_does_not_retry_even_with_retry_after(hydradb, waits):
    hydradb.replies = [error(402, {"Retry-After": "90"}, "PLAN_LIMITED")]
    cfg = m.HydraDBConfig(api_key="offline-key", database="db", base_url=hydradb.url)
    item = m.record_to_item({"id": "1", "name": "Ticket"}, "tickets")
    with pytest.raises(m.HydraDBError, match="PLAN_LIMITED"):
        m.ingest_items(cfg, [item])
    assert len(hydradb.calls) == 1
    assert waits == []
