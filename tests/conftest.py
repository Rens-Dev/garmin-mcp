import pytest


@pytest.fixture(autouse=True)
def no_garmin(monkeypatch):
    """Tests must never talk to Garmin (risk of rate limits / account blocks)."""
    from garmin_mcp import server

    def boom(*_a, **_k):
        raise AssertionError("a test tried to call Garmin")

    monkeypatch.setattr(server.svc, "call", boom)
