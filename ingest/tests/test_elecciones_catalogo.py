"""Tests del índice de procedencia (`elecciones_catalogo`, migración 119).

El índice real (compilación de un tercero) no se distribuye con el repositorio:
el cargador se prueba con `fixtures/elecciones_indice/indice_sintetico.csv`, un
índice escrito a mano con las fuentes oficiales que el propio proyecto adopta.
Si hay una copia local del índice real en `catalogs/`, se comprueba además que
sigue teniendo la forma que la 119 espera.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from datamaps_ingest import catalog, elecciones_catalogo
from datamaps_ingest.elecciones_catalogo import (
    ADOPTADAS,
    CATEGORIAS,
    MAPA_JUR,
    load_indice,
    resumen,
    ruta_indice,
    source_id_adoptado,
)

SINTETICO = Path(__file__).parent / "fixtures" / "elecciones_indice" / "indice_sintetico.csv"


def test_el_indice_sintetico_tiene_la_forma_que_espera_la_119() -> None:
    filas = load_indice(SINTETICO)
    r = resumen(filas)
    assert r["enlaces"] == 12
    assert r["jurisdicciones"] == 7
    # Las seis jurisdicciones que modelamos están en el índice.
    assert r["modeladas"] == len(MAPA_JUR)
    assert r["adoptados"] == 10
    assert {f.categoria for f in filas} == set(CATEGORIAS)


def test_ningun_enlace_apunta_a_poliwave() -> None:
    assert all("poliwave.com" not in f.url for f in load_indice(SINTETICO))


@pytest.mark.skipif(not ruta_indice().exists(),
                    reason="el índice real no se distribuye con el repositorio")
def test_la_copia_local_del_indice_real_conserva_su_forma() -> None:
    filas = load_indice()
    r = resumen(filas)
    assert r["modeladas"] == len(MAPA_JUR)
    assert {f.categoria for f in filas} <= set(CATEGORIAS)
    assert all("poliwave.com" not in f.url for f in filas)


def test_sin_fichero_el_error_explica_que_no_se_distribuye(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no se distribuye"):
        load_indice(tmp_path / "no-existe.csv")


def test_las_fuentes_adoptadas_existen_en_el_catalogo_maestro() -> None:
    """Cada `source_id` de ADOPTADAS tiene que ser una fila de
    phase1_spain_sources.csv: si no, la FK de jurisdiccion_fuente quedaría a NULL
    en silencio y el índice diría que no traemos un dato que sí traemos."""
    maestro = {r.source_id for r in catalog.load_source_catalog(None)}
    faltan = sorted({sid for _, sid in ADOPTADAS} - maestro)
    assert not faltan, faltan


def test_los_enlaces_primarios_adoptados_se_reconocen() -> None:
    filas = load_indice(SINTETICO)
    por_jur = {}
    for f in filas:
        if f.source_id:
            por_jur.setdefault(f.jurisdiccion_codigo, set()).add(f.source_id)
    assert "bundeswahlleiterin_kerg" in por_jur["DE-FED"]
    assert "centraldedados_legislativas_1975_2011" in por_jur["PT-GEN"]
    assert "interno_eligendo_camera" in por_jur["IT-GEN"]
    assert "datagouv_legislatives_resultats" in por_jur["FR-GEN"]
    assert "csu_volby_ps" in por_jur["CZ-GEN"]
    assert "mir_infoelectoral_resultados" in por_jur["ES-GEN"]
    assert "XX-GEN" not in por_jur


def test_prefijo_mas_largo_gana() -> None:
    assert source_id_adoptado(
        "https://www.bundeswahlleiterin.de/bundestagswahlen/2025/wahlkreiseinteilung/downloads.html"
    ) == "bundeswahlleiterin_wahlkreise_geometrie"
    assert source_id_adoptado(
        "https://www.bundeswahlleiterin.de/dam/jcr/x/btw21_kerg2.csv"
    ) == "bundeswahlleiterin_kerg"
    assert source_id_adoptado("https://en.wikipedia.org/wiki/x") is None


def test_rechaza_enlaces_a_poliwave_y_categorias_desconocidas(tmp_path: Path) -> None:
    cab = ",".join(elecciones_catalogo.COLUMNAS)
    malo = tmp_path / "indice.csv"
    malo.write_text(
        cab + "\nXX-GEN,X,1,2020,FPTP,Results & vote data,https://www.poliwave.com/x,poliwave.com,1,2020,\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="poliwave.com"):
        load_indice(malo)
    malo.write_text(
        cab + "\nXX-GEN,X,1,2020,FPTP,Otra cosa,https://a.b/c,a.b,1,2020,\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="categoría"):
        load_indice(malo)


def test_dedup_por_jurisdiccion_y_url(tmp_path: Path) -> None:
    cab = ",".join(elecciones_catalogo.COLUMNAS)
    fila = "DE-FED,Germany,30,1919–2025,MMP,Results & vote data,https://a.b/c,a.b,1,2020,"
    p = tmp_path / "indice.csv"
    p.write_text(cab + "\n" + fila + "\n" + fila + "\n", encoding="utf-8")
    filas = load_indice(p)
    assert len(filas) == 1
    assert filas[0].jurisdiccion_id == "DE-BT"
    assert filas[0].n_elecciones == 30
