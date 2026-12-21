from __future__ import annotations

from datamaps_ingest.net import PoliteSession


class _FakeResp:
    def __init__(self, status: int, content: bytes = b"{}", headers: dict | None = None):
        self.status_code = status
        self.content = content
        self.headers = headers or {}
        self.url = "https://example.test/x"

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise AssertionError(f"raise_for_status no debería llamarse en {self.status_code}")


def _session_with(responses: list[_FakeResp]) -> tuple[PoliteSession, list[float]]:
    s = PoliteSession(min_interval=0.0, max_retries=5, backoff_base=0.01, backoff_cap=60.0)
    slept: list[float] = []
    s._sleep = lambda secs: slept.append(secs)  # type: ignore[assignment]
    it = iter(responses)
    s._session.get = lambda *a, **k: next(it)  # type: ignore[assignment]
    return s, slept


def test_reintenta_ante_429_y_respeta_retry_after() -> None:
    s, slept = _session_with([
        _FakeResp(429, headers={"Retry-After": "2"}),
        _FakeResp(200, content=b'{"ok":true}'),
    ])
    resp = s.get("https://example.test/x")
    assert resp.status == 200
    assert slept and slept[0] == 2.0  # respetó Retry-After


def test_reintenta_ante_503_con_backoff() -> None:
    s, slept = _session_with([
        _FakeResp(503),
        _FakeResp(503),
        _FakeResp(200),
    ])
    resp = s.get("https://example.test/x")
    assert resp.status == 200
    assert len(slept) == 2  # dos esperas de backoff


def test_devuelve_200_sin_dormir_si_no_hay_throttle() -> None:
    s, slept = _session_with([_FakeResp(200)])
    resp = s.get("https://example.test/x")
    assert resp.status == 200
    assert slept == []


def test_post_comparte_reintentos_y_user_agent_con_get() -> None:
    """`post` existe por el centro de descargas del CNIG, que sirve por POST y
    cierra la conexión a quien no se identifica: tiene que llevar el mismo
    User-Agent y el mismo backoff que `get`."""
    s = PoliteSession(min_interval=0.0, max_retries=5, backoff_base=0.01, backoff_cap=60.0)
    slept: list[float] = []
    s._sleep = lambda secs: slept.append(secs)  # type: ignore[assignment]
    respuestas = iter([_FakeResp(503), _FakeResp(200, content=b"PK")])
    enviado: list[dict] = []

    def _post(url, **kwargs):
        enviado.append(kwargs)
        return next(respuestas)

    s._session.post = _post  # type: ignore[assignment]
    resp = s.post("https://example.test/x", data={"secDescDirLA": "9000004"})
    assert resp.status == 200 and resp.content == b"PK"
    assert len(slept) == 1  # reintentó el 503
    assert enviado[-1]["data"] == {"secDescDirLA": "9000004"}
    assert "datamaps-ingest" in s._session.headers["User-Agent"]


# ── HEAD y peticiones condicionales (watcher S1) ──────────────────────────────


class _RespHttp(_FakeResp):
    """Como la de requests: lanza `HTTPError` en 4xx y 5xx, y no en 3xx."""

    def raise_for_status(self) -> None:
        import requests

        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}", response=self)  # type: ignore[arg-type]


def _session_head(resp: _FakeResp) -> tuple[PoliteSession, list[dict]]:
    s = PoliteSession(min_interval=0.0, max_retries=0, backoff_base=0.01, backoff_cap=1.0)
    s._sleep = lambda secs: None  # type: ignore[assignment]
    enviado: list[dict] = []

    def _head(url, **kwargs):
        enviado.append({"url": url, **kwargs})
        return resp

    s._session.head = _head  # type: ignore[assignment]
    return s, enviado


def test_head_devuelve_cabeceras_y_sigue_redirecciones() -> None:
    s, enviado = _session_head(
        _RespHttp(200, b"", {"ETag": '"abc"', "Last-Modified": "Mon, 01 Jan 2026 00:00:00 GMT"})
    )
    resp = s.head("https://example.test/f.csv")
    assert resp.status == 200 and resp.content == b""
    assert resp.headers["ETag"] == '"abc"'
    assert enviado[0]["allow_redirects"] is True      # requests.head NO las sigue por defecto
    assert "datamaps-ingest" in s._session.headers["User-Agent"]


def test_head_condicional_manda_las_cabeceras_y_el_304_no_es_error() -> None:
    s, enviado = _session_head(_RespHttp(304))
    resp = s.head("https://example.test/f.csv", headers={"If-None-Match": '"abc"'})
    assert resp.status == 304
    assert enviado[0]["headers"] == {"If-None-Match": '"abc"'}


def test_head_404_lanza_http_error_para_que_lo_capture_quien_sondea() -> None:
    import pytest
    import requests

    s, _ = _session_head(_RespHttp(404))
    with pytest.raises(requests.HTTPError):
        s.head("https://example.test/no-existe.csv")


def test_head_reintenta_ante_503_como_get() -> None:
    s = PoliteSession(min_interval=0.0, max_retries=3, backoff_base=0.01, backoff_cap=1.0)
    dormidas: list[float] = []
    s._sleep = lambda secs: dormidas.append(secs)  # type: ignore[assignment]
    it = iter([_RespHttp(503), _RespHttp(200)])
    s._session.head = lambda *a, **k: next(it)  # type: ignore[assignment]
    assert s.head("https://example.test/x").status == 200
    assert len(dormidas) == 1


def test_get_acepta_cabeceras_condicionales() -> None:
    s = PoliteSession(min_interval=0.0, max_retries=0)
    visto: dict = {}

    def _get(url, **kwargs):
        visto.update(kwargs)
        return _RespHttp(304)

    s._session.get = _get  # type: ignore[assignment]
    resp = s.get("https://example.test/x", headers={"If-Modified-Since": "Mon, 01 Jan 2026"})
    assert resp.status == 304
    assert visto["headers"] == {"If-Modified-Since": "Mon, 01 Jan 2026"}
