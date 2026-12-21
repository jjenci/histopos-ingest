"""Hacienda — deuda viva de los ayuntamientos a 31 de diciembre (2010-2025).

Ola 1 del inventario de Datosmacro (sección «Deuda municipios»). La publica la
Secretaría General de Financiación Autonómica y Local en la Central de
Información (`DeudaViva.aspx`): un libro por ejercicio con la deuda viva de cada
ayuntamiento, calculada con la CIRBE del Banco de España.

Verificado en vivo el 2026-10-03 sobre 2010, 2017 y 2025:

  · La hoja de detalle (la primera, salvo en 2011) trae una fila por municipio: ejercicio, código y
    nombre de CCAA y provincia, código y nombre de municipio, y la deuda viva en
    MILES de euros. La fila de cabecera empieza por «Ejercicio», pero su
    posición cambia entre años (fila 3 en 2025, fila 1 en 2010, fila 8 en 2017,
    que además repite debajo una fila de nombres técnicos `cdcdad`, `cdprov`…).
  · El formato pasa de BIFF (.xls) a OOXML (.xlsx) en 2016, vuelve a .xls en
    2017-2020 y es .xlsx desde 2021: se decide por la firma del fichero, nunca
    por la extensión (como en `hacienda.py`).
  · Las URL no siguen un patrón: cambian de carpeta (`/sgfal/dgcfel/deudaviva/`
    hasta 2015, `/cdi/…` después) y de nombre. Van en una tabla, copiadas de la
    página el 2026-10-03.
  · Un 0 es «sin deuda viva», un dato real y frecuente en municipios pequeños.

NO es `deuda_pde` (Banco de España): aquella es la deuda según el Protocolo de
Déficit Excesivo y solo existe para 13 ayuntamientos capitales. Esta cubre los
~8.100 municipios con otra definición, así que va con código propio.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from . import xlsx

PREFIJO = "deuda_viva"
NIVEL = "municipio"
_FIRMA_OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_FIRMA_ZIP = b"PK\x03\x04"

_BASE = "https://www.hacienda.gob.es"
URLS: dict[int, str] = {
    2010: "/sgfal/dgcfel/deudaviva/deudavivaayuntamientos2010.xls",
    2011: "/sgfal/dgcfel/deudaviva/deudavivaayuntamientos2011.xls",
    2012: "/sgfal/dgcfel/deudaviva/deudavivaayuntamientos2012.xls",
    2013: "/sgfal/dgcfel/deudaviva/deuda%20viva%20ayuntamientos%202013_v20140709.xls",
    2014: "/sgfal/dgcfel/deudaviva/deuda%20viva%20ayuntamientos%202014__ovel_20150630.xls",
    2015: "/sgfal/dgcfel/deudaviva/deuda%20viva%20ayuntamientos%202015__ovel_20160506.xls",
    2016: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2016/"
          "deuda_viva_ayuntamientos_2016__ovel_20170630.xlsx",
    2017: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2017/"
          "deuda%20viva%20ayuntamientos%20201712.xls",
    2018: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2018/"
          "deuda_viva_ayuntamientos_20181231.xls",
    2019: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2019/"
          "deuda_viva_ayuntamientos_20191231.xls",
    2020: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2020/"
          "deuda-viva-ayuntamientos-20201231.xls",
    2021: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2021/"
          "deuda-viva-ayuntamientos-20211231.xlsx",
    2022: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2022/"
          "deuda-viva-ayuntamientos-202212.xlsx",
    2023: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2023/"
          "deuda-viva-ayuntamientos-202312.xlsx",
    2024: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2024/"
          "deuda-viva-ayuntamientos-202412.xlsx",
    2025: "/cdi/sist%20financiacion%20y%20deuda/informacioneells/2025/"
          "deuda-viva-ayuntamientos-202512.xlsx",
}

_RE_SERIE_EXTERNA = re.compile(rf"^{PREFIJO}:(\d{{4}})$")


@dataclass(frozen=True)
class DeudaDato:
    anyo: int
    periodo_codigo: str        # 'A': un saldo a 31 de diciembre por ejercicio
    periodo: str
    valor: float | None
    tipo_dato: str
    fecha: date | None


@dataclass
class DeudaSerie:
    cod: str                   # 'deuda_viva:<codigo INE>' — no choca con CONPREL
    nombre: str
    unidad: str
    nivel: str
    codigo_ine: str | None
    metadata: dict[str, str]
    datos: list[DeudaDato] = field(default_factory=list)


def es_recurso(serie_externa: str) -> bool:
    return serie_externa.startswith(f"{PREFIJO}:")


def ejercicio_de(serie_externa: str) -> int:
    m = _RE_SERIE_EXTERNA.match(serie_externa.strip())
    if not m or int(m.group(1)) not in URLS:
        raise ValueError(
            f"serie_externa de deuda viva no reconocida: {serie_externa!r} "
            f"(formato '{PREFIJO}:AAAA', ejercicios {min(URLS)}-{max(URLS)})"
        )
    return int(m.group(1))


def url_de(anyo: int) -> str:
    return _BASE + URLS[anyo]


def _texto(valor: object) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float):
        return str(int(valor)) if valor.is_integer() else repr(valor)
    texto = str(valor).strip()
    return texto[:-2] if texto.endswith(".0") else texto


def _tiene_cabecera(filas: list[list[str]]) -> bool:
    return any(f and f[0].strip() == "Ejercicio" for f in filas[:20])


def _hoja_detalle(content: bytes) -> tuple[list[list[str]], str]:
    """La PRIMERA hoja con la cabecera «Ejercicio» en sus primeras filas.

    Normalmente es la primera del libro, pero 2011 trae las hojas en otro orden
    (la primera es el formato resumido, sin ejercicio ni nombres): se elige por
    contenido, no por posición.
    """
    if content[:8] == _FIRMA_OLE2:
        import xlrd

        libro = xlrd.open_workbook(file_contents=content)
        for hoja in libro.sheets():
            filas = [[_texto(v) for v in hoja.row_values(r)] for r in range(hoja.nrows)]
            if _tiene_cabecera(filas):
                return filas, hoja.name
    elif content[:4] == _FIRMA_ZIP:
        nombres = xlsx.nombres_hojas(content)
        for indice, nombre in enumerate(nombres):
            filas = [[_texto(v) for v in f] for f in xlsx.leer_hoja(content, indice=indice)]
            if _tiene_cabecera(filas):
                return filas, nombre
    else:
        raise RuntimeError(f"Hacienda deuda viva: ni BIFF ni OOXML (cabecera {content[:8]!r})")
    raise RuntimeError("Hacienda deuda viva: ninguna hoja trae la cabecera 'Ejercicio'")


def fetch(session: PoliteSession, serie_externa: str) -> tuple[str, PoliteResponse, bytes]:
    """Descarga el libro y lo transcribe a un JSON estable (mismo criterio que CONPREL)."""
    anyo = ejercicio_de(serie_externa)
    url = url_de(anyo)
    resp = session.get(url)
    if not resp.content or resp.content[:4] not in (_FIRMA_OLE2[:4], _FIRMA_ZIP):
        raise RuntimeError(f"Hacienda {serie_externa}: la fuente no devolvió un Excel")
    filas, hoja = _hoja_detalle(resp.content)
    doc = {
        "recurso": serie_externa, "url": url, "hoja": hoja, "filas": filas,
        "n_filas": len(filas), "bytes_original": len(resp.content),
        "sha256_original": hashlib.sha256(resp.content).hexdigest(),
    }
    contenido = json.dumps(doc, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8")
    sintetica = PoliteResponse(url=resp.url, status=resp.status, content=contenido,
                               headers=resp.headers)
    return url, sintetica, contenido


def _columna(cabecera: list[str], *prefijos: str) -> int:
    norm = [re.sub(r"\s+", " ", c).strip().lower() for c in cabecera]
    for i, c in enumerate(norm):
        if any(c.startswith(p) for p in prefijos):
            return i
    raise RuntimeError(f"Hacienda deuda viva: falta la columna {prefijos!r} en {cabecera!r}")


def parse(
    payload: bytes, serie_externa: str, *, nombre: str, unidad: str, minimo: int = 7000
) -> list[DeudaSerie]:
    """Una serie por municipio con el saldo del ejercicio (en miles de euros)."""
    anyo = ejercicio_de(serie_externa)
    try:
        filas = json.loads(payload.decode("utf-8"))["filas"]
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError) as exc:
        raise RuntimeError(f"Hacienda {serie_externa}: transcripción ilegible ({exc})") from exc

    i_cab = next((i for i, f in enumerate(filas) if f and f[0].strip() == "Ejercicio"), None)
    if i_cab is None:
        raise RuntimeError(f"Hacienda {serie_externa}: sin fila de cabecera 'Ejercicio'")
    cabecera = filas[i_cab]
    c_prov = _columna(cabecera, "código provincia", "codigo provincia")
    c_mun = _columna(cabecera, "código municipio", "codigo municipio")
    c_nom = _columna(cabecera, "municipio")
    c_deuda = _columna(cabecera, "deuda viva")

    series: dict[str, DeudaSerie] = {}
    for fila in filas[i_cab + 1:]:
        if not fila or fila[0].strip() != str(anyo):
            continue  # la fila técnica de 2017, el TOTAL y las vacías no son municipios
        prov, mun = fila[c_prov].strip(), fila[c_mun].strip()
        if not (prov.isdigit() and mun.isdigit()):
            continue
        codigo = prov.zfill(2) + mun.zfill(3)
        bruto = fila[c_deuda].strip() if c_deuda < len(fila) else ""
        try:
            valor = float(bruto.replace(",", ".")) if bruto else None
        except ValueError:
            valor = None
        if codigo in series:
            raise RuntimeError(f"Hacienda {serie_externa}: municipio {codigo} repetido")
        series[codigo] = DeudaSerie(
            cod=f"{PREFIJO}:{codigo}",
            nombre=f"{nombre} — {fila[c_nom].strip()}",
            unidad=unidad, nivel=NIVEL, codigo_ine=codigo, metadata={},
            datos=[DeudaDato(anyo=anyo, periodo_codigo="A", periodo=str(anyo),
                             valor=valor, tipo_dato="", fecha=None)],
        )
    if len(series) < minimo:
        raise RuntimeError(
            f"Hacienda {serie_externa}: solo {len(series)} municipios; "
            f"¿cambió el formato del fichero?"
        )
    return sorted(series.values(), key=lambda s: s.cod)
