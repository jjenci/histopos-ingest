"""El adaptador de ChronoAtlas, sin BD ni red: captura fijada, YAML, fechas, informe y cruces.

La mini-instantánea de `fixtures/chronoatlas` es sintética (su README lo cuenta): los cruces de
verdad son CC BY y CC BY-NC-SA y no pueden entrar en este repositorio. Con BD:
`test_chronoatlas_db.py`.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from datamaps_ingest import hist_fuentes as hf
from datamaps_ingest.hist_fuentes import Captura, VersionNoFijada
from datamaps_ingest.sources import chronoatlas as ca

FIX = Path(__file__).parent / "fixtures" / "chronoatlas"
COMMIT = "4df9d52a523d0140815959902db25170844ed01f"
TIPOS = {
    "alfa-tratado-1931": ("treaty", ""),
    "beta-idus-44ac": ("battle", "Nota del tipo."),
    "gamma-anio-cero": ("war", ""),
    "kappa-intervalo": ("war", ""),
    "iota-participante-raro": ("treaty", ""),
    "delta-sin-fuentes": ("treaty", ""),
    "epsilon-fecha-rota": ("treaty", ""),
    "zeta-remoto": ("treaty", ""),
    "theta-yaml-raro": ("treaty", ""),
    # eta-sin-tipo no está: es lo que se prueba.
}


def _rutas() -> list[str]:
    return sorted(str(p.relative_to(FIX)) for p in FIX.rglob("*")
                  if p.is_file() and p.name != "README.md" or p == FIX / "data/README.md")


def _licencia(ruta: str) -> str:
    if "/cliopatria/" in ruta:
        return "CC-BY-4.0"
    return "CC-BY-NC-SA-4.0" if "/cshapes-2-0/" in ruta else "CC0-1.0"


def _catalogo(path: Path, tocar: dict[str, bytes] | None = None) -> Path:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(("ruta", "sha256", "bytes", "licencia", "uso"))
        for r in _rutas():
            b = (tocar or {}).get(r, (FIX / r).read_bytes())
            w.writerow((r, hashlib.sha256(b).hexdigest(), len(b), _licencia(r), "x"))
    return path


def _tar(path: Path, *, prefijo: str = "", modo: str = "w",
         cambia: dict[str, bytes] | None = None, sin: tuple[str, ...] = (),
         nuevos: tuple[str, ...] = ()) -> Path:
    with tarfile.open(path, modo) as t:
        for r in nuevos:
            info = tarfile.TarInfo(prefijo + r)
            info.size = 2
            t.addfile(info, io.BytesIO(b"{}"))
        ruido = tarfile.TarInfo(prefijo + "data/imports/cshapes-2-0/shapes/enorme.geojson")
        ruido.size = 2
        t.addfile(ruido, io.BytesIO(b"{}"))
        for r in _rutas():
            if r in sin:
                continue
            b = (cambia or {}).get(r, (FIX / r).read_bytes())
            info = tarfile.TarInfo(prefijo + r)
            info.size = len(b)
            t.addfile(info, io.BytesIO(b))
    return path


@pytest.fixture()
def catalogo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ruta = _catalogo(tmp_path / "ficheros.csv")
    monkeypatch.setattr(ca, "CSV_FICHEROS", ruta)
    monkeypatch.setattr(ca, "TIPOS_EVENTO", TIPOS)
    return ruta


@pytest.fixture()
def captura(catalogo: Path, tmp_path: Path) -> Captura:
    return ca.capturar(None, _tar(tmp_path / "c.tar"))


@pytest.fixture()
def lote(captura: Captura) -> hf.Lote:
    return ca.normaliza(captura)


def _fila(lote: hf.Lote, locator: str) -> hf.FilaInforme:
    return next(i for i in lote.informe if i.locator == locator)


def _evento(lote: hf.Lote, eid: str) -> ca.Evento:
    return next(e for e in lote.extra["eventos"] if e.id == eid)


def _cruces(lote: hf.Lote, origen: str) -> list[ca.Cruce]:
    return [x for x in lote.extra["cruces"] if x.ref_origen == origen]


# ── El fixture ────────────────────────────────────────────────────────────────


def test_el_fixture_lleva_su_licencia_y_su_atribucion() -> None:
    texto = (FIX / "README.md").read_text(encoding="utf-8")
    for debe in ("sintéticos", "CC0 1.0", "CC BY-NC-SA 4.0", "Cliopatria", "Schvitz"):
        assert debe in texto


# ── Lo fijado de verdad ───────────────────────────────────────────────────────


def test_el_catalogo_real_cuadra_con_lo_que_se_lee() -> None:
    filas = ca.ficheros_fijados()
    rutas = [f.ruta for f in filas]
    assert len(rutas) == len(set(rutas)) == 88
    for f in filas:
        assert len(f.sha256) == 64 and f.bytes > 0, f
    # data/LICENSE, el mismo que exige `ejecuta` por hist_fuentes_versiones.csv.
    licencia = next(f for f in filas if f.ruta == ca.RUTA_LICENCIA)
    assert licencia.sha256 == hf.pin("chronoatlas", ca.RUTA_LICENCIA).sha256
    assert licencia.licencia == "CC0-1.0"
    # Nada de data/imports salvo los cruces, sus licencias y las relaciones de OHM.
    imports = {r for r in rutas if r.startswith("data/imports/")}
    assert imports == {
        "data/imports/openhistoricalmap/assertions.yaml",
        "data/imports/openhistoricalmap/LICENSE.md",
        *(f"data/imports/{d}/{n}" for d in ("cliopatria", "cshapes-2-0")
          for n in ("polity-crosswalk.yaml", "crosswalk-reviewed.yaml", "LICENSE.md")),
    }
    # Cada fila, con la licencia de su carpeta: ni un cruce con CC0.
    for f in filas:
        assert f.licencia == _licencia(f.ruta), f


def test_todos_los_eventos_reales_tienen_tipo() -> None:
    eventos = {Path(f.ruta).stem for f in ca.ficheros_fijados() if f.uso == "evento"}
    assert eventos == set(ca.TIPOS_EVENTO)


def test_la_url_cruda_es_la_del_commit_fijado() -> None:
    assert hf.pin("chronoatlas", ca.RUTA_LICENCIA).ref == COMMIT
    assert COMMIT in ca.URL_CRUDA.format(commit=COMMIT, ruta="x")


# ── YAML ──────────────────────────────────────────────────────────────────────


def test_lee_yaml_el_subconjunto() -> None:
    texto = """# comentario
id: alfa # al final
year: 1932-10-01
n: 5
lang: no
titulo: "Report: of \\"it\\" \\u00e9"
simple: 'it''s'
vacio:
lista: [a, b-c, 1]
area: { south: 10, west: -73 }
resumen: >-
  una
  dos

  tres
hijos:
  - x: 1
    y: >-
      plegado
    z:
      - uno
  - x: 2
autores:
- A. B. (editor)
- C
fin: si
"""
    assert ca.lee_yaml(texto) == {
        "id": "alfa", "year": "1932-10-01", "n": "5", "lang": "no",
        "titulo": 'Report: of "it" é', "simple": "it's", "vacio": None,
        "lista": ["a", "b-c", "1"], "area": {"south": "10", "west": "-73"},
        "resumen": "una dos\ntres",
        "hijos": [{"x": "1", "y": "plegado", "z": ["uno"]}, {"x": "2"}],
        "autores": ["A. B. (editor)", "C"], "fin": "si",
    }


@pytest.mark.parametrize("texto", [
    "a: |\n  literal\n",
    "a: &ancla 1\n",
    "a: *ancla\n",
    "a: uno\n  dos\n",
    "a: uno: dos\n",
    "a: 1\na: 2\n",
    "a: [x, [y]]\n",
    "a: \"sin cerrar\n",
    "a: \"\\q\"\n",
    "\ta: 1\n",
    "- a\nb: 1\n",
])
def test_lee_yaml_falla_en_lo_que_no_entiende(texto: str) -> None:
    with pytest.raises(ca.YamlNoAdmitido):
        ca.lee_yaml(texto)


def test_lee_yaml_vacio() -> None:
    assert ca.lee_yaml("") is None
    assert ca.lee_yaml("# solo un comentario\n") is None


# ── Captura ───────────────────────────────────────────────────────────────────


def test_el_extracto_solo_lleva_lo_cc0(captura: Captura) -> None:
    datos = json.loads(captura.contenido)
    assert datos["commit"] == COMMIT
    assert all(_licencia(r) == "CC0-1.0" for r in datos["ficheros"])
    assert ca.RUTA_LICENCIA not in datos["ficheros"]
    assert "data/events/alfa-tratado-1931.yaml" in datos["ficheros"]
    # El cruce de CShapes no puede acabar en un documento del raw lake con licencia CC0.
    assert b"cshapes-1" not in captura.contenido
    assert b"polity-crosswalk" not in captura.contenido
    assert captura.sha256 == hf.sha256(captura.contenido)
    assert captura.extension == "json"
    assert captura.http_status is None


def test_del_tar_solo_se_lee_lo_fijado(catalogo: Path, tmp_path: Path) -> None:
    captura = ca.capturar(None, _tar(tmp_path / "c.tar"))
    assert not any("enorme" in n for n in captura.extra)
    assert b"enorme" not in captura.contenido


def test_cada_fichero_fijado_viaja_en_la_captura(captura: Captura) -> None:
    assert set(captura.extra) == {
        ca.RUTA_LICENCIA, "cruces-cliopatria.csv", "cruces-cshapes_2_0.csv",
        *(f"data/imports/{d}/{n}" for d in ("cliopatria", "cshapes-2-0")
          for n in ("polity-crosswalk.yaml", "crosswalk-reviewed.yaml", "LICENSE.md"))}
    # Lo que exige `ejecuta`: el data/LICENSE real, aunque lo demás sea de juguete.
    hf._exige_captura_fijada("chronoatlas", captura)


def test_el_prefijo_de_github_y_el_gzip_dan_lo_mismo(catalogo: Path, tmp_path: Path) -> None:
    a = ca.capturar(None, _tar(tmp_path / "a.tar"))
    b = ca.capturar(None, _tar(tmp_path / "b.tar.gz", prefijo="chronoatlas-4df9d52/", modo="w:gz"))
    assert a.contenido == b.contenido
    assert ({k: v.contenido for k, v in a.extra.items()}
            == {k: v.contenido for k, v in b.extra.items()})


def test_la_descarga_da_lo_mismo_que_el_tar(catalogo: Path, tmp_path: Path) -> None:
    pedidas: list[str] = []

    def get(url: str) -> SimpleNamespace:
        pedidas.append(url)
        return SimpleNamespace(status=200, content=(FIX / url.split(f"/{COMMIT}/")[1]).read_bytes())

    b = ca.capturar(SimpleNamespace(get=get), None)
    a = ca.capturar(None, _tar(tmp_path / "a.tar"))
    assert a.contenido == b.contenido and b.http_status == 200
    assert len(pedidas) == len(_rutas())
    assert all(COMMIT in u and "/main/" not in u for u in pedidas)
    assert not any("enorme" in u for u in pedidas)


def test_un_sha256_distinto_no_se_ingiere(catalogo: Path, tmp_path: Path) -> None:
    ruta = "data/imports/cshapes-2-0/polity-crosswalk.yaml"
    original = (FIX / ruta).read_bytes()
    otro = original.replace(b"cshapes-1", b"cshapes-9")  # mismo tamaño
    with pytest.raises(VersionNoFijada, match="polity-crosswalk"):
        ca.capturar(None, _tar(tmp_path / "c.tar", cambia={ruta: otro}))


def test_otro_tamano_ni_se_lee(catalogo: Path, tmp_path: Path) -> None:
    ruta = "data/events/alfa-tratado-1931.yaml"
    with pytest.raises(VersionNoFijada, match="bytes"):
        ca.capturar(None, _tar(tmp_path / "c.tar", cambia={ruta: b"x"}))


def test_un_fichero_que_falta_no_se_ingiere(catalogo: Path, tmp_path: Path) -> None:
    with pytest.raises(VersionNoFijada, match="faltan"):
        ca.capturar(None, _tar(tmp_path / "c.tar", sin=(ca.RUTA_LICENCIA,)))


@pytest.mark.parametrize("con_tamano_fijado", [False, True])
def test_un_enlace_simbolico_del_tar_no_se_sigue(catalogo: Path, tmp_path: Path,
                                                 con_tamano_fijado: bool) -> None:
    ruta = tmp_path / "c.tar"
    with tarfile.open(ruta, "w") as t:
        info = tarfile.TarInfo(ca.RUTA_LICENCIA)
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        # La cabecera puede decir el tamaño que haga falta: no basta con comprobar eso.
        info.size = (FIX / ca.RUTA_LICENCIA).stat().st_size if con_tamano_fijado else 0
        t.addfile(info)
    with pytest.raises(VersionNoFijada, match="no es un fichero"):
        ca.capturar(None, ruta)


@pytest.mark.parametrize("nuevo", ["data/events/nuevo-1934.yaml", "data/sources/otra-ficha.yaml",
                                   "data/polities/otra-polity.yaml"])
@pytest.mark.parametrize("prefijo", ["", "chronoatlas-4df9d52/"])
def test_un_fichero_que_el_catalogo_no_conoce_no_se_ignora(catalogo: Path, tmp_path: Path,
                                                           nuevo: str, prefijo: str) -> None:
    """Un evento nuevo que nadie ha catalogado no puede perderse sin que nadie se entere."""
    with pytest.raises(VersionNoFijada, match="regenera"):
        ca.capturar(None, _tar(tmp_path / "c.tar", prefijo=prefijo, nuevos=(nuevo,)))


def test_lo_demas_del_tar_no_hace_falta_catalogarlo(catalogo: Path, tmp_path: Path) -> None:
    ca.capturar(None, _tar(tmp_path / "c.tar", nuevos=(
        "data/imports/cshapes-2-0/manifest.json", "data/imports/cliopatria/shapes/x.geojson",
        "web/app.ts", "web/data/events/no-es-un-evento.yaml",
        "data/events/subcarpeta/no-es-un-evento.yaml")))


def test_el_catalogo_sale_del_tar(catalogo: Path, tmp_path: Path) -> None:
    """Es lo que hace `scripts/chronoatlas_catalogo.py`: deja fuera el ruido, y da lo fijado."""
    generado = ca.catalogo_de_tar(_tar(tmp_path / "c.tar", prefijo="chronoatlas-4df9d52/"))
    assert [(f.ruta, f.sha256, f.bytes, f.licencia) for f in generado] == [
        (f.ruta, f.sha256, f.bytes, f.licencia) for f in ca.ficheros_fijados()]


def test_el_catalogo_escrito_se_vuelve_a_leer(catalogo: Path, tmp_path: Path) -> None:
    generado = ca.catalogo_de_tar(_tar(tmp_path / "c.tar"))
    ruta = tmp_path / "escrito.csv"
    ruta.write_text(ca.catalogo_csv(generado), encoding="utf-8", newline="")
    assert ca.ficheros_fijados(ruta) == generado


def test_el_generador_escribe_el_catalogo(catalogo: Path, tmp_path: Path) -> None:
    script = Path(__file__).parents[1] / "scripts" / "chronoatlas_catalogo.py"
    tar = _tar(tmp_path / "c.tar")
    salida = tmp_path / "generado.csv"
    sumas = tmp_path / "sumas.txt"
    entorno = {**os.environ, "PYTHONPATH": str(script.parents[1])}
    sumas.write_text("".join(f"{f.sha256}  {f.ruta}\n" for f in ca.ficheros_fijados()),
                     encoding="utf-8")
    r = subprocess.run([sys.executable, str(script), str(tar), "--sumas", str(sumas),
                        "--salida", str(salida)], capture_output=True, text=True, env=entorno,
                       check=False)
    assert r.returncode == 0, r.stderr
    assert [f.ruta for f in ca.ficheros_fijados(salida)] == [f.ruta for f in ca.ficheros_fijados()]
    # Lo que no cuadra con las sumas no se escribe.
    sumas.write_text("", encoding="utf-8")
    salida.unlink()
    r = subprocess.run([sys.executable, str(script), str(tar), "--sumas", str(sumas),
                        "--salida", str(salida)], capture_output=True, text=True, env=entorno,
                       check=False)
    assert r.returncode == 1 and not salida.exists()


def test_clasifica_da_lo_que_dice_el_catalogo_de_verdad() -> None:
    for f in ca.ficheros_fijados():
        assert ca.clasifica_ruta(f.ruta) == (f.licencia, f.uso), f.ruta


@pytest.mark.parametrize("ruta", [
    "data/imports/cshapes-2-0/shapes/1.geojson", "data/imports/cliopatria/manifest.json",
    "data/imports/natural-earth/LICENSE.md", "web/data/events/x.yaml", "data/events/x.json",
    "data/imports/cshapes-2-0/shapes/LICENSE.md",
    "data/events/a/b.yaml", "LICENSE",
])
def test_clasifica_deja_fuera_lo_que_no_se_lee(ruta: str) -> None:
    assert ca.clasifica_ruta(ruta) is None


def test_lo_que_deja_guardar_no_sirve_de_archivo(catalogo: Path, captura: Captura,
                                                 tmp_path: Path) -> None:
    ruta = tmp_path / "extracto.json"
    ruta.write_bytes(captura.contenido)
    with pytest.raises(ValueError, match="no es un tar"):
        ca.capturar(None, ruta)


def test_archivo_extra_no_se_usa(catalogo: Path, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="archivo-extra"):
        ca.capturar(None, _tar(tmp_path / "c.tar"), [tmp_path / "x"])


# ── Fechas ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("valor, se, sl, ee, el, precision", [
    # Un día: el final exclusivo es el día siguiente.
    ("1931-09-18", "1931-09-18", "1931-09-18", "1931-09-19", "1931-09-19", "day"),
    # Fin de mes y de año bisiesto.
    ("1940-02-29", "1940-02-29", "1940-02-29", "1940-03-01", "1940-03-01", "day"),
    ("1933-12-31", "1933-12-31", "1933-12-31", "1934-01-01", "1934-01-01", "day"),
    # Antes de Cristo, con año astronómico: -0043 es el 44 a. C.
    ("-0043-03-15", "0044-03-15 BC", "0044-03-15 BC", "0044-03-16 BC", "0044-03-16 BC", "day"),
    # El año 0 es el 1 a. C.: `date` no tiene año 0000.
    ("0000", "0001-01-01 BC", "0001-12-31 BC", "0001-01-02 BC", "0001-01-01", "year"),
    # El último día del 1 a. C. acaba el 1 de enero del año 1.
    ("0000-12-31", "0001-12-31 BC", "0001-12-31 BC", "0001-01-01", "0001-01-01", "day"),
    ("-0001-12-31", "0002-12-31 BC", "0002-12-31 BC", "0001-01-01 BC", "0001-01-01 BC", "day"),
    # Un año entero: lo posible es todo el año y el final es el 1 de enero siguiente.
    ("1931", "1931-01-01", "1931-12-31", "1931-01-02", "1932-01-01", "year"),
    # Un intervalo.
    ("1936/1939-02", "1936-01-01", "1936-12-31", "1939-02-02", "1939-03-01", "year"),
    # La aproximación de EDTF no ensancha nada.
    ("1931-09-18~", "1931-09-18", "1931-09-18", "1931-09-19", "1931-09-19", "day"),
])
def test_vigencia_de_evento(valor: str, se: str, sl: str, ee: str, el: str, precision: str) -> None:
    v, motivo = ca.vigencia_de_evento(valor)
    assert motivo == ""
    assert v == hf.Vigencia(se, sl, ee, el, precision)
    # Lo que aceptaría la tubería: ni rango vacío, ni año 0000, ni día imposible.
    hf._valida_vigencia(v)


@pytest.mark.parametrize("valor, motivo", [
    ("around 1900", ca.MOTIVO_FECHA),
    ("", ca.MOTIVO_FECHA),
    (None, ca.MOTIVO_FECHA),
    (["1900"], ca.MOTIVO_FECHA),
    ("1933-02-31", ca.MOTIVO_FECHA),
    ("/1510", ca.MOTIVO_FECHA),
    ("1939/1936", ca.MOTIVO_FECHA),
    # `fecha_pg` lo acotaría en silencio al 4700 a. C.: no se guarda una fecha falsa.
    ("-5000-01-01", ca.MOTIVO_FECHA_RANGO),
    ("-4700", ca.MOTIVO_FECHA_RANGO),
])
def test_una_fecha_que_no_se_puede_guardar_va_al_informe(valor: Any, motivo: str) -> None:
    assert ca.vigencia_de_evento(valor) == (None, motivo)


def test_vigencia_de_polity_abierta_y_con_final_exclusivo() -> None:
    v, _ = ca.vigencia_de_polity([{"start": "1920", "end": "ongoing"},
                                  {"start": "1900-01-01", "end": "1920-05-01"}])
    assert v == hf.Vigencia("1900-01-01", "1900-01-01", None, None, "year")
    v, _ = ca.vigencia_de_polity([{"start": "1900-01-01", "end": "1941"}])
    assert (v.end_earliest, v.end_latest) == ("1941-01-01", "1942-01-01")
    v, motivo = ca.vigencia_de_polity([{"start": "nunca", "end": "1941"}])
    assert v is None and motivo == ca.MOTIVO_FECHA
    v, motivo = ca.vigencia_de_polity([{"start": "-5000", "end": "1941"}])
    assert v is None and motivo == ca.MOTIVO_FECHA_RANGO
    assert ca.vigencia_de_polity([])[0] == hf.Vigencia(None, None, None, None, "unknown")


# ── El lote ───────────────────────────────────────────────────────────────────


def test_el_lote_pasa_la_validacion_comun(lote: hf.Lote) -> None:
    hf._valida_lote(ca.FUENTE, lote)
    assert lote.version == "4df9d52"
    assert lote.version_ref["commit"] == COMMIT


def test_no_hay_lindes_ni_relaciones(lote: hf.Lote) -> None:
    """Geometrías: ninguna. La `location` rota de un evento ni se valida: consta en el informe."""
    assert lote.lindes == [] and lote.relaciones == []
    assert _fila(lote, "data/events/kappa-intervalo.yaml").detalle["location"]["coordinates"] == [
        "999", "999"]


def test_los_eventos_cargados_con_sus_fechas(lote: hf.Lote) -> None:
    assert {e.id for e in lote.extra["eventos"]} == {
        "alfa-tratado-1931", "beta-idus-44ac", "gamma-anio-cero", "kappa-intervalo",
        "iota-participante-raro"}
    assert _evento(lote, "beta-idus-44ac").vigencia.start_earliest == "0044-03-15 BC"
    assert _evento(lote, "gamma-anio-cero").vigencia.end_latest == "0001-01-01"
    fila = _fila(lote, "data/events/alfa-tratado-1931.yaml")
    assert (fila.estado, fila.start_earliest, fila.end_latest) == (
        "cargada", "1931-09-18", "1931-09-19")


def test_lo_omitido_y_lo_rechazado_con_su_motivo(lote: hf.Lote) -> None:
    esperado = {
        "data/events/delta-sin-fuentes.yaml": ("rechazada", ca.MOTIVO_SIN_FUENTES),
        "data/events/epsilon-fecha-rota.yaml": ("omitida", ca.MOTIVO_FECHA),
        "data/events/zeta-remoto.yaml": ("omitida", ca.MOTIVO_FECHA_RANGO),
        "data/events/eta-sin-tipo.yaml": ("omitida", ca.MOTIVO_SIN_TIPO),
        "data/sources/ds-uno.yaml": ("omitida", ca.MOTIVO_FICHA_DATASET),
        "data/polities/solo-ohm.yaml": ("omitida", ca.MOTIVO_POLITY_SIN_EVENTO),
        "data/polities/gamma.yaml": ("omitida", ca.MOTIVO_POLITY_SIN_EVENTO),
        "data/imports/cshapes-2-0": ("omitida", ca.MOTIVO_COPIA),
        "data/imports/openhistoricalmap": ("omitida", ca.MOTIVO_COPIA),
    }
    for loc, (estado, motivo) in esperado.items():
        fila = _fila(lote, loc)
        assert (fila.estado, fila.motivo) == (estado, motivo), loc
    raro = _fila(lote, "data/events/theta-yaml-raro.yaml")
    assert raro.estado == "rechazada" and raro.motivo.startswith(ca.MOTIVO_ILEGIBLE)
    assert _fila(lote, "data/events/epsilon-fecha-rota.yaml").detalle == {"date": "around 1900"}
    # Sin estos dos, un cruce de una carpeta no se contaría como cargado.
    assert _fila(lote, "data/imports/cshapes-2-0/polity-crosswalk.yaml").detalle["filas"] == 4


def test_citas_y_participantes_raros_no_paran_el_evento(lote: hf.Lote) -> None:
    ev = _evento(lote, "iota-participante-raro")
    assert ev.participantes == ("beta",)
    assert [x.ficha for x in ev.citas] == ["doc-dos"]
    fila = _fila(lote, "data/events/iota-participante-raro.yaml")
    assert fila.detalle == {"citas_a_fichas_que_no_estan": ["ds-uno"],
                            "participantes_desconocidos": ["no-existe"]}
    assert lote.contadores["eventos_citas_ignoradas"] == 1
    assert lote.contadores["eventos_participantes_desconocidos"] == 1


def test_el_evento_guarda_todas_sus_citas_y_lo_que_no_tiene_columna(lote: hf.Lote) -> None:
    ev = _evento(lote, "alfa-tratado-1931")
    assert ev.citas == (ca.Cita("libro-uno", "document 1, p. 1", "The consul's report."),
                        ca.Cita("doc-dos", "pp. 70–71", "The commission's view."))
    assert ev.qid == "Q900900101"
    assert "according to the fictional consul." in ev.nota
    assert "importancia 5 de 5" in ev.nota
    assert "efectos en ohm_relation:900001" in ev.nota  # como texto: la linde es de OHM
    assert "Nota del tipo." in _evento(lote, "beta-idus-44ac").nota


def test_todos_los_eventos_dicen_que_el_tipo_es_de_datamaps(lote: hf.Lote) -> None:
    for ev in lote.extra["eventos"]:
        marca = f"[DataMaps: tipo «{ev.kind}» asignado a mano; ChronoAtlas no lo da."
        assert marca in ev.nota, ev.id
    # Y lo que añade el tipo, en el mismo corchete.
    beta = _evento(lote, "beta-idus-44ac").nota
    assert beta.endswith("[DataMaps: tipo «battle» asignado a mano; ChronoAtlas no lo da. "
                         "Nota del tipo.]")


def test_los_tipos_delicados_lo_explican() -> None:
    """Quien filtre por `recognition` o `independence` no puede leerlos al revés."""
    assert "no un juicio" in ca.TIPOS_EVENTO["manchukuo-proclaimed-1932"][1]
    assert "NO reconocimiento" in ca.TIPOS_EVENTO["us-non-recognition-note-1932"][1]
    for eid, (kind, nota) in ca.TIPOS_EVENTO.items():
        if kind == "recognition":
            assert nota, eid


def test_las_fichas(lote: hf.Lote) -> None:
    fichas = {f.id: f for f in lote.extra["fichas"]}
    assert set(fichas) == {"libro-uno", "doc-dos"}
    uno, dos = fichas["libro-uno"], fichas["doc-dos"]
    assert uno.autor == "A. Editor (editor), B. Editor (editor)"
    assert uno.anio == 1948
    assert uno.licencia == "Public domain (a work of an imaginary government)."
    # El año puede ser una fecha, y una licencia que no se declara no se inventa.
    assert dos.anio == 1932
    assert dos.licencia == ca.SIN_LICENCIA
    assert dos.titulo == "Report: of the Commission"
    for f in fichas.values():
        assert f.nota.startswith(f"chronoatlas:{f.id} ")  # lo que busca el down de la 160


def test_solo_son_unidades_las_polities_de_eventos_cargados(lote: hf.Lote) -> None:
    assert [u.clave for u in lote.unidades] == ["alfa", "beta"]
    # Gamma solo participa en eventos que no se cargan.
    assert "gamma" not in {p for e in lote.extra["eventos"] for p in e.participantes}


def test_una_unidad_lleva_el_nombre_minimo_y_lo_que_no_sale_de_ohm(lote: hf.Lote) -> None:
    alfa = next(u for u in lote.unidades if u.clave == "alfa")
    # El inglés que más dura (no el primero), más el propio; el resto de OHM no se reingiere.
    assert [(n.texto, n.lang, n.primario) for n in alfa.nombres] == [
        ("Alfa", "en", True), ("Alfa propia", "es", False)]
    assert "Nombre mínimo «Alfa»" in alfa.nota and "OHM" in alfa.nota
    assert alfa.kind == "dataset_unit"
    assert ca.TIPOS_UNIDAD["empire-of-japan"] == "empire"
    assert lote.contadores["nombres_de_ohm_no_reingeridos"] == 6
    assert lote.contadores["nombres_propios"] == 2
    assert lote.contadores["nombres_propios_sin_unidad"] == 1
    assert _fila(lote, "data/polities/alfa.yaml").detalle == {
        "nombres_de_ohm_no_reingeridos": 3, "nombres_propios": 1}
    # La vigencia, la de sus relaciones de OHM. Con `lang: no`, que no es un booleano.
    assert (alfa.vigencia.start_earliest, alfa.vigencia.end_latest) == ("1900-01-01", "1942-01-01")


def _polities_tocadas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ruta: str, antes: bytes,
                      despues: bytes) -> hf.Lote:
    original = (FIX / ruta).read_bytes()
    assert antes in original
    return ca.normaliza(_captura_tocada(tmp_path, monkeypatch, ruta,
                                        original.replace(antes, despues, 1)))


def test_un_nombre_con_otra_fuente_ademas_de_ohm_es_propio(catalogo: Path, tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """Basta una fuente que no sea OHM para que no sea una copia suya, y no se pierde."""
    lote = _polities_tocadas(
        tmp_path, monkeypatch, "data/polities/alfa.yaml",
        b"locator: name tags on relation 900002\n",
        b"locator: name tags on relation 900002\n      - source: libro-uno\n"
        b"        locator: document 2\n")
    alfa = next(u for u in lote.unidades if u.clave == "alfa")
    assert "Alfa corta" in [n.texto for n in alfa.nombres]
    assert lote.contadores["nombres_propios"] == 3
    assert lote.contadores["nombres_de_ohm_no_reingeridos"] == 5


def test_un_participante_sin_unidad_no_desaparece_en_silencio(
        catalogo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lote = _polities_tocadas(
        tmp_path, monkeypatch, "data/imports/openhistoricalmap/assertions.yaml",
        b'start: "1920"\n  end: ongoing', b"start: nonsense\n  end: ongoing")
    assert [u.clave for u in lote.unidades] == ["alfa"]
    assert _fila(lote, "data/polities/beta.yaml").motivo == ca.MOTIVO_FECHA
    fila = _fila(lote, "data/events/alfa-tratado-1931.yaml")
    assert fila.estado == "cargada" and fila.detalle["participantes_sin_unidad"] == ["beta"]
    # Dos eventos se quedan sin ningún participante: eso tiene que verse.
    gamma = _fila(lote, "data/events/gamma-anio-cero.yaml")
    assert gamma.detalle["participantes_sin_unidad"] == ["beta"]
    assert lote.contadores["eventos_participantes_sin_unidad"] == 3
    assert lote.contadores["eventos_sin_ningun_participante"] == 2
    # Lo que no era de esta clase de problema sigue contándose aparte.
    assert lote.contadores["eventos_participantes_desconocidos"] == 1
    assert "participantes_sin_unidad" not in _fila(
        lote, "data/events/beta-idus-44ac.yaml").detalle


def test_sin_participantes_perdidos_no_hay_contador(lote: hf.Lote) -> None:
    assert not lote.contadores["eventos_participantes_sin_unidad"]
    assert not lote.contadores["eventos_sin_ningun_participante"]


def test_el_qid_de_la_fuente_nunca_es_identidad(lote: hf.Lote) -> None:
    alfa, beta = lote.unidades
    assert [(c.scheme, c.code) for c in alfa.codigos] == [("wikidata_fuente", "Q900900001")]
    assert beta.codigos == []
    for u in lote.unidades:
        assert not {c.scheme for c in u.codigos} & hf.ESQUEMAS_PROHIBIDOS


# ── Identidad (lo puro: lo que se verifica contra la BD, en test_chronoatlas_db) ──


def test_sin_bd_la_evidencia_es_la_relacion(lote: hf.Lote) -> None:
    ev = {e.unidad: e for e in lote.identidad}
    assert set(ev) == {"alfa", "beta"}
    assert ev["alfa"].destino == "ohm_relation:900001"  # la menor
    assert ev["alfa"].metodo == "cruce_chronoatlas"
    assert ev["alfa"].licencia == "CC0-1.0"
    assert "900001, 900002" in ev["alfa"].texto
    assert ev["beta"].destino == "ohm_relation:900003"
    assert lote.extra["ohm"]["alfa"] == {"qid": "Q900900001", "relaciones": [900001, 900002]}


def test_evidencia_por_relacion() -> None:
    assert ca.evidencia_por_relacion("x", None, []) is None
    solo_qid = ca.evidencia_por_relacion("x", "Q5", [])
    assert (solo_qid.destino, solo_qid.confidence) == ("wikidata:Q5", "possible")
    con_ambos = ca.evidencia_por_relacion("x", "Q5", [3, 7])
    assert con_ambos.destino == "ohm_relation:3"


def test_la_evidencia_dice_que_relaciones_faltan_en_la_bd() -> None:
    ev = ca.evidencia_por_relacion("x", None, [7], ausentes=[3])
    assert ev.destino == "ohm_relation:7"
    assert "7" in ev.texto and "No están en la BD: 3." in ev.texto
    solo = ca.evidencia_por_relacion("x", "Q5", [], ausentes=[3, 7])
    assert solo.destino == "wikidata:Q5" and solo.confidence == "possible"
    assert "3, 7" in solo.texto and "no están en la BD" in solo.texto


# ── Cruces ────────────────────────────────────────────────────────────────────


def test_cada_cruce_conoce_sus_otros_destinos(lote: hf.Lote) -> None:
    por_destino = {x.ref_destino: x for x in _cruces(lote, "cshapes-1")}
    assert por_destino["wikidata:Q900900001"].candidatos == (
        "wikidata:Q900900001", "ohm_relation:900001", "ohm_relation:900002")
    assert por_destino["ohm_relation:900003"].candidatos == ("ohm_relation:900003",)
    assert por_destino["cliopatria-otra"].candidatos == ()
    assert por_destino["ya-no-existe"].candidatos == ()


def test_ref_destino_es_el_del_contrato() -> None:
    polities = {"a": {"wikidata": "Q1"}, "b": {}, "c": {"wikidata": "no es un qid"}, "d": {}}
    relaciones = {"a": [5], "b": [7, 9], "c": [11]}
    assert ca.ref_destino("a", polities, relaciones) == "wikidata:Q1"
    assert ca.ref_destino("b", polities, relaciones) == "ohm_relation:7"
    assert ca.ref_destino("c", polities, relaciones) == "ohm_relation:11"
    assert ca.ref_destino("d", polities, relaciones) == "d"
    assert ca.ref_destino("cliopatria-x", polities, relaciones) == "cliopatria-x"
    assert ca.ref_destino("no-esta", polities, relaciones) == "no-esta"


def test_los_cruces_de_cliopatria(lote: hf.Lote) -> None:
    alfa = _cruces(lote, "cliopatria-alfa-sintetica")[0]
    assert (alfa.dataset, alfa.ref_destino, alfa.tipo, alfa.licencia) == (
        "cliopatria", "wikidata:Q900900001", "same-state", "CC-BY-4.0")
    assert alfa.fichero == "data/imports/cliopatria/polity-crosswalk.yaml"
    assert alfa.por_que == "The same Wikidata ID (Q900900001)."
    # La versión del dataset importa: la ingesta es de la v0.2.1 y esto habla de la v0.2.0.
    assert alfa.version == "4df9d52/cliopatria-v0.2.0"
    assert alfa.revisado is True
    beta = _cruces(lote, "cliopatria-beta-sintetica")[0]
    assert beta.ref_destino == "ohm_relation:900003"
    assert beta.por_que == 'The same name ("Beta") in overlapping years.'


def test_los_cruces_de_cshapes_sin_perder_nada(lote: hf.Lote) -> None:
    por_destino = {x.ref_destino: x for x in _cruces(lote, "cshapes-1")}
    assert set(por_destino) == {"wikidata:Q900900001", "ohm_relation:900003", "cliopatria-otra",
                                "ya-no-existe"}
    for x in por_destino.values():
        assert x.dataset == "cshapes_2_0" and x.licencia == "CC-BY-NC-SA-4.0"
        assert x.version == "4df9d52/cshapes-2.0"
    alfa = por_destino["wikidata:Q900900001"]
    assert (alfa.desde, alfa.hasta, alfa.por_que) == ("", "1949-12-08", "Hasta aquí es Alfa.")
    beta = por_destino["ohm_relation:900003"]
    assert (beta.desde, beta.hasta, beta.por_que) == ("1949-12-08", "", "")  # sin why, como viene
    otra = por_destino["cliopatria-otra"]
    assert otra.tipo == "dependency"
    assert otra.por_que == "Held 60% of it (1 July, 1942–1949). Reviewed."
    assert lote.contadores["cruces_sin_por_que"] == 1
    assert lote.contadores["cruces_sin_resolver"] == 1
    assert lote.contadores["cruces_a_cliopatria"] == 1
    assert lote.contadores["cruces_leidos:cshapes_2_0"] == 4


def test_revisado_es_el_del_mapa_de_cada_enlace(lote: hf.Lote) -> None:
    """En este fichero de juguete solo se revisó contra Cliopatria: lo de OHM queda sin revisar."""
    por_destino = {x.ref_destino: x for x in _cruces(lote, "cshapes-1")}
    assert por_destino["cliopatria-otra"].revisado is True
    assert '"map": "cliopatria"' in por_destino["cliopatria-otra"].ambito
    assert por_destino["wikidata:Q900900001"].revisado is False
    assert por_destino["wikidata:Q900900001"].ambito == ""


def test_el_csv_no_mezcla_licencias_y_lleva_atribucion(captura: Captura, lote: hf.Lote) -> None:
    for dataset, licencia, marca, otra in (
            ("cliopatria", "CC-BY-4.0", "Seshat", "Schvitz"),
            ("cshapes_2_0", "CC-BY-NC-SA-4.0", "Schvitz", "Seshat")):
        anexo = captura.extra[f"cruces-{dataset}.csv"]
        assert (anexo.extension, anexo.content_type) == ("csv", "text/csv; charset=utf-8")
        filas = list(csv.DictReader(io.StringIO(anexo.contenido.decode("utf-8"))))
        assert tuple(filas[0]) == ca.COLUMNAS_CSV
        assert {f["dataset"] for f in filas} == {dataset}
        assert {f["licencia"] for f in filas} == {licencia}
        assert all(marca in f["atribucion"] and otra not in f["atribucion"] for f in filas)
        esperadas = [x for x in lote.extra["cruces"] if x.dataset == dataset]
        assert [(f["ref_origen"], f["ref_destino"], f["tipo"], f["por_que"], f["desde"], f["hasta"],
                 f["revisado"] == "true") for f in filas] == [
            (x.ref_origen, x.ref_destino, x.tipo, x.por_que, x.desde, x.hasta, x.revisado)
            for x in esperadas]
        assert {f["commit"] for f in filas} == {COMMIT}
        assert "#csv" in anexo.url and COMMIT in anexo.url
    # Conserva el identificador de ChronoAtlas, que la tabla no tiene.
    cshapes = captura.extra["cruces-cshapes_2_0.csv"].contenido.decode("utf-8")
    assert "alfa" in cshapes


@pytest.mark.parametrize("carpeta, literal, url", [
    (0, "licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)",
     "https://creativecommons.org/licenses/by/4.0/"),
    (1, 'Journal of Conflict Resolution 66(1): 144–61. Licensed under CC BY-NC-SA 4.0 '
        "(https://creativecommons.org/licenses/by-nc-sa/4.0/)",
     "https://creativecommons.org/licenses/by-nc-sa/4.0/"),
])
def test_la_atribucion_es_la_literal_y_enlaza_la_licencia(lote: hf.Lote, captura: Captura,
                                                          carpeta: int, literal: str,
                                                          url: str) -> None:
    c = ca.CARPETAS[carpeta]
    assert literal in c.atribucion
    # El CSV viaja suelto: cada fila tiene que llevar la licencia con su enlace.
    filas = csv.DictReader(io.StringIO(
        captura.extra[f"cruces-{c.dataset}.csv"].contenido.decode("utf-8")))
    assert all(url in f["atribucion"] for f in filas)
    por_url = {a["url"]: a for a in lote.extra["anexos"]}
    base = ca.URL_CRUDA.format(commit=COMMIT, ruta=f"{c.ruta}/polity-crosswalk.yaml")
    assert url in por_url[f"{base}#csv"]["atribucion"]
    assert url in por_url[base]["atribucion"]


def test_cada_anexo_sabe_su_licencia(lote: hf.Lote) -> None:
    por_url = {a["url"]: a for a in lote.extra["anexos"]}
    base = ca.URL_CRUDA.format(commit=COMMIT, ruta="data/")
    assert por_url[f"{base}LICENSE"]["licencia"] == "CC0-1.0"
    assert por_url[f"{base}imports/cliopatria/LICENSE.md"]["licencia"] == "CC-BY-4.0"
    nc = por_url[f"{base}imports/cshapes-2-0/polity-crosswalk.yaml#csv"]
    assert nc["licencia"] == "CC-BY-NC-SA-4.0" and "Schvitz" in nc["atribucion"]
    assert "version 0.2.0" in por_url[f"{base}imports/cliopatria/LICENSE.md"]["atribucion"]


def _captura_tocada(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ruta: str,
                    contenido: bytes) -> Captura:
    tocar = {ruta: contenido}
    monkeypatch.setattr(ca, "CSV_FICHEROS", _catalogo(tmp_path / "otro.csv", tocar))
    return ca.capturar(None, _tar(tmp_path / "t.tar", cambia=tocar))


def test_un_cruce_sin_su_licencia_no_se_publica(catalogo: Path, tmp_path: Path,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="CC BY-NC-SA 4.0"):
        _captura_tocada(tmp_path, monkeypatch, "data/imports/cshapes-2-0/LICENSE.md",
                        b"# CShapes 2.0, otra cosa\n")


def test_un_crosswalk_vacio_no_pasa_por_sin_cruces(catalogo: Path, tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """Un cambio de formato no se lleva los cruces: los otros adaptadores viven de ellos."""
    with pytest.raises(ValueError, match="sin enlaces"):
        _captura_tocada(tmp_path, monkeypatch, "data/imports/cliopatria/polity-crosswalk.yaml",
                        b"# nada\n")


def test_dos_polities_con_la_misma_referencia_son_una_fila(catalogo: Path, tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    ruta = "data/imports/cliopatria/polity-crosswalk.yaml"
    captura = _captura_tocada(tmp_path, monkeypatch, ruta, b"""
- unit: cliopatria-x
  matches:
    - polity: alfa
      kind: same-state
      why: uno
    - polity: alfa
      kind: same-state
      why: dos
""")
    lote = ca.normaliza(captura)
    filas = _cruces(lote, "cliopatria-x")
    assert len(filas) == 1 and filas[0].por_que == "uno · dos"
    assert lote.contadores["cruces_fundidos"] == 1


def test_un_extracto_de_otro_formato_no_se_lee(captura: Captura) -> None:
    captura.contenido = json.dumps({"formato": "otro"}).encode()
    with pytest.raises(ValueError, match="formato"):
        ca.normaliza(captura)


# ── Lo que no sabe `hist_fuentes.cambios` ─────────────────────────────────────


def test_cambios_extra_solo_dice_lo_que_cambia() -> None:
    assert ca.cambios_extra(Counter(eventos_leidos=7, cruces_leidos=3)) == {}
    assert ca.cambios_extra(Counter(eventos_nuevos=1, cruces_borrados=2, fichas_cambiadas=0)) == {
        "eventos_nuevos": 1, "cruces_borrados": 2}
    # Ninguno de estos lo ve `hist_fuentes.cambios`: por eso existe `cambios_extra`.
    assert not set(ca.CONTADORES_DE_CAMBIO_EXTRA) & set(hf.CONTADORES_DE_CAMBIO)


def test_el_adaptador_esta_declarado() -> None:
    assert hf.adaptador("chronoatlas") is ca
    assert ca.FUENTE.casa_por_nombre is False
    assert ca.FUENTE.esquema == "chronoatlas"
    assert ca.FUENTE.licencia_spdx == "CC0-1.0"


def _ficha(fid: str) -> ca.Ficha:
    return ca.Ficha(fid, "t", None, None, None, ca.SIN_LICENCIA, "", f"chronoatlas:{fid}")


def test_cada_ficha_cuelga_de_una_fuente_del_registro() -> None:
    """186: las fichas de verdad (FRUS e informe Lytton) casan con el catálogo del repo."""
    fichas = [_ficha(f) for f in ("frus-1932-v03", "frus-japan-1931-1941-v1",
                                  "lytton-report-1932")]
    assert ca.fuentes_de_fichas(fichas) == {
        "frus-1932-v03": "frus_office_historian",
        "frus-japan-1931-1941-v1": "frus_office_historian",
        "lytton-report-1932": "appeal_lytton",
    }


def test_una_ficha_sin_fuente_del_registro_para_la_carga() -> None:
    with pytest.raises(ValueError, match="sin fuente del registro.*nueva-1950"):
        ca.fuentes_de_fichas([_ficha("frus-1950-v01"), _ficha("nueva-1950")])
