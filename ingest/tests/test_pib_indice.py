"""El índice de volumen es una expresión de `pib`, no un nivel.

`indicador='pib'` contenía a la vez el PIB corriente del FMI (miles de millones
US$) y el índice de volumen encadenado del INE. La migración 035 separó el índice
en `pib_indice` porque mezclados no significaban nada; la 137 lo devuelve a `pib`
como su propia celda, `normalizacion=indice`, para que el selector ofrezca un
solo PIB. Estos tests fijan que la celda sigue apartada de los niveles.
"""

from __future__ import annotations

from datamaps_ingest.pipeline import conflictos_de_unidad, load_series_catalog


def test_la_serie_de_indice_del_ine_es_la_expresion_indice_de_pib() -> None:
    cntr = next(
        r for r in load_series_catalog(source_id="ine_datos_abiertos")
        if r.serie_externa == "CNTR4865"
    )
    assert cntr.indicador == "pib"
    assert cntr.unidad == "índice"
    assert cntr.dims == {
        "normalizacion": "indice", "precios": "encadenados", "frecuencia": "trimestral",
    }


def test_ningun_indicador_se_llama_pib_indice() -> None:
    assert not [r for r in load_series_catalog() if r.indicador == "pib_indice"]


def test_los_niveles_de_pib_no_son_numeros_indice() -> None:
    """Fuera de `normalizacion=indice`, `pib` son NIVELES monetarios.

    Desde la migración 088 `pib` tiene una unidad POR EXPRESIÓN (M US$, M int$,
    M€, M LCU y sus versiones a precios constantes), así que ya no se puede
    exigir una sola. Lo que sigue en pie —y es lo que este test vigila desde la
    035— es que el índice no se cuele en ninguna celda de nivel, y que cada celda
    tenga la suya: `conflictos_de_unidad` cubre lo segundo.
    """
    filas = [r for r in load_series_catalog() if r.indicador == "pib"]
    indices = [r for r in filas if r.dims.get("normalizacion") == "indice"]
    niveles = [r for r in filas if r.dims.get("normalizacion") != "indice"]
    assert {r.unidad_publicada for r in indices} == {"índice"}
    unidades = {r.unidad_publicada for r in niveles}
    assert all("índice" not in u and "indice" not in u for u in unidades), unidades
    # Todas son monetarias: llevan el símbolo de su moneda o dicen LCU.
    assert all(
        any(t in u for t in ("US$", "int$", "€", "LCU")) for u in unidades
    ), unidades
    # Y ninguna serie de `pib` se cuela sin declarar su expresión.
    assert all(r.dims for r in filas), [r.serie_externa for r in filas if not r.dims]


def test_el_catalogo_no_tiene_conflictos_de_unidad() -> None:
    """Guardia de regresión: cualquier alta futura que mezcle escalas rompe aquí."""
    assert conflictos_de_unidad(load_series_catalog()) == {}
