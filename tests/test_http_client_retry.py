"""RequestsHttpClient — 공공데이터포털 연결 타임아웃 대비 세션 재시도 설정 확인."""

from __future__ import annotations

from truedeal_pipeline.http_client import RequestsHttpClient


def test_session_retries_connect_timeouts():
    client = RequestsHttpClient(timeout=25.0)
    adapter = client.session.get_adapter("https://apis.data.go.kr/")
    retry = adapter.max_retries
    assert retry.total == 3 and retry.connect == 3 and retry.read == 3
    assert retry.backoff_factor == 1.0
    assert "GET" in retry.allowed_methods and "POST" in retry.allowed_methods
    assert client.timeout == 25.0
