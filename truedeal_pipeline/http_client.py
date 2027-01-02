"""얇은 HTTP 래퍼. 어댑터는 이 인터페이스만 쓰므로 테스트에서 가짜 클라이언트로 교체할 수 있다."""

from __future__ import annotations

from typing import Any, Mapping


class RequestsHttpClient:
    """requests 기반 기본 HTTP 클라이언트 (타임아웃 필수).

    공공데이터포털(apis.data.go.kr)이 해외 러너에서 간헐적으로 ConnectTimeout 을 내므로
    연결 타임아웃·일시 오류는 세션 어댑터 수준에서 짧은 백오프로 재시도한다.
    """

    def __init__(self, timeout: float = 10.0, *, retries: int = 3):
        import requests  # 지연 import — 테스트에서 requests 없이도 주입 가능
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry

        self._requests = requests
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "TrueDealRadar/1.0 (official-api-collector)"})
        retry = Retry(
            total=retries,
            connect=retries,
            read=retries,
            status=0,
            backoff_factor=1.0,
            allowed_methods=frozenset(["GET", "POST"]),
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def get(self, url: str, *, params: Mapping[str, Any] | None = None,
            headers: Mapping[str, str] | None = None, timeout: float | None = None):
        return self.session.get(url, params=params, headers=dict(headers or {}), timeout=timeout or self.timeout)

    def post(self, url: str, *, params: Mapping[str, Any] | None = None,
             headers: Mapping[str, str] | None = None, data: Any = None,
             timeout: float | None = None):
        return self.session.post(url, params=params, headers=dict(headers or {}), data=data, timeout=timeout or self.timeout)


class FakeResponse:
    """테스트용 응답 객체."""

    def __init__(self, status_code: int = 200, *, json_data: Any = None, text: str | None = None):
        self.status_code = status_code
        self._json = json_data
        if text is None:
            import json as _json

            text = "" if json_data is None else _json.dumps(json_data, ensure_ascii=False)
        self.text = text

    def json(self) -> Any:
        if self._json is None:
            raise ValueError("no JSON payload")
        return self._json


class FakeHttp:
    """테스트용 라우팅 HTTP 클라이언트. `routes` 는 (method, url_prefix) → FakeResponse 또는 callable."""

    def __init__(self, routes: list[tuple[str, str, Any]] | None = None):
        self.routes = routes or []
        self.calls: list[dict[str, Any]] = []

    def _dispatch(self, method: str, url: str, params=None, headers=None, data=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params, "headers": dict(headers or {}), "data": data})
        for m, prefix, handler in self.routes:
            if m.upper() == method.upper() and url.startswith(prefix):
                if callable(handler):
                    return handler(url=url, params=params, headers=headers, data=data)
                return handler
        return FakeResponse(404, json_data={"error": "no fake route", "url": url})

    def get(self, url: str, *, params=None, headers=None, timeout=None):
        return self._dispatch("GET", url, params=params, headers=headers, timeout=timeout)

    def post(self, url: str, *, params=None, headers=None, data=None, timeout=None):
        return self._dispatch("POST", url, params=params, headers=headers, data=data, timeout=timeout)
