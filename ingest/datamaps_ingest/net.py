"""Cliente HTTP *educado* para no ser expulsado/bloqueado por las fuentes.

Reúne las buenas prácticas de captura que exige la arquitectura de ingesta
(`docs/arquitectura-ingesta-normalizacion.md`, §2 Capturer y §S2):

  * **Rate-limit por sesión**: intervalo mínimo entre peticiones (configurable).
  * **Concurrencia 1** por instancia (uso secuencial): nada de ráfagas.
  * **Reintentos con backoff exponencial + jitter** ante 429/5xx y errores de red.
  * **Respeta `Retry-After`** cuando la fuente lo envía.
  * **User-Agent identificable** (con contacto) → una IP educada no es objetivo.

No tiene dependencias nuevas: usa `requests`, ya presente en el proyecto.
"""

from __future__ import annotations

import os
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import requests

DEFAULT_USER_AGENT = (
    "datamaps-ingest/0.1 (+https://github.com/jjenci/histopos-ingest; "
    "recoleccion de datos publicos con atribucion)"
)

# Estados que merecen reintento (transitorios o rate-limit).
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass
class PoliteResponse:
    url: str
    status: int
    content: bytes
    headers: dict[str, str]


class PoliteSession:
    """Sesión HTTP con rate-limit y reintentos. Una instancia = un carril serie.

    Parámetros (todos con variable de entorno equivalente para operar sin tocar
    código en producción):
      min_interval   INGEST_MIN_INTERVAL_SECONDS  (def. 1.0 s entre peticiones)
      max_retries    INGEST_MAX_RETRIES           (def. 5)
      backoff_base   INGEST_BACKOFF_BASE_SECONDS  (def. 1.0 s)
      backoff_cap    INGEST_BACKOFF_CAP_SECONDS   (def. 60 s)
      timeout        INGEST_HTTP_TIMEOUT_SECONDS  (def. 30 s)
      user_agent     INGEST_USER_AGENT
    """

    def __init__(
        self,
        *,
        min_interval: float | None = None,
        max_retries: int | None = None,
        backoff_base: float | None = None,
        backoff_cap: float | None = None,
        timeout: float | None = None,
        user_agent: str | None = None,
    ) -> None:
        self.min_interval = (
            min_interval if min_interval is not None
            else _env_float("INGEST_MIN_INTERVAL_SECONDS", 1.0)
        )
        self.max_retries = (
            max_retries if max_retries is not None
            else _env_int("INGEST_MAX_RETRIES", 5)
        )
        self.backoff_base = (
            backoff_base if backoff_base is not None
            else _env_float("INGEST_BACKOFF_BASE_SECONDS", 1.0)
        )
        self.backoff_cap = (
            backoff_cap if backoff_cap is not None
            else _env_float("INGEST_BACKOFF_CAP_SECONDS", 60.0)
        )
        self.timeout = (
            timeout if timeout is not None
            else _env_float("INGEST_HTTP_TIMEOUT_SECONDS", 30.0)
        )
        self.user_agent = user_agent or os.environ.get("INGEST_USER_AGENT", DEFAULT_USER_AGENT)
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": self.user_agent})
        self._last_request_at: float | None = None
        # Inyectable en tests para no dormir de verdad.
        self._sleep = time.sleep
        self._now = time.monotonic

    # -- rate limit ----------------------------------------------------------
    def _throttle(self) -> None:
        if self._last_request_at is None:
            return
        elapsed = self._now() - self._last_request_at
        wait = self.min_interval - elapsed
        if wait > 0:
            self._sleep(wait)

    def _retry_after_seconds(self, resp: requests.Response, attempt: int) -> float:
        header = resp.headers.get("Retry-After")
        if header:
            try:
                return min(float(header), self.backoff_cap)
            except ValueError:
                pass  # formato fecha HTTP: caemos al backoff exponencial
        # Backoff exponencial con jitter (full jitter).
        ceiling = min(self.backoff_cap, self.backoff_base * (2 ** attempt))
        return random.uniform(0, ceiling)

    # -- petición ------------------------------------------------------------
    def get(
        self, url: str, *, params: dict | None = None, headers: dict | None = None
    ) -> PoliteResponse:
        """GET con rate-limit y reintentos. Lanza tras agotar `max_retries`.

        `headers` sirve para las peticiones condicionales (`If-None-Match`,
        `If-Modified-Since`): un 304 vuelve como respuesta normal, no como error.
        """
        return self._request(
            "GET", url,
            lambda: self._session.get(url, params=params, headers=headers, timeout=self.timeout),
        )

    def head(self, url: str, headers: dict | None = None) -> PoliteResponse:
        """HEAD con el mismo rate-limit, backoff y User-Agent que `get`.

        Es la primitiva del watcher (`vigilancia.py`): mirar las cabeceras de un
        fichero (ETag, Last-Modified, Content-Length) sin bajarlo. Sigue las
        redirecciones (`requests.head` por defecto NO las sigue). Con
        `If-None-Match` / `If-Modified-Since` en `headers`, un 304 es una respuesta
        válida («no ha cambiado»), no un error. Un 404 sí lanza `HTTPError`, igual
        que en `get`: quien sondea un recurso que puede no existir lo captura.
        """
        return self._request(
            "HEAD", url,
            lambda: self._session.head(
                url, headers=headers, timeout=self.timeout, allow_redirects=True
            ),
        )

    def post(
        self, url: str, *, data: dict | None = None, json: Any = None
    ) -> PoliteResponse:
        """POST de formulario (`data`) o JSON (`json`), simétrico a `get`: mismo
        rate-limit, mismo backoff y mismo User-Agent identificable.

        Existe por el centro de descargas del CNIG, que sirve sus ficheros por
        POST y cierra la conexión a quien no manda User-Agent: un `requests.post`
        suelto perdería las dos cosas que hacen que esa petición funcione. El JSON,
        por la API v2 del BLS, que solo acepta varias series a la vez así.
        """
        return self._request(
            "POST", url,
            lambda: self._session.post(url, data=data, json=json, timeout=self.timeout),
        )

    def _request(
        self, metodo: str, url: str, enviar: Callable[[], requests.Response]
    ) -> PoliteResponse:
        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                resp = enviar()
                self._last_request_at = self._now()
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_exc = exc
                self._last_request_at = self._now()
                if attempt >= self.max_retries:
                    raise
                self._sleep(min(self.backoff_cap, self.backoff_base * (2 ** attempt)))
                continue

            if resp.status_code in RETRY_STATUS and attempt < self.max_retries:
                self._sleep(self._retry_after_seconds(resp, attempt))
                continue

            # 304 Not Modified (respuesta a una petición condicional) no lanza en
            # `requests` —es un 3xx— y llega aquí como cualquier otra respuesta buena.
            resp.raise_for_status()
            return PoliteResponse(
                url=resp.url,
                status=resp.status_code,
                content=resp.content,
                headers=dict(resp.headers),
            )

        # Agotados los reintentos por estados transitorios.
        if last_exc is not None:
            raise last_exc
        raise RuntimeError(f"{metodo} {url}: reintentos agotados sin respuesta válida")
