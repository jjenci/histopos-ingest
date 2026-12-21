"""Tests del adaptador ČSÚ — Poslanecká sněmovna (`sources/cz_elecciones.py`).

Solo lógica pura: descubrimiento de los zips en la página de open data,
lectura de los CSV en sus tres layouts, el join okrsek → kraj, las sumas de
votos, los escaños por MANDAT, el ISO 3166-2 de cada kraj y `validar`. Nada
toca la red ni la BD.

**El recorte** (`fixtures/cz_ps2025_recorte/`) son filas REALES de PS2025 en el
layout `csv_od/` (UTF-8, coma): tres okrsky de Praha 1 (OBEC 500054), los tres
de Velká Hleďsebe (539279, Karlovarský) y UN okrsek del extranjero (999997/45,
Hongkong), que en 2025 solo tiene kraj en `psrzvo.csv` porque `pscoco` lo trae
vacío. `psrk` lleva los 27 electos de los dos kraje (23 + 4) y dos no electos
por kraj; `psrkl` lleva las 26 candidaturas con `POCMANDCR` REESCRITO a los
escaños de esos dos kraje (el parser cuadra contado contra declarado y el
recorte no tiene los otros 173). `psvolkr` y `cnumnuts` están recortados a los
dos kraje para que `validar` pueda exigir 2 circunscripciones y 27 escaños.
"""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pytest

from datamaps_ingest.net import PoliteResponse
from datamaps_ingest.sources import cz_elecciones as cz
from datamaps_ingest.sources.elecciones_base import (
    Descarga,
    EleccionMeta,
    ValidacionError,
    validar,
)

FIXTURE = Path(__file__).parent / "fixtures" / "cz_ps2025_recorte"

#: Votos válidos (PL_HL_CELK) de las mesas del recorte.
VOTOS_PRAHA = 601 + 677 + 536 + 45   # los 45 son el okrsek de Hongkong
VOTOS_KV = 486 + 374 + 320


def zip_de(carpeta: Path) -> bytes:
    """Empaqueta `<carpeta>/csv_od/*` como lo publica el ČSÚ desde 2021."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for ruta in sorted((carpeta / "csv_od").iterdir()):
            z.write(ruta, f"csv_od/{ruta.name}")
    return buf.getvalue()


def descarga_zip(clase: str, content: bytes | None = None) -> Descarga:
    return Descarga(
        url=f"https://volby.gov.cz/opendata/ps2025/PS2025{clase}20251005_csv.zip",
        content=content if content is not None else zip_de(FIXTURE / clase),
        content_type="application/zip",
        extension="zip",
    )


@pytest.fixture(scope="module")
def descargas() -> list[Descarga]:
    pagina = (
        "<html><body><p>Český statistický úřad na základě usnesení vlády ze dne "
        "4. dubna 2012 č. 243, kterým vláda schválila Akční plán České republiky "
        "&quot;Partnerství pro otevřené vládnutí&quot;, zveřejňuje dostupná data z výsledků "
        "hlasování do Poslanecké sněmovny Parlamentu ČR v otevřených formátech zároveň "
        "s textovým popisem obsahu zveřejněných dat.</p></body></html>"
    )
    return [
        Descarga(url=cz.URL_OPENDATA.format(anio=2025), content=pagina.encode("utf-8"),
                 content_type="text/html", extension="html"),
        descarga_zip("data"), descarga_zip("reg"), descarga_zip("ciselniky"),
    ]


@pytest.fixture(scope="module")
def parseado(descargas):
    return cz.parse(descargas, 2025)


# ── Catálogo ─────────────────────────────────────────────────────────────────

def test_elecciones_tres_convocatorias():
    metas = cz.elecciones()
    assert sorted(metas) == [2017, 2021, 2025]
    m = metas[2025]
    assert m.slug == "cz-ps-2025-10-03"
    assert m.fecha == date(2025, 10, 3)
    assert m.jurisdiccion_id == "CZ-PS"
    assert m.escanos_totales == m.escanos_tier1 == 200
    assert m.n_circunscripciones == 14
    assert m.esquema_circ == "cz_volkraj"
    assert m.source_id == cz.SOURCE_ID == "csu_volby_ps"


def test_constantes_del_protocolo():
    assert cz.AGENT_NAME == "cz_elecciones"
    assert cz.PARSER_VERSION == "1.0"
    assert cz.SOURCE_ID_GEOMETRIA is None
    assert cz.descargar_geometria(None, 2025, Path("/nonexistent")) == []
    assert cz.parse_geometria([], 2025) == []


# ── Descubrimiento de los zips ───────────────────────────────────────────────

@pytest.mark.parametrize(
    ("nombre", "anio", "esperado"),
    [
        ("PS2017data20171021_csv.zip", 2017, ("data", "20171021")),
        ("PS2017reg20171021_csv.zip", 2017, ("reg", "20171021")),
        ("PS2017ciselniky20170905_csv.zip", 2017, ("ciselniky", "20170905")),
        ("PS2021_data_20211010_csv.zip", 2021, ("data", "20211010")),
        ("PS2021reg20211111_csv.zip", 2021, ("reg", "20211111")),
        ("PS2021ciselniky20211006_csv.zip", 2021, ("ciselniky", "20211006")),
        ("PS2025data20251005_csv.zip", 2025, ("data", "20251005")),
        ("ps2025/PS2025reg20251005_csv.zip", 2025, ("reg", "20251005")),
        ("PS2025ciselniky20251005_csv.zip", 2025, ("ciselniky", "20251005")),
        # Lo que la página también enlaza y NO es uno de los tres:
        ("PS2025dataPopis_xsd.zip", 2025, None),
        ("PS2025data20251005_xlsx.zip", 2025, None),
        ("PS2025data20251005_json.zip", 2025, None),
        ("PS2021_datovavetaXSD.zip", 2021, None),
        ("PS2017data20171021.zip", 2017, None),
        # Otro año en la misma regex: no vale.
        ("PS2021_data_20211010_csv.zip", 2025, None),
    ],
)
def test_clasificar_zip(nombre, anio, esperado):
    assert cz.clasificar_zip(nombre, anio) == esperado


def test_descubrir_zips_resuelve_contra_la_url_final_y_elige_el_reg_mas_nuevo():
    pagina = """
      <a href="PS2021_data_20211010_csv.zip">CSV</a>
      <a href="PS2021_data_20211010_xlsx.zip">Excel</a>
      <a href="PS2021reg20211010_csv.zip">CSV</a>
      <a href="PS2021reg20211111_csv.zip">CSV</a>
      <a href='PS2021ciselniky20211006_csv.zip'>CSV</a>
      <a href="PS2021regPopis_xsd.zip">XSD</a>
    """
    # Se pide volby.cz, responde (302) volby.gov.cz: los enlaces son relativos a ESTA.
    urls = cz.descubrir_zips(pagina, "https://volby.gov.cz/opendata/ps2021/ps2021_opendata.htm",
                             2021)
    assert urls == {
        "data": "https://volby.gov.cz/opendata/ps2021/PS2021_data_20211010_csv.zip",
        "reg": "https://volby.gov.cz/opendata/ps2021/PS2021reg20211111_csv.zip",
        "ciselniky": "https://volby.gov.cz/opendata/ps2021/PS2021ciselniky20211006_csv.zip",
    }


def test_descubrir_zips_falla_si_falta_una_clase():
    with pytest.raises(RuntimeError, match="ciselniky"):
        cz.descubrir_zips('<a href="PS2025data20251005_csv.zip"></a>'
                          '<a href="PS2025reg20251005_csv.zip"></a>',
                          "https://volby.gov.cz/opendata/ps2025/x.htm", 2025)


class SesionFalsa:
    """Sirve la página (ya redirigida a volby.gov.cz) y zips mínimos; cuenta peticiones."""

    PAGINA = (
        '<a href="PS2025data20251005_csv.zip"></a><a href="PS2025reg20251005_csv.zip"></a>'
        '<a href="PS2025ciselniky20251005_csv.zip"></a><a href="PS2025dataPopis_xsd.zip"></a>'
    )

    def __init__(self) -> None:
        self.urls: list[str] = []

    def get(self, url: str, *, params=None) -> PoliteResponse:
        self.urls.append(url)
        if url.endswith(".htm"):
            return PoliteResponse(
                url=url.replace("www.volby.cz", "volby.gov.cz"), status=200,
                content=self.PAGINA.encode(), headers={"Content-Type": "text/html"},
            )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("csv_od/x.csv", "a,b\n1,2\n")
        return PoliteResponse(url=url, status=200, content=buf.getvalue(),
                              headers={"Content-Type": "application/zip"})


def test_descargar_descubre_baja_y_reutiliza_la_cache(tmp_path):
    sesion = SesionFalsa()
    descargas = cz.descargar(sesion, 2025, tmp_path)
    assert [d.extension for d in descargas] == ["html", "zip", "zip", "zip"]
    assert sesion.urls[0] == "https://www.volby.cz/opendata/ps2025/ps2025_opendata.htm"
    assert sesion.urls[1:] == [
        "https://volby.gov.cz/opendata/ps2025/PS2025data20251005_csv.zip",
        "https://volby.gov.cz/opendata/ps2025/PS2025reg20251005_csv.zip",
        "https://volby.gov.cz/opendata/ps2025/PS2025ciselniky20251005_csv.zip",
    ]
    carpeta = tmp_path / "elecciones_cz" / "2025"
    assert sorted(p.name for p in carpeta.iterdir()) == [
        "PS2025ciselniky20251005_csv.zip", "PS2025data20251005_csv.zip",
        "PS2025reg20251005_csv.zip", "ps2025_opendata.htm",
    ]
    assert all(d.http_status == 200 for d in descargas)

    # Segunda vez: todo está en caché y no se toca la red.
    sesion2 = SesionFalsa()
    otra = cz.descargar(sesion2, 2025, tmp_path)
    assert sesion2.urls == []
    assert [d.extension for d in otra] == ["html", "zip", "zip", "zip"]
    assert [d.content for d in otra] == [d.content for d in descargas]
    assert all(d.http_status is None for d in otra)


def test_descargar_rechaza_anio_no_implementado(tmp_path):
    with pytest.raises(ValueError, match="2013"):
        cz.descargar(SesionFalsa(), 2013, tmp_path)


# ── Lectura de los CSV en sus tres layouts ───────────────────────────────────

def zip_con(ficheros: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for nombre, contenido in ficheros.items():
            z.writestr(nombre, contenido)
    return buf.getvalue()


def test_leer_csv_zip_2017_raiz_punto_y_coma_cp1250():
    linea = "7200;7204;662;7213;500011;\"Želechovice nad Dřevnicí\";13;1;3;500011\n"
    z = zip_con({"pscoco.csv": (
        "KRAJ;OKRES;CPOU;ORP;OBEC;NAZEVOBCE;VOLKRAJ;MINOKRSEK1;MAXOKRSEK1;OBEC_PREZ\n" + linea
    ).encode("cp1250")})
    filas = cz.leer_csv_zip(z, "pscoco.csv")
    assert filas == [{
        "KRAJ": "7200", "OKRES": "7204", "CPOU": "662", "ORP": "7213", "OBEC": "500011",
        "NAZEVOBCE": "Želechovice nad Dřevnicí", "VOLKRAJ": "13", "MINOKRSEK1": "1",
        "MAXOKRSEK1": "3", "OBEC_PREZ": "500011",
    }]


def test_leer_csv_zip_prefiere_csv_od_sobre_csv():
    z = zip_con({
        "csv/psvolkr.csv": "VOLKRAJ;NAZVOLKRAJ;KRAJ;MAXKAND\n1;\"Hl. m. Praha\";1100;36\n".encode(
            "cp1250"),
        "csv_od/psvolkr.csv": (
            b"\xef\xbb\xbfVOLKRAJ,NAZVOLKRAJ,KRAJ,MAXKAND\n1,\"Hl. m. Praha\",1100,36\n"
        ),
    })
    filas = cz.leer_csv_zip(z, "psvolkr.csv")
    assert filas == [
        {"VOLKRAJ": "1", "NAZVOLKRAJ": "Hl. m. Praha", "KRAJ": "1100", "MAXKAND": "36"}
    ]


def test_leer_csv_zip_fichero_ausente():
    with pytest.raises(FileNotFoundError, match="psrzvo.csv"):
        cz.leer_csv_zip(zip_con({"csv_od/pscoco.csv": b"a,b\n"}), "psrzvo.csv")


def test_clasificar_descargas_por_contenido(descargas):
    zips = cz.clasificar_descargas(descargas)
    assert set(zips) == {"data", "reg", "ciselniky"}
    with pytest.raises(ValueError, match="reg"):
        cz.clasificar_descargas([d for d in descargas if "PS2025reg" not in d.url])


# ── Join okrsek → kraj ───────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def tablas():
    cis = zip_de(FIXTURE / "ciselniky")
    data = zip_de(FIXTURE / "data")
    reg = zip_de(FIXTURE / "reg")
    return {
        "pst4": cz.leer_csv_zip(data, "pst4.csv"),
        "pst4p": cz.leer_csv_zip(data, "pst4p.csv"),
        "psrk": cz.leer_csv_zip(reg, "psrk.csv"),
        "psrkl": cz.leer_csv_zip(reg, "psrkl.csv"),
        "pscoco": cz.leer_csv_zip(cis, "pscoco.csv"),
        "psrzvo": cz.leer_csv_zip(cis, "psrzvo.csv"),
        "psvolkr": cz.leer_csv_zip(cis, "psvolkr.csv"),
        "cnumnuts": cz.leer_csv_zip(cis, "cnumnuts.csv"),
    }


def test_kraj_por_okrsek_une_pscoco_y_psrzvo(tablas):
    mapa, validos = cz.kraj_por_okrsek(tablas["pst4"], tablas["pscoco"], tablas["psrzvo"])
    assert mapa == {"7": "1", "8": "1", "9": "1", "3276": "5", "3277": "5", "3278": "5",
                    "14756": "1"}
    assert validos == VOTOS_PRAHA + VOTOS_KV == 3039


def test_kraj_por_okrsek_sin_psrzvo_no_pierde_el_extranjero_en_silencio(tablas):
    # Zahraničí (999997) trae VOLKRAJ vacío en pscoco 2025: sin psrzvo debe LANZAR,
    # no dejar fuera sus votos.
    with pytest.raises(ValueError, match=r"\('999997', '45'\)"):
        cz.kraj_por_okrsek(tablas["pst4"], tablas["pscoco"], None)


def test_kraj_por_okrsek_ignora_filas_que_no_son_t4(tablas):
    suma = [dict(tablas["pst4"][0], ID_OKRSKY="999", TYP_FORM="3", PL_HL_CELK="100000")]
    mapa, validos = cz.kraj_por_okrsek(tablas["pst4"] + suma, tablas["pscoco"], tablas["psrzvo"])
    assert "999" not in mapa
    assert validos == 3039


def test_votos_por_kraj_suma_poc_hlasu(tablas):
    mapa, _ = cz.kraj_por_okrsek(tablas["pst4"], tablas["pscoco"], tablas["psrzvo"])
    votos = cz.votos_por_kraj(tablas["pst4p"], mapa)
    assert sum(v for (k, _), v in votos.items() if k == "1") == VOTOS_PRAHA
    assert sum(v for (k, _), v in votos.items() if k == "5") == VOTOS_KV
    assert votos[("1", "11")] == 780   # SPOLU en Praha 1 (incl. Hongkong)
    assert votos[("5", "22")] == 418   # ANO en Velká Hleďsebe


def test_votos_por_kraj_falla_con_okrsek_huerfano(tablas):
    mapa, _ = cz.kraj_por_okrsek(tablas["pst4"], tablas["pscoco"], tablas["psrzvo"])
    del mapa["3276"]
    with pytest.raises(ValueError, match="3276"):
        cz.votos_por_kraj(tablas["pst4p"], mapa)


# ── Escaños, partidos, kraje ─────────────────────────────────────────────────

def test_escanos_por_kraj_cuenta_mandat_a(tablas):
    escanos = cz.escanos_por_kraj(tablas["psrk"])
    praha = {k: n for (kraj, k), n in escanos.items() if kraj == "1"}
    assert praha == {"11": 9, "22": 5, "16": 4, "23": 3, "6": 1, "20": 1}
    assert sum(praha.values()) == 23
    kv = {k: n for (kraj, k), n in escanos.items() if kraj == "5"}
    assert kv == {"22": 3, "11": 1}


def test_partidos_sigla_zkratkak8_y_nombre_nazevcelk(tablas):
    partidos, declarados = cz.partidos_de(tablas["psrkl"])
    assert len(partidos) == 26
    assert partidos["22"].sigla == "ANO"
    assert partidos["22"].nombre == "ANO 2011"
    assert partidos["11"].sigla == "SPOLU"
    assert partidos["11"].nombre == "SPOLU (ODS, KDU-ČSL, TOP 09)"
    assert partidos["13"].sigla == "Nevolte Urza.cz"   # ZKRATKAK8 son hasta 15 caracteres
    assert declarados["22"] == 8 and declarados["11"] == 10


def test_partidos_respaldo_de_sigla_y_desambiguacion():
    filas = [
        {"KSTRANA": "1", "ZKRATKAK8": "", "ZKRATKAK30": "Strana A", "NAZEV_STRK": "x",
         "NAZEVCELK": "Strana A celá", "POCMANDCR": "0"},
        {"KSTRANA": "2", "ZKRATKAK8": "", "ZKRATKAK30": "", "NAZEV_STRK": "Strana B",
         "NAZEVCELK": "", "NAZEVPLNY": "Strana B plná", "POCMANDCR": ""},
        {"KSTRANA": "3", "ZKRATKAK8": "DUP", "NAZEVCELK": "Primera DUP", "POCMANDCR": "1"},
        {"KSTRANA": "4", "ZKRATKAK8": "DUP", "NAZEVCELK": "Segunda DUP", "POCMANDCR": "2"},
    ]
    partidos, declarados = cz.partidos_de(filas)
    assert partidos["1"].sigla == "Strana A" and partidos["1"].nombre == "Strana A celá"
    assert partidos["2"].sigla == "Strana B" and partidos["2"].nombre == "Strana B plná"
    assert partidos["3"].sigla == "DUP (3)" and partidos["4"].sigla == "DUP (4)"
    assert declarados == {"1": 0, "2": 0, "3": 1, "4": 2}


@pytest.mark.parametrize(
    ("nuts", "iso"),
    [("CZ010", "CZ-10"), ("CZ020", "CZ-20"), ("CZ063", "CZ-63"), ("CZ080", "CZ-80"),
     ("CZ0", None), ("CZ01", None), ("CZ0201", None), ("", None)],
)
def test_iso_de_nuts(nuts, iso):
    assert cz.iso_de_nuts(nuts) == iso


def test_mapa_kraje_desde_cnumnuts_coincide_con_el_estatico(tablas):
    assert cz.mapa_kraje(tablas["psvolkr"], tablas["cnumnuts"]) == {
        "1": ("Hl. m. Praha", "CZ-10"),
        "5": ("Karlovarský", "CZ-41"),
    }


def test_mapa_kraje_sin_nuts_usa_el_respaldo_y_con_nuts_distinto_lanza(tablas):
    assert cz.mapa_kraje(tablas["psvolkr"], []) == {
        "1": ("Hl. m. Praha", "CZ-10"), "5": ("Karlovarský", "CZ-41"),
    }
    torcido = [dict(r, NUTS="CZ042") if r["NUMNUTS"] == "4100" else r for r in tablas["cnumnuts"]]
    with pytest.raises(ValueError, match="CZ-42"):
        cz.mapa_kraje(tablas["psvolkr"], torcido)


def test_volkraj_iso_estatico_tiene_los_14():
    assert len(cz.VOLKRAJ_ISO) == 14
    assert len(set(cz.VOLKRAJ_ISO.values())) == 14
    assert cz.VOLKRAJ_ISO["10"] == "CZ-63" and cz.VOLKRAJ_ISO["14"] == "CZ-80"


# ── parse + validar ──────────────────────────────────────────────────────────

def test_parse_circunscripciones(parseado):
    assert [(c.codigo, c.nombre, c.tier, c.escanos, c.esquema_existente)
            for c in parseado.circunscripciones] == [
        ("1", "Hl. m. Praha", 1, 23, ("iso_3166_2", "CZ-10")),
        ("5", "Karlovarský", 1, 4, ("iso_3166_2", "CZ-41")),
    ]


def test_parse_filas(parseado):
    por_clave = {(f.circ_codigo, f.sigla): f for f in parseado.filas}
    assert len(por_clave) == len(parseado.filas) == 35
    assert all(f.tier == 1 and f.vuelta == 1 for f in parseado.filas)
    spolu = por_clave[("1", "SPOLU")]
    assert (spolu.votos, spolu.escanos) == (780, 9)
    ano_kv = por_clave[("5", "ANO")]
    assert (ano_kv.votos, ano_kv.escanos) == (418, 3)
    # Partido con votos y sin escaño: escanos = 0, no None.
    assert por_clave[("5", "Piráti")].escanos == 0
    assert sum(f.votos for f in parseado.filas) == 3039


def test_parse_partidos_y_licencia(parseado):
    siglas = {p.sigla for p in parseado.partidos}
    assert {"ANO", "SPOLU", "STAN", "Piráti", "SPD", "AUTO", "Nevolte Urza.cz"} <= siglas
    assert len(parseado.partidos) == 26
    assert parseado.evidencia_licencia.startswith("Český statistický úřad na základě usnesení")
    assert parseado.evidencia_licencia.endswith("zveřejněných dat.")
    assert '"Partnerství pro otevřené vládnutí"' in parseado.evidencia_licencia


def test_validar_con_meta_del_recorte(parseado):
    meta = EleccionMeta(
        slug="cz-ps-2025-10-03-recorte", jurisdiccion_id="CZ-PS", fecha=date(2025, 10, 3),
        denominacion="recorte", escanos_totales=27, source_id=cz.SOURCE_ID,
        esquema_circ=cz.ESQUEMA_CIRC, n_circunscripciones=2, escanos_tier1=27,
    )
    conteos = validar(meta, parseado)
    assert conteos["circunscripciones_tier1"] == 2
    assert conteos["votos"] == 3039
    assert conteos["escanos_tier1"] == conteos["escanos"] == 27
    assert conteos["filas"] == 35
    assert conteos["partidos"] == 26
    # Con la meta real (14 kraje, 200 escaños) el recorte NO pasa: validar sí mira.
    with pytest.raises(ValidacionError, match="14"):
        validar(cz.elecciones()[2025], parseado)


def test_parse_cuadra_escanos_contra_pocmandcr(descargas):
    reg = zip_de(FIXTURE / "reg")
    with zipfile.ZipFile(io.BytesIO(reg)) as z:
        psrkl = z.read("csv_od/psrkl.csv").decode("utf-8")
        psrk = z.read("csv_od/psrk.csv")
    # ANO declara 8 en el recorte; se le ponen 9.
    psrkl_torcido = psrkl.replace(",A,,8,ANO 2011", ",A,,9,ANO 2011")
    assert psrkl_torcido != psrkl
    reg_torcido = zip_con({"csv_od/psrkl.csv": psrkl_torcido.encode(), "csv_od/psrk.csv": psrk})
    otras = [descarga_zip("reg", reg_torcido) if "PS2025reg" in d.url else d for d in descargas]
    with pytest.raises(ValueError, match="POCMANDCR"):
        cz.parse(otras, 2025)


def test_parse_cuadra_votos_contra_pl_hl_celk(descargas):
    data = zip_de(FIXTURE / "data")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        pst4 = z.read("csv_od/pst4.csv").decode("utf-8")
        pst4p = z.read("csv_od/pst4p.csv")
    pst4_torcido = pst4.replace(",611,601\n", ",611,600\n")
    assert pst4_torcido != pst4
    data_torcido = zip_con({"csv_od/pst4.csv": pst4_torcido.encode(), "csv_od/pst4p.csv": pst4p})
    otras = [descarga_zip("data", data_torcido) if "PS2025data" in d.url else d
             for d in descargas]
    with pytest.raises(ValueError, match="PL_HL_CELK"):
        cz.parse(otras, 2025)
