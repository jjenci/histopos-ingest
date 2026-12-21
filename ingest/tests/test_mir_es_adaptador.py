"""El adaptador de Senado, europeas y municipales (`mir_es.construir`), sin red ni BD.

Escaños esperados = los oficiales del Ministerio (fichero 08, o 06/12 en municipales),
de los recortes de 2019 descritos en `test_mir_es.py`. Lo que se fija:

- Senado 10N 2019: Baleares en tres circunscripciones insulares (3 + 1 + 1), Soria (4)
  y Ceuta (2). Los escaños por partido salen del 08 y coinciden con el voto limitado.
  Los votos de un partido son los de su candidato más votado, no la suma.
- Casos de error: si la suma de escaños de una circunscripción no da su magnitud,
  se aborta antes de cargar.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from datamaps_ingest.sources import mir_es
from datamaps_ingest.sources.elecciones_base import ValidacionError

FIX = Path(__file__).parent / "fixtures" / "mir_es_2019_recorte"


def _ficheros(carpeta: str, tipo: str, anio: int, mes: int) -> dict[str, bytes]:
    dats = {p.name: p.read_bytes() for p in (FIX / carpeta).iterdir()}
    return mir_es.ficheros_por_nn(tipo, anio, mes, dats)


def _escanos_por_sigla(carga: mir_es.CargaMir) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for f in carga.filas:
        if f.escanos:
            out.setdefault(f.circ_codigo, {})[carga.reps[f.sigla]] = f.escanos
    return out


# ── Senado ───────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def senado() -> mir_es.CargaMir:
    return mir_es.construir("03", _ficheros("senado_201911", "03", 2019, 11))


def test_senado_meta(senado: mir_es.CargaMir) -> None:
    m = senado.meta
    assert (m.slug, m.jurisdiccion_id, m.tipo) == ("senado-2019-11-10", "ES-SE", "senado")
    assert m.denominacion == "Senado 10N 2019" and m.esquema_circ == "es_senado_circ"


def test_senado_circunscripciones_y_magnitudes(senado: mir_es.CargaMir) -> None:
    circs = {c.codigo: c for c in senado.circunscripciones}
    assert {k: c.escanos for k, c in circs.items()} == {
        "071": 3, "072": 1, "073": 1, "42": 4, "51": 2}
    # Las provincias reutilizan su entidad; las islas son entidades nuevas.
    assert circs["42"].esquema_existente == ("ine_provincia", "42")
    assert circs["071"].esquema_existente is None and circs["071"].nombre == "Mallorca"
    # Votos por elector: 3 en provincia, 2 en Ceuta y Mallorca, 1 en las islas pequeñas.
    assert {k[0]: v[1] for k, v in senado.reglas_circ.items()} == {
        "071": 2, "072": 1, "073": 1, "42": 3, "51": 2}
    assert all(m is None for m, _ in senado.reglas_circ.values())


def test_senado_escanos_iguales_a_los_oficiales(senado: mir_es.CargaMir) -> None:
    """Senado 10N 2019 (BOE de proclamación): Mallorca PSOE 2 + PP 1, Menorca PP,
    Eivissa-Formentera PSOE, Soria PP 2 + PSOE 2, Ceuta PP + Vox."""
    assert _escanos_por_sigla(senado) == {
        "071": {"PSOE": 2, "PP": 1},
        "072": {"PP": 1},
        "073": {"PSOE": 1},
        "42": {"PP": 2, "PSOE": 2},
        "51": {"PP": 1, "VOX": 1},
    }
    assert senado.validaciones["escanos_tier1"] == 11
    assert senado.validaciones.get("discrepancias_algoritmo", 0) == 0
    assert senado.avisos == []


def test_senado_votos_de_partido_son_el_maximo_de_sus_candidatos(
    senado: mir_es.CargaMir,
) -> None:
    ficheros = _ficheros("senado_201911", "03", 2019, 11)
    v08 = [v for v in mir_es.parse_08(ficheros["08"]) if v.provincia == "42"]
    senadores = mir_es.parse_04_senado(ficheros["04"])
    reps = mir_es.representantes(mir_es.parse_03(ficheros["03"]))
    pp = [v.votos for v in v08 if reps[senadores[v.codigo].candidatura] == "000083"]
    assert len(pp) == 3   # el PP presenta 3 candidatos en Soria (3 votos por elector)
    fila = next(f for f in senado.filas if f.circ_codigo == "42" and f.sigla == "000083")
    assert fila.votos == max(pp) < sum(pp)
    assert senado.votos_provincia[("42", "000083")] == max(pp)
    assert senado.escanos_provincia[("07", "000094")] == 3   # PSOE: 2 Mallorca + 1 Eivissa


def test_senado_municipios_e_islas(senado: mir_es.CargaMir) -> None:
    assert sorted(senado.islas) == ["071", "072", "073"]
    assert all(m.startswith("07") for ms in senado.islas.values() for m in ms)
    assert ("51", "001") in senado.totales_municipio
    assert ("42", "") in senado.totales_provincia
    # El total provincial de Baleares sale de la fila de la provincia (distrito 9).
    assert senado.totales_provincia[("07", "")].censo > 0


def test_senado_aborta_si_los_elegidos_no_dan_la_magnitud() -> None:
    ficheros = _ficheros("senado_201911", "03", 2019, 11)
    lineas = ficheros["08"].decode("latin-1").splitlines()
    # Le quitamos el escaño a un elegido de Soria.
    i = next(i for i, x in enumerate(lineas) if x[11:13] == "42" and x[28:33] == "00001")
    lineas[i] = lineas[i][:28] + "00000"
    roto = {**ficheros, "08": ("\n".join(lineas) + "\n").encode("latin-1")}
    with pytest.raises(ValidacionError, match="42: 3 elegidos en el 08 y magnitud 4"):
        mir_es.construir("03", roto)


def test_ficheros_por_nn_exige_todos() -> None:
    dats = {p.name: p.read_bytes() for p in (FIX / "senado_201911").iterdir()}
    dats.pop("04031911.DAT")
    with pytest.raises(ValueError, match="falta 04031911.DAT"):
        mir_es.ficheros_por_nn("03", 2019, 11, dats)


# ── Europeas ─────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def europeas() -> mir_es.CargaMir:
    return mir_es.construir("07", _ficheros("europeas_201905", "07", 2019, 5))


def test_europeas_circunscripcion_unica_con_los_54_oficiales(europeas: mir_es.CargaMir) -> None:
    m = europeas.meta
    assert (m.slug, m.jurisdiccion_id, m.escanos_totales) == ("europeas-2019-05-26", "ES-EP", 54)
    [circ] = europeas.circunscripciones
    assert circ.esquema_existente == ("iso_3166_1_alpha3", "ESP") and circ.escanos == 54
    # Siglas ya normalizadas como en el catálogo español (Cs → CS).
    assert _escanos_por_sigla(europeas) == {"ES": {
        "PSOE": 20, "PP": 12, "CS": 7, "PODEMOS-IU": 6, "VOX": 3,
        "AHORA REPÚBLICAS": 3, "JUNTS": 2, "CEUS": 1}}
    assert europeas.validaciones.get("discrepancias_algoritmo", 0) == 0
    assert europeas.reglas_circ == {}


def test_europeas_desglose_provincial_y_municipal(europeas: mir_es.CargaMir) -> None:
    # Soria: votos del 08 provincial (CERA incluido), sin escaños (solo hay nacionales).
    assert europeas.votos_provincia[("42", "000003")] > 0
    assert set(europeas.escanos_provincia.values()) == {0}
    assert ("42", "173", "000003") in europeas.votos_municipio
    assert ("42", "") in europeas.totales_provincia


# ── Municipales ──────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def municipales() -> mir_es.CargaMir:
    return mir_es.construir("04", _ficheros("municipales_201905", "04", 2019, 5))


def test_municipales_soria_hasta_municipio(municipales: mir_es.CargaMir) -> None:
    m = municipales.meta
    assert (m.slug, m.jurisdiccion_id, m.esquema_circ) == (
        "municipales-2019-05-26", "ES-MU", "ine_municipio")
    assert m.escanos_totales is None     # 67.000 concejales: va por ayuntamiento
    circs = {c.codigo: c for c in municipales.circunscripciones}
    assert len(circs) == 183            # 29 de 250 habitantes o más + 154 menores
    assert circs["42173"].escanos == 21 and circs["42173"].esquema_existente == (
        "ine_municipio", "42173")


def test_municipales_concejales_iguales_a_los_oficiales(municipales: mir_es.CargaMir) -> None:
    """Los concejales por candidatura son los del 06 (distrito 99) y los del 12; su
    suma por municipio no pasa nunca de la magnitud (si queda por debajo, son
    vacantes: listas que no cubren todos los puestos)."""
    ficheros = _ficheros("municipales_201905", "04", 2019, 5)
    oficial = sum(v.obtenidos for v in mir_es.parse_06(ficheros["06"]) if v.distrito == "99")
    oficial += sum(c.elegido for c in mir_es.parse_12(ficheros["12"]))
    assert municipales.validaciones["escanos_tier1"] == oficial == 779
    magn = {c.codigo: c.escanos for c in municipales.circunscripciones}
    assert sum(magn.values()) == 779 + municipales.validaciones["vacantes"]
    # Soria capital: PSOE 12 de 21.
    soria = {municipales.reps[f.sigla]: f.escanos for f in municipales.filas
             if f.circ_codigo == "42173" and f.escanos}
    assert sum(soria.values()) == 21 and soria["PSOE"] == 12


def test_municipales_magnitudes_loreg_y_listas_abiertas(municipales: mir_es.CargaMir) -> None:
    v = municipales.validaciones
    assert v.get("magnitud_distinta_loreg", 0) == 0
    assert v["municipios_menos_250"] == 154
    reglas = municipales.reglas_circ
    assert ("42173", 1) not in reglas                       # D'Hondt: la regla de ES-MU
    pequenos = [k for k, (m, _) in reglas.items() if m == "mayoritario_plurinominal"]
    assert len(pequenos) == 154
    assert {vpe for _m, vpe in reglas.values()} <= {1, 2, 4}
    assert v.get("concejo_abierto", 0) == sum(1 for _m, vpe in reglas.values() if vpe == 1)


def test_municipales_listas_locales_a_es_mu(municipales: mir_es.CargaMir) -> None:
    assert municipales.locales, "Soria tiene agrupaciones de electores de un solo pueblo"
    assert all(ine.startswith("42") and len(ine) == 5 for ine in municipales.locales.values())
    assert all(r in municipales.reps for r in municipales.locales)
    # Los partidos nacionales no son locales.
    psoe = next(r for r, s in municipales.reps.items() if s == "PSOE")
    assert psoe not in municipales.locales


def test_municipales_aborta_si_hay_mas_concejales_que_magnitud() -> None:
    ficheros = _ficheros("municipales_201905", "04", 2019, 5)
    lineas = ficheros["05"].decode("latin-1").splitlines()
    i = next(i for i, x in enumerate(lineas) if x[11:16] == "42173")
    lineas[i] = lineas[i][:213] + "020" + lineas[i][216:]      # Soria: 20 en vez de 21
    roto = {**ficheros, "05": ("\n".join(lineas) + "\n").encode("latin-1")}
    with pytest.raises(ValidacionError, match="42173: 21 concejales elegidos y magnitud 20"):
        mir_es.construir("04", roto)
