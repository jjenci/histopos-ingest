"""Tests del adaptador de Portugal (Assembleia da República, `PT-AR`).

Solo lógica pura, sin red ni BD. Los fixtures son recortes de ficheros REALES
bajados el 2026-10-07:

- `pt_resultados_legislativas_recorte.csv`: el CSV de centraldedados cortado a
  tres círculos de 1975 (Aveiro, el azoriano `210000`, Emigração `750030`: la
  Constituyente no tiene `210001` ni `750040`) y tres de 2011 (Aveiro, Açores,
  Europa), con todos sus partidos, incluidas las filas con 0 votos.
- `pt_mai_2024_recorte/`: los dos ficheros de hijos del sitio MAI recortados a
  Aveiro, Açores y Europa, sus tres `territory-results` (sin `previousResults`)
  y el catálogo de partidos recortado a las siglas que aparecen.

Lo que se fija: el 1979 que va como `ARI`, el anclaje por nombre a `iso_3166_2`
(las islas no siguen la numeración ni en la DGAI ni en el MAI), la unión de las
dos épocas en un mismo código de círculo, los dos layouts del sitio MAI (2015/2019
frente a 2022+) y la respuesta «Not found» con 200 del sitio antiguo.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.sources import pt_elecciones as pt
from datamaps_ingest.sources.elecciones_base import Descarga, validar

FIXTURES = Path(__file__).parent / "fixtures"
MAI_2024 = FIXTURES / "pt_mai_2024_recorte"


def _descarga_csv() -> Descarga:
    return Descarga(
        url=pt.URL_CSV_HISTORICO,
        content=(FIXTURES / "pt_resultados_legislativas_recorte.csv").read_bytes(),
        content_type="text/csv", extension="csv",
    )


def _descargas_mai_2024() -> list[Descarga]:
    base = pt.URL_MAI.format(anio=2024) + "assets/static/"
    rutas = {
        "territory-children-LOCAL-500000.json": "territory-children/",
        "territory-children-FOREIGN-600000.json": "territory-children/",
        "territory-results-LOCAL-010000-AR.json": "territory-results/",
        "territory-results-LOCAL-400000-AR.json": "territory-results/",
        "territory-results-FOREIGN-800000-AR.json": "territory-results/",
        "parties-AR.json": "parties/",
    }
    return [
        Descarga(url=base + carpeta + nombre, content=(MAI_2024 / nombre).read_bytes(),
                 content_type="application/json", extension="json")
        for nombre, carpeta in rutas.items()
    ]


# ── Catálogo ─────────────────────────────────────────────────────────────────

def test_elecciones_19_fechas_crecientes():
    metas = pt.elecciones()
    assert len(metas) == 19
    fechas = [m.fecha for m in metas.values()]
    assert fechas == sorted(fechas)
    assert all(anio == m.fecha.year for anio, m in metas.items())
    assert metas[1979].source_id == pt.SOURCE_ID_HISTORICO
    assert metas[2015].source_id == pt.SOURCE_ID == "sgmai_eleicoes_legislativas"
    assert [metas[a].escanos_totales for a in (1975, 1976, 1987, 1991, 2025)] == [
        250, 263, 250, 230, 230]
    assert metas[1975].n_circunscripciones == 25
    assert metas[2011].n_circunscripciones == 22
    assert metas[2024].slug == "pt-ar-2024-03-10"
    assert all(m.esquema_circ == "pt_circulo" and m.jurisdiccion_id == "PT-AR"
               for m in metas.values())


def test_constantes_del_contrato():
    assert pt.AGENT_NAME == "pt_elecciones"
    assert pt.PARSER_VERSION == "1.0"
    assert pt.JURISDICCION == "PT-AR"
    assert pt.SOURCE_ID_GEOMETRIA is None
    assert pt.descargar_geometria(object(), 2024, Path("/nonexistent")) == []
    assert pt.parse_geometria([], 2024) == []


def test_anio_sin_eleccion():
    with pytest.raises(ValueError, match="2020"):
        pt.parse([_descarga_csv()], 2020)


# ── Época A: CSV histórico ───────────────────────────────────────────────────

def test_parse_historico_1975_constituyente():
    p = pt.parse([_descarga_csv()], 1975)
    por_codigo = {c.codigo: c for c in p.circunscripciones}
    assert sorted(por_codigo) == ["10000", "210000", "750030"]
    assert por_codigo["10000"].esquema_existente == ("iso_3166_2", "PT-01")
    assert por_codigo["10000"].escanos == 14
    # Los círculos efímeros de 1975 no tienen ISO: entidades nuevas.
    assert por_codigo["210000"].esquema_existente is None
    assert por_codigo["750030"].nombre == "Emigração"
    assert por_codigo["750030"].esquema_existente is None
    assert sum(f.escanos for f in p.filas) == 14 + 3 + 1
    assert all(f.tier == 1 and f.vuelta == 1 for f in p.filas)
    ppd = next(f for f in p.filas if f.circ_codigo == "10000" and f.sigla == "PPD")
    assert (ppd.votos, ppd.escanos) == (141872, 7)
    assert {pp.sigla for pp in p.partidos} == {f.sigla for f in p.filas}
    meta = replace(pt.elecciones()[1975], n_circunscripciones=3, escanos_tier1=18)
    conteos = validar(meta, p)
    assert conteos["escanos_tier1"] == 18


def test_parse_historico_2011_anclajes_y_ceros():
    p = pt.parse([_descarga_csv()], 2011)
    por_codigo = {c.codigo: c for c in p.circunscripciones}
    assert sorted(por_codigo, key=int) == ["10000", "210001", "750040"]
    assert por_codigo["210001"].esquema_existente == ("iso_3166_2", "PT-20")
    assert por_codigo["750040"].esquema_existente is None
    assert [por_codigo[c].escanos for c in ("10000", "210001", "750040")] == [16, 5, 2]
    # Trampa 4: las filas con 0 votos se conservan.
    ceros = [f for f in p.filas if f.votos == 0]
    assert ceros and all(f.escanos == 0 for f in ceros)
    meta = replace(pt.elecciones()[2011], n_circunscripciones=3, escanos_tier1=23)
    assert validar(meta, p)["filas"] == len(p.filas)


def test_parse_historico_1979_acepta_ari():
    """Trampa 1: 1979 va con tipo 'ARI'. Con una fila sintética basta."""
    csv = (b"codigo,nome,tipo,data,partido,num_votos,perc_votos,mandatos\n"
           b"10000,Aveiro,ARI,1979-12-02,PSD,1,50.0,1\n"
           b"10000,Aveiro,AR,1980-10-05,PSD,2,50.0,1\n")
    d = Descarga(url=pt.URL_CSV_HISTORICO, content=csv, content_type="text/csv",
                 extension="csv")
    p = pt.parse([d], 1979)
    assert [(f.sigla, f.votos) for f in p.filas] == [("PSD", 1)]


def test_parse_historico_nombre_que_no_cuadra_con_el_codigo():
    """Trampa 5: la convención código → ISO solo vale si el nombre la respalda."""
    csv = (b"codigo,nome,tipo,data,partido,num_votos,perc_votos,mandatos\n"
           b"10000,Beja,AR,2011-06-05,PS,1,50.0,1\n")
    d = Descarga(url=pt.URL_CSV_HISTORICO, content=csv, content_type="text/csv",
                 extension="csv")
    with pytest.raises(ValueError, match="Beja"):
        pt.parse([d], 2011)


# ── Época B: sitio MAI ───────────────────────────────────────────────────────

def test_parse_mai_2024():
    p = pt.parse(_descargas_mai_2024(), 2024)
    por_codigo = {c.codigo: c for c in p.circunscripciones}
    # Mismos códigos que la época A, anclados por nombre (trampa 7).
    assert sorted(por_codigo, key=int) == ["10000", "210001", "750040"]
    assert por_codigo["10000"].esquema_existente == ("iso_3166_2", "PT-01")
    assert por_codigo["210001"].esquema_existente == ("iso_3166_2", "PT-20")
    assert por_codigo["750040"].esquema_existente is None
    assert [por_codigo[c].escanos for c in ("10000", "210001", "750040")] == [16, 5, 2]

    aveiro = {f.sigla: (f.votos, f.escanos) for f in p.filas if f.circ_codigo == "10000"}
    assert aveiro["PPD/PSD.CDS-PP.PPM"] == (148861, 7)
    assert aveiro["PS"] == (117348, 5)
    assert aveiro["CH"] == (73110, 3)
    assert aveiro["B.E."] == (17358, 0)
    europa = {f.sigla: f.escanos for f in p.filas if f.circ_codigo == "750040"}
    assert europa["CH"] == 1 and europa["PS"] == 1
    assert sum(f.escanos for f in p.filas) == 23

    # La coalición es un partido propio, con el nombre del catálogo.
    nombres = {pp.sigla: pp.nombre for pp in p.partidos}
    assert nombres["PPD/PSD.CDS-PP.PPM"] == "ALIANÇA DEMOCRÁTICA"  # tal cual lo publica el MAI
    assert nombres["B.E."] == "Bloco de Esquerda"
    assert set(nombres) == {f.sigla for f in p.filas}

    meta = replace(pt.elecciones()[2024], n_circunscripciones=3, escanos_tier1=23)
    assert validar(meta, p)["circunscripciones_tier1"] == 3


def test_parse_mai_sigla_sin_catalogo_usa_el_acronimo():
    descargas = [d for d in _descargas_mai_2024() if "parties" not in d.url]
    p = pt.parse(descargas, 2024)
    assert all(pp.nombre == pp.sigla for pp in p.partidos)


def test_parse_mai_circulo_sin_resultados():
    descargas = [d for d in _descargas_mai_2024() if "FOREIGN-800000" not in d.url]
    with pytest.raises(ValueError, match="Europa"):
        pt.parse(descargas, 2024)


# ── Descarga: layouts, caché y el «Not found» con 200 ────────────────────────

class _SesionFalsa:
    """Sirve los 22 círculos sintéticos en cualquiera de los dos layouts."""

    def __init__(self, hijos_local: bytes | None = None) -> None:
        self.urls: list[str] = []
        self._hijos_local = hijos_local

    def get(self, url: str, *, params=None) -> PoliteResponse:
        self.urls.append(url)
        ruta = url.lower()
        if "territory-children" in ruta:
            if "foreign-600000" in ruta:
                nombres = ["Europa", "Fora da Europa"]
                claves = ["FOREIGN-800000", "FOREIGN-900000"]
            else:
                if self._hijos_local is not None:
                    return PoliteResponse(url, 200, self._hijos_local, {})
                nombres = [n for n in pt.CODIGO_POR_NOMBRE if not n.endswith("Europa")]
                claves = [f"LOCAL-{i:02d}0000" for i in range(1, 21)]
            cuerpo = [{"name": n, "territoryKey": k}
                      for n, k in zip(nombres, claves, strict=True)]
        elif "territory-results" in ruta:
            cuerpo = {"currentResults": {"totalMandates": 1,
                                         "resultsParty": [{"acronym": "PS", "votes": 10,
                                                           "mandates": 1}]}}
        else:
            cuerpo = [{"acronym": "PS", "name": "Partido Socialista"}]
        return PoliteResponse(url, 200, json.dumps(cuerpo).encode(), {
            "Content-Type": "application/json"})


def test_descargar_mai_layout_nuevo_y_cache(tmp_path):
    s = _SesionFalsa()
    descargas = pt.descargar(s, 2024, tmp_path)
    assert len(descargas) == len(s.urls) == 25
    base = "https://www.eleicoes.mai.gov.pt/legislativas2024/assets/static/"
    assert s.urls[0] == base + "territory-children/territory-children-LOCAL-500000.json"
    assert s.urls[1] == base + "territory-children/territory-children-FOREIGN-600000.json"
    assert base + "territory-results/territory-results-FOREIGN-900000-AR.json" in s.urls
    assert s.urls[-1] == base + "parties/parties-AR.json"
    assert (tmp_path / "elecciones_pt" / "mai_2024" / "parties.json").exists()
    # Segunda pasada: todo sale de la caché.
    s2 = _SesionFalsa()
    otra = pt.descargar(s2, 2024, tmp_path)
    assert s2.urls == [] and len(otra) == 25
    assert all(d.http_status is None for d in otra)
    # Lo bajado se parsea y suma 22 círculos.
    p = pt.parse(descargas, 2024)
    assert len(p.circunscripciones) == 22
    assert {c.codigo for c in p.circunscripciones} == set(pt.CODIGO_POR_NOMBRE.values())
    assert sum(1 for c in p.circunscripciones if c.esquema_existente) == 20


def test_descargar_mai_layout_antiguo(tmp_path):
    s = _SesionFalsa()
    pt.descargar(s, 2015, tmp_path)
    base = "https://www.eleicoes.mai.gov.pt/legislativas2015/static-data/"
    assert s.urls[0] == base + "territory-children/TERRITORY-CHILDREN-LOCAL-500000.json"
    assert base + "territory-results/TERRITORY-RESULTS-LOCAL-010000-AR.json" in s.urls
    assert s.urls[-1] == base + "PARTIES.json"


def test_descargar_mai_not_found_con_200(tmp_path):
    with pytest.raises(RuntimeError, match="LOCAL-500000"):
        pt.descargar(_SesionFalsa(hijos_local=b"Not found"), 2019, tmp_path)
    assert not (tmp_path / "elecciones_pt" / "mai_2019" / "parties.json").exists()


def test_descargar_historico_una_peticion_y_cache(tmp_path):
    class Sesion:
        n = 0

        def get(self, url, *, params=None):
            self.n += 1
            assert url == pt.URL_CSV_HISTORICO
            return PoliteResponse(url, 200, b"codigo,nome\n", {"Content-Type": "text/plain"})

    s = Sesion()
    d1 = pt.descargar(s, 1987, tmp_path)
    d2 = pt.descargar(s, 2005, tmp_path)
    assert s.n == 1 and len(d1) == len(d2) == 1
    assert d1[0].extension == "csv" and d2[0].content == b"codigo,nome\n"
    assert pt.elecciones()[1987].fecha == date(1987, 7, 19)
