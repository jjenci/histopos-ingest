"""Fuente Hacienda — presupuestos municipales (CONPREL, CDI de la SGFAL).

Endpoint: ``serviciostelematicosext.hacienda.gob.es/SGFAL/CONPREL/Consulta/DescargaFichero``

**No es la `hacienda_datos_abiertos` del catálogo.** Esa entrada es la landing
RISP del Ministerio (política y un catálogo DCAT sin `downloadURL`); el dato de
verdad —presupuestos por ayuntamiento, en euros— vive en CONPREL, aplicación de
la Central de Información Económico-Financiera (`hacienda_central_informacion`),
verificado el 2026-08-20. Ver `docs/ingesta-hacienda.md`.

Un fichero por (CCAA, ejercicio): la descarga exige `CCAA` como parámetro, así
que —al revés que el SEPE, donde un fichero anual trae TODOS los municipios—
aquí hace falta un recurso por comunidad autónoma. `serie_externa` es
``'{ejercicio}:{ccaa}'``.

── Por qué el CCAA 0 (el agregado nacional) no se ingiere ────────────────────
El fichero sin CCAA (`EP{año}C00.xls`) también existe, pero son AGREGADOS —cifras
por comunidad autónoma, elevadas a partir de una muestra ponderada por
población— y no observaciones por municipio. Ingerirlos publicaría un número
distinto al que sale de sumar los municipios reales de esa comunidad, y sin
poder distinguir uno de otro en el mapa. Por el mismo motivo se excluyen Ceuta y
Melilla (`CCAA=18/19`): sus ficheros no traen hoja de detalle por entidad (el
libro tiene 6 hojas en vez de ~21, y la última es la clasificación por cuentas de
la propia ciudad autónoma, no un listado de municipios).

── Las cuatro trampas del fichero, medidas sobre ficheros reales ─────────────

1. **`Tip` != 'A00' cuela diputaciones y mancomunidades.** Cada hoja mezcla
   ayuntamientos (`A00`) con diputaciones (`D00`), mancomunidades (`M00`),
   entidades menores (`E01`…), consorcios (`R00`)… Sin filtrar por `Tip`, `Pr`+
   `Cor` colisiona: una diputación y su ayuntamiento cabecera pueden compartir
   provincia y correlativo con un municipio real de otra fila.

2. **`Estado Inf. = 'N'` son CEROS FALSOS, no ceros reales.** ~600-900 filas por
   ejercicio (643 en 2024, entre ellas Vitoria-Gasteiz) traen todas las columnas
   económicas a 0.0 con `Estado Inf.='N'`: es el marcador de "esta entidad no
   informó todavía", no un presupuesto nulo. Publicarlas metería un cero de
   verdad donde solo hay ausencia de dato. Algún (CCAA, ejercicio) las tiene
   TODAS a 'N' (Navarra en 2013: sus 272 municipios, ninguno informó ese año) —
   es un hueco real de la fuente, como diciembre de 2020 en el SEPE, y
   `parse_recurso` publica cero series sin lanzar en vez de confundirlo con un
   cambio de esquema.

3. **Las columnas de "Total ingresos"/"Total gastos" NO están en una posición
   fija.** El número de columnas de desglose cambia de un ejercicio a otro (2020
   añade "Fondo de contingencia", 2010 no lo tiene), así que localizarlas por
   posición desplazaría los totales. Se buscan por el TEXTO de la cabecera
   (`'total ingresos'`, primer `'total gastos'` tras esa columna), que sí es
   estable. `Pr`/`Cor`/`Tip`/`Nombre`/`Pobla`/`Estado Inf.` sí son estables por
   posición (columnas 0-5 en todos los ejercicios comprobados) y se leen así.

4. **El fichero cambia de formato a mitad de década.** 2010-2024 son BIFF
   (`.xls` legacy, como el SEPE); 2025 en adelante es OOXML (`.xlsx`). Los dos
   formatos se transcriben al MISMO documento JSON (ver `transcribir`), así que
   el parser no sabe ni le importa cuál fue.

── Qué publica: "Total gastos", no "Total ingresos" ──────────────────────────
Los dos difieren (un ayuntamiento puede cerrar con déficit o superávit
presupuestario) y el indicador es `presupuesto` — "Presupuesto / gasto
público" —, así que se publica el gasto total consolidado (créditos iniciales),
que es la magnitud que responde a "cuánto presupuesto maneja este
ayuntamiento". Es EXTENSIVA (se agrega por suma), como el resto de magnitudes
fiscales: por eso esta fuente, sin ingerir un solo dato de provincia/CCAA/
nacional, llena esos tres niveles por rollup.

── El código de municipio es `Pr` (provincia) + `Cor` (correlativo) ──────────
Verificado contra `geo.municipio`: `Pr=8, Cor=1` → `08001` (Abrera, Barcelona).
Es la misma composición que usa el INE, así que no hace falta tabla de
traducción — solo rellenar cada parte a su ancho (2 y 3 dígitos).

── El blob es una TRANSCRIPCIÓN, no el fichero ────────────────────────────────
Mismo motivo que el SEPE y el Maddison: un BIFF empieza por la cabecera OLE2
(NUL incluido) y un XLSX es un ZIP; ninguno de los dos es admisible en
`raw_snapshots.content_sample`, que es `text`. Se transcribe SOLO la hoja de
detalle por entidad (la última del libro) — no las ~20 hojas de tablas
agregadas que trae cada fichero y que esta fuente no usa — con el nombre de la
hoja, la URL, el tamaño y el SHA-256 del original dentro, para que el fichero
publicado siga siendo verificable.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date

from ..net import PoliteResponse, PoliteSession
from . import xlsx

BASE_URL = "https://serviciostelematicosext.hacienda.gob.es/SGFAL/CONPREL/Consulta/DescargaFichero"

SEP = ":"

NIVEL = "municipio"

# Firma de fichero: BIFF legacy (OLE2) vs OOXML (ZIP). No se confía en la
# extensión que declara la fuente (siempre dice `.xls`, aunque desde 2025
# sirva un `.xlsx` de verdad).
_FIRMA_OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_FIRMA_ZIP = b"PK\x03\x04"

# Tipo de entidad de los ayuntamientos. El resto de `Tip` (diputaciones,
# mancomunidades, entidades menores, consorcios…) no son municipios.
#
# El código NO es literalmente 'A00' en todos los ejercicios: 2010-2013 lo
# publican como 'A' a secas (medido), 2014 en adelante como 'A00'. Se compara
# sin los ceros finales para cubrir las dos formas sin necesitar una lista por
# año — 'D00' (diputación) sigue sin colar porque no empieza por 'A'.
def _es_municipio(tip: str) -> bool:
    return tip.rstrip("0") == "A"

# Marcador de "esta entidad no ha informado": las cifras vienen a 0.0 y NO son
# un presupuesto real. Cualquier otro valor de `Estado Inf.` (visto: 'C', 'E')
# se admite: la fuente no documenta otro caso de dato ausente.
ESTADO_SIN_INFORMAR = "N"

_RE_SERIE_EXTERNA = re.compile(r"^(\d{4}):(\d{1,2})$")


@dataclass(frozen=True)
class HaciendaDato:
    anyo: int
    periodo_codigo: str        # 'A': la fuente publica un presupuesto por ejercicio
    periodo: str                # etiqueta canónica: str(anyo)
    valor: float | None
    tipo_dato: str               # siempre '': las filas sin informar se descartan al parsear
    fecha: date | None           # None, como el resto de fuentes anuales (WDI, Maddison)


@dataclass
class HaciendaSerie:
    cod: str                     # serie_externa única en el proveedor: el código INE
    nombre: str
    unidad: str
    nivel: str                   # 'municipio'
    codigo_ine: str | None
    metadata: dict[str, str]  # VACÍO, como el SEPE
    datos: list[HaciendaDato] = field(default_factory=list)


# ── `serie_externa`: ejercicio + CCAA, en un solo identificador ───────────────


def parse_serie_externa(serie_externa: str) -> tuple[int, int]:
    """Parte `'{ejercicio}:{ccaa}'` en (ejercicio, ccaa)."""
    m = _RE_SERIE_EXTERNA.match((serie_externa or "").strip())
    if m is None:
        raise ValueError(
            f"Hacienda: serie_externa {serie_externa!r} mal formada; "
            f"se esperaba '{{ejercicio}}{SEP}{{ccaa}}', p.ej. '2020{SEP}9'"
        )
    return int(m.group(1)), int(m.group(2))


def url_del_recurso(serie_externa: str) -> str:
    ejercicio, ccaa = parse_serie_externa(serie_externa)
    return (
        f"{BASE_URL}?CCAA={ccaa}&TipoDato=Presupuestos"
        f"&Ejercicio={ejercicio}&TipoPublicacion=Definitiva"
    )


# ── Transcripción del fichero (BIFF o XLSX) a un documento estable ────────────


def _texto(valor: object) -> str:
    """Celda a texto, quitando el `.0` con el que BIFF tipa como float todo número."""
    if valor is None:
        return ""
    if isinstance(valor, float):
        return str(int(valor)) if valor.is_integer() else str(valor)
    texto = str(valor).strip()
    return texto[:-2] if texto.endswith(".0") else texto


def _leer_hoja_detalle(content: bytes) -> tuple[list[list[str]], str]:
    """Filas (como texto) de la ÚLTIMA hoja del libro, y su nombre.

    Es la hoja de detalle por entidad: el nombre cambia con cada CCAA (el de la
    propia comunidad), así que se localiza por POSICIÓN, no por nombre — al
    revés que el Maddison, donde la hoja tiene un nombre fijo.
    """
    if content[:8] == _FIRMA_OLE2:
        import xlrd

        libro = xlrd.open_workbook(file_contents=content)
        hoja = libro.sheet_by_index(libro.nsheets - 1)
        filas = [[_texto(v) for v in hoja.row_values(r)] for r in range(hoja.nrows)]
        return filas, hoja.name
    if content[:4] == _FIRMA_ZIP:
        nombres = xlsx.nombres_hojas(content)
        if not nombres:
            raise RuntimeError("Hacienda: el .xlsx no declara ninguna hoja")
        indice = len(nombres) - 1
        filas_crudas = xlsx.leer_hoja(content, indice=indice)
        filas = [[_texto(v) for v in fila] for fila in filas_crudas]
        return filas, nombres[indice]
    raise RuntimeError(
        "Hacienda: el fichero no es ni BIFF (.xls) ni OOXML (.xlsx) — "
        f"cabecera {content[:8]!r}"
    )


def transcribir(content: bytes, *, url: str, recurso: str) -> bytes:
    """Convierte el fichero (BIFF o XLSX) en un documento JSON estable byte a byte.

    Mismo criterio que `sources/sepe.py`: `sort_keys` y separadores sin espacios
    para que dos capturas del mismo fichero den el mismo `snapshot_hash`. El
    SHA-256 y el tamaño del original viajan dentro, así que el fichero publicado
    sigue siendo verificable aunque el blob ya no sean sus bytes.
    """
    filas, nombre_hoja = _leer_hoja_detalle(content)
    doc = {
        "recurso": recurso,
        "url": url,
        "hoja": nombre_hoja,
        "filas": filas,
        "n_filas": len(filas),
        "bytes_original": len(content),
        "sha256_original": hashlib.sha256(content).hexdigest(),
    }
    return json.dumps(
        doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def fetch_recurso(
    session: PoliteSession, serie_externa: str
) -> tuple[str, PoliteResponse, bytes]:
    url = url_del_recurso(serie_externa)
    resp = session.get(url)
    if not resp.content:
        raise RuntimeError(f"Hacienda {serie_externa}: la fuente devolvió un fichero vacío")
    if resp.content[:4] not in (_FIRMA_OLE2[:4], _FIRMA_ZIP):
        raise RuntimeError(
            f"Hacienda {serie_externa}: la fuente no devolvió un Excel "
            f"(¿CCAA o ejercicio sin publicar?)"
        )
    contenido = transcribir(resp.content, url=url, recurso=serie_externa)
    sintetica = PoliteResponse(
        url=resp.url, status=resp.status, content=contenido, headers=resp.headers
    )
    return url, sintetica, contenido


# ── Lectura de la transcripción ─────────────────────────────────────────────


def _filas_transcritas(content: bytes) -> list[list[str]]:
    try:
        doc = json.loads(content.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Hacienda: la transcripción no es JSON válido ({exc})") from exc
    filas = doc.get("filas")
    if not isinstance(filas, list):
        raise RuntimeError("Hacienda: la transcripción no trae 'filas'")
    return [list(f) for f in filas]


def _fila_cabecera(filas: list[list[str]]) -> tuple[int, list[str]]:
    """Localiza la fila de cabecera por el texto de su columna `Estado Inf.`.

    No se asume una posición fija: aunque en todos los ejercicios comprobados
    es la fila 6, apoyarse en el texto es lo mismo que hace `_col_total` para
    las columnas y evita una segunda asunción de forma.
    """
    for i, fila in enumerate(filas):
        if len(fila) > 5 and _texto(fila[5]).lower().startswith("estado inf"):
            return i, fila
    raise RuntimeError(
        "Hacienda: no se encontró la fila de cabecera (columna 'Estado Inf.') "
        "— el fichero ha cambiado de forma"
    )


def _col_total(cabecera: list[str], etiqueta: str, *, desde: int = 0) -> int:
    for i in range(desde, len(cabecera)):
        if _texto(cabecera[i]).strip().lower() == etiqueta:
            return i
    raise RuntimeError(f"Hacienda: no se encontró la columna {etiqueta!r} en la cabecera")


def normalizar_codigo(pr: str, cor: str) -> str:
    """`Pr` + `Cor` a código INE de 5 dígitos (`8`, `1` → `08001`)."""
    return f"{pr.zfill(2)}{cor.zfill(3)}"


def _valor(celda: str) -> float | None:
    if not celda:
        return None
    try:
        return float(celda)
    except ValueError:
        raise ValueError(f"Hacienda: valor no numérico {celda!r}") from None


# ── Parseo ────────────────────────────────────────────────────────────────────


def parse_recurso(
    payload: bytes, serie_externa: str, *, nombre: str, unidad: str
) -> list[HaciendaSerie]:
    """Convierte un fichero (CCAA, ejercicio) en una serie por municipio.

    Una serie = un municipio: `cod` es el código INE, así que los ficheros de
    los 16 ejercicios van llenando la MISMA serie en vez de trocearla.
    """
    ejercicio, _ccaa = parse_serie_externa(serie_externa)
    filas = _filas_transcritas(payload)
    idx_cabecera, cabecera = _fila_cabecera(filas)
    col_ingresos = _col_total(cabecera, "total ingresos")
    col_gastos = _col_total(cabecera, "total gastos", desde=col_ingresos + 1)

    series: list[HaciendaSerie] = []
    n_municipios = 0  # filas de tipo municipio, informen o no (detecta cambios de esquema)
    for fila in filas[idx_cabecera + 1 :]:
        if len(fila) <= col_gastos:
            continue
        tip = _texto(fila[2]).strip().upper()
        if not _es_municipio(tip):
            continue
        n_municipios += 1
        estado = _texto(fila[5]).strip().upper()
        if estado == ESTADO_SIN_INFORMAR:
            continue

        pr, cor = _texto(fila[0]), _texto(fila[1])
        if not pr or not cor:
            continue
        codigo = normalizar_codigo(pr, cor)
        contexto = f"{serie_externa} {codigo}"
        try:
            valor = _valor(fila[col_gastos])
        except ValueError as exc:
            raise ValueError(f"{contexto}: {exc}") from None

        municipio = _texto(fila[3])
        series.append(
            HaciendaSerie(
                cod=codigo,
                nombre=f"{nombre} — {municipio}" if municipio else nombre,
                unidad=unidad,
                nivel=NIVEL,
                codigo_ine=codigo,
                metadata={},
                datos=[
                    HaciendaDato(
                        anyo=ejercicio,
                        periodo_codigo="A",
                        periodo=str(ejercicio),
                        valor=valor,
                        tipo_dato="",
                        fecha=None,
                    )
                ],
            )
        )

    if not n_municipios:
        # Ni una fila de tipo municipio: el esquema ha cambiado (columna `Tip`
        # movida o renombrada). Si HABÍA filas de municipio pero todas con
        # `Estado Inf.='N'` (visto: Navarra en 2013, que ese año no informó a
        # CONPREL ningún ayuntamiento), no es un fallo de parseo — es un hueco
        # real de la fuente, como diciembre de 2020 en el SEPE — y `series`
        # se devuelve vacía sin lanzar.
        raise RuntimeError(
            f"Hacienda {serie_externa}: el fichero no tiene ninguna fila de "
            f"ayuntamiento reconocible (¿cambió el esquema?)"
        )
    return series
