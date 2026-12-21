from __future__ import annotations

import json

import pytest

from datamaps_ingest.sources import edgar

CAB = [*edgar.COLUMNAS_FIJAS, "Y_2023", "Y_2024"]


def _doc(filas):
    meta = [["Unit:", "Gg"], [None], list(edgar.COLUMNAS_FIJAS) + ["Y_2023", "Y_2024"]]
    return json.loads(edgar.transcribir([*meta, *filas], url="u", sha256="x", bytes_zip=1))


def _fila(codigo, nombre, a, b):
    return ["Annex", "g", codigo, nombre, "CH4", a, b]


def test_descarta_no_paises_y_anota_combinados() -> None:
    doc = _doc([
        _fila("ESP", "Spain", "1500", "1525.6"),
        _fila("AIR", "Int. Aviation", "0.1", "0.1"),
        _fila("SEA", "Int. Shipping", "0.1", "0.1"),
        _fila("ANT", "Netherlands Antilles", "1", "1"),
        _fila("SCG", "Serbia and Montenegro", "1", "1"),
        _fila("EU27", "EU27", "1", "1"),
        _fila("GLOBAL TOTAL", "GLOBAL TOTAL", "1", "1"),
        _fila("AFG", "Afghanistan", "570", None),
    ])
    series = {s.codigo_ine: s for s in edgar.parse_datos(doc, "CH4", nombre="CH4", unidad="kt")}
    assert set(series) == {"ESP", "AFG"}
    assert "incluye Andorra" in series["ESP"].nombre
    assert "incluye" not in series["AFG"].nombre
    esp = series["ESP"]
    assert [d.periodo for d in esp.datos] == ["2023", "2024"]
    assert esp.datos[-1].valor == pytest.approx(1525.6) and esp.datos[-1].periodo_codigo == "A"
    assert [d.periodo for d in series["AFG"].datos] == ["2023"]  # sin hueco inventado


def test_unidad_inesperada_falla() -> None:
    with pytest.raises(RuntimeError):
        edgar.transcribir([["Unit:", "Mt"], list(CAB)], url="u", sha256="x", bytes_zip=1)


def test_cabecera_cambiada_falla() -> None:
    with pytest.raises(RuntimeError):
        edgar.transcribir([["Unit:", "Gg"], ["a", "b"]], url="u", sha256="x", bytes_zip=1)
