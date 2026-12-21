from __future__ import annotations

from pathlib import Path

import pytest

from datamaps_ingest.catalog import (
    CATALOG_COLUMNS,
    avisos_licencia,
    default_catalog_path,
    load_source_catalog,
)


def test_phase1_catalog_has_required_columns() -> None:
    header = default_catalog_path().read_text(encoding="utf-8").splitlines()[0].split(",")

    assert header == list(CATALOG_COLUMNS)
    # 15 de siempre + los cuatro flags y su clasificacion (078) + licencia_spdx (186).
    assert len(header) == 21


def test_las_fuentes_del_registro_unico_estan_en_el_csv() -> None:
    """Las que siembra la 186 (§ E.1): las mismas filas que mantiene catalog-load."""
    rows = {row.source_id: row for row in load_source_catalog()}
    abiertas = {"geoboundaries_cgaz", "geoboundaries_gbopen", "natural_earth", "un_m49",
                "wikidata", "frus_office_historian", "datamaps_editorial"}
    assert abiertas | {"appeal_lytton"} <= set(rows)
    for sid in abiertas:
        assert rows[sid].licencia_clasificada, sid
        assert rows[sid].licencia_clasificacion in {"inferida", "manual"}, sid
    # El informe Lytton queda cerrado: sin indicadores ni clasificacion.
    lytton = rows["appeal_lytton"]
    assert not lytton.licencia_clasificada and lytton.licencia_clasificacion == ""
    assert rows["geoboundaries_cgaz"].licencia_spdx == "CC-BY-4.0"
    gbopen = rows["geoboundaries_gbopen"]
    assert gbopen.copyleft is True and gbopen.licencia_spdx == ""


def test_licencia_spdx_con_formato(tmp_path: Path) -> None:
    lineas = default_catalog_path().read_text(encoding="utf-8").splitlines()
    malo = tmp_path / "c.csv"
    fila = lineas[1].rsplit(",", 1)[0] + ",CC BY 4.0"
    malo.write_text("\n".join([lineas[0], fila]) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="SPDX"):
        load_source_catalog(malo)


def test_phase1_catalog_is_valid_and_unique() -> None:
    rows = load_source_catalog()

    source_ids = {row.source_id for row in rows}
    assert len(rows) >= 12
    assert len(source_ids) == len(rows)
    assert {
        "mir_infoelectoral_resultados",
        "ign_cnig_lineas_limite",
        "ine_datos_abiertos",
        "boe_opendata",
        "hacienda_central_informacion",
    }.issubset(source_ids)


def test_catalog_marca_las_descartadas_y_solo_esas() -> None:
    """El descarte vive en el CSV, que es lo unico reproducible en una BD nueva."""
    rows = {row.source_id: row for row in load_source_catalog()}

    descartadas = {sid for sid, row in rows.items() if row.descarte_motivo}
    assert descartadas == {"boe_opendata", "hacienda_datos_abiertos"}
    for sid in descartadas:
        assert "verificada en vivo" in rows[sid].descarte_motivo.lower()


def test_catalog_rechaza_filas_con_campos_de_mas(tmp_path: Path) -> None:
    """Una coma sin comillas partia la fila y `notes` entraba truncada en la BD."""
    catalog = tmp_path / "sources.csv"
    catalog.write_text(
        ",".join(CATALOG_COLUMNS)
        + "\n"
        + "mala,Fuente mala,territorios,poblacion,municipio,Proveedor,"
        + "https://example.com,download,CC-BY 4.0,true,anual,CSV,1,"
        + "una nota con coma, y su segunda mitad,,,,,,,\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="campos de mas"):
        load_source_catalog(catalog)


def test_catalog_conserva_las_notas_enteras() -> None:
    """El sintoma que delato el fallo: la nota del SEPE cortada por la coma."""
    rows = {row.source_id: row for row in load_source_catalog()}

    assert rows["sepe_paro_municipios"].notes.endswith("hasta octubre de 2019")
    assert rows["ine_cartografia_seccionado"].notes.endswith("este la cartografia)")


def test_catalog_rejects_sources_without_license(tmp_path: Path) -> None:
    catalog = tmp_path / "sources.csv"
    catalog.write_text(
        ",".join(CATALOG_COLUMNS)
        + "\n"
        + "bad_source,Fuente mala,territorios,poblacion,municipio,Proveedor,"
        + "https://example.com,download,,true,anual,CSV,1,Sin licencia,,,,,,\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="license es obligatorio"):
        load_source_catalog(catalog)


def test_catalog_rejects_non_official_url(tmp_path: Path) -> None:
    catalog = tmp_path / "sources.csv"
    catalog.write_text(
        ",".join(CATALOG_COLUMNS)
        + "\n"
        + "bad_source,Fuente mala,territorios,poblacion,municipio,Proveedor,"
        + "ftp://example.com,download,CC-BY 4.0,true,anual,CSV,1,URL mala,,,,,,\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="official_url debe ser URL"):
        load_source_catalog(catalog)


# ── Flags de licencia (Bloque 5, migracion 078) ───────────────────────────────

_FILA = (
    "{sid},Fuente,territorios,poblacion,municipio,Proveedor,"
    "https://example.com,download,{lic},true,anual,CSV,1,nota,{descarte},"
    "{r},{d},{c},{cl},{clasif}\n"
)


def _catalogo(tmp_path: Path, *filas: str) -> Path:
    catalog = tmp_path / "sources.csv"
    catalog.write_text(",".join(CATALOG_COLUMNS) + "\n" + "".join(filas), encoding="utf-8")
    return catalog


def _fila(sid: str = "f", lic: str = "CC-BY 4.0", descarte: str = "",
          r: str = "", d: str = "", c: str = "", cl: str = "", clasif: str = "") -> str:
    return _FILA.format(sid=sid, lic=lic, descarte=descarte, r=r, d=d, c=c, cl=cl, clasif=clasif)


def test_flags_tri_estado_true_false_y_vacio(tmp_path: Path) -> None:
    """Vacio no es false: es "no consta" (NULL), y al servir NULL cierra."""
    rows = load_source_catalog(_catalogo(
        tmp_path,
        _fila("sa", r="true", d="true", c="true", cl="true", clasif="evidencia"),
        _fila("nc", r="true", d="true", c="false", cl="false", clasif="inferida"),
        _fila("nada"),
    ))
    por_id = {row.source_id: row for row in rows}
    assert (por_id["sa"].redistribuible, por_id["sa"].copyleft) == (True, True)
    assert por_id["nc"].comercial is False
    assert por_id["nada"].redistribuible is None
    assert por_id["nada"].licencia_clasificacion == ""
    assert not por_id["nada"].licencia_clasificada


def test_copyleft_sin_derivable_se_rechaza(tmp_path: Path) -> None:
    catalog = _catalogo(
        tmp_path, _fila(r="true", d="false", c="true", cl="true", clasif="inferida")
    )
    with pytest.raises(ValueError, match="incoherente"):
        load_source_catalog(catalog)


def test_flags_a_medias_se_rechazan(tmp_path: Path) -> None:
    catalog = _catalogo(tmp_path, _fila(r="true", d="true", clasif="inferida"))
    with pytest.raises(ValueError, match="incompletos"):
        load_source_catalog(catalog)


def test_flags_sin_clasificacion_y_clasificacion_sin_flags_se_rechazan(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="sin licencia_clasificacion"):
        load_source_catalog(_catalogo(tmp_path, _fila(r="true", d="true", c="true", cl="false")))
    with pytest.raises(ValueError, match="sin flags"):
        load_source_catalog(_catalogo(tmp_path, _fila(clasif="manual")))
    with pytest.raises(ValueError, match="licencia_clasificacion debe ser"):
        load_source_catalog(_catalogo(
            tmp_path, _fila(r="true", d="true", c="true", cl="false", clasif="verificada")
        ))


def test_descartada_con_flags_vacios_se_acepta_sin_aviso(tmp_path: Path) -> None:
    """Una fuente descartada no se sirve nunca: no tiene sentido exigirle flags."""
    rows = load_source_catalog(_catalogo(
        tmp_path,
        _fila("fuera", descarte="Descartada verificada en vivo"),
        _fila("viva"),
    ))
    assert avisos_licencia(rows) == ["viva: sin flags de licencia (no podra activarse ni servirse)"]


def test_las_fuentes_activas_del_catalogo_real_estan_clasificadas() -> None:
    """Las fuentes con series publicadas hoy: sin los cuatro flags el CHECK
    `active ⇒ clasificada` (078) rechazaria el proximo catalog-load."""
    rows = {row.source_id: row for row in load_source_catalog()}
    activas = {
        "ine_datos_abiertos", "sepe_paro_municipios", "hacienda_central_informacion",
        "bde_estadisticas", "wb_wdi_2026_07", "eurostat_dissemination", "ggdc_mpd_2023",
        "imf_weo_2026_04", "imf_weo_2026_10", "imf_fm_2026_04", "imf_ara_2026_05",
        "imf_gdd_2025_09", "imf_fpp_2025_12",
    }
    assert activas <= set(rows)
    for sid in activas:
        assert rows[sid].licencia_clasificada, sid
        assert rows[sid].licencia_clasificacion in {"evidencia", "inferida", "manual"}, sid
    # Copyleft conocido: la CNMC es CC BY-SA 4.0 (evidencia en raw_license_evidence).
    assert rows["cnmc_data"].copyleft is True
    assert rows["cnmc_data"].licencia_clasificacion == "evidencia"
    # InfoElectoral: clasificada por el dueño el 2026-11-09 (RISP con atribucion), sin evidencia.
    mir = rows["mir_infoelectoral_resultados"]
    flags = (mir.redistribuible, mir.derivable, mir.comercial, mir.copyleft)
    assert flags == (True, True, True, False)
    assert mir.licencia_clasificacion == "manual"
    assert mir.licencia_clasificada


def test_el_spdx_que_siembra_la_186_es_el_del_csv() -> None:
    """catalog-load reescribe licencia_spdx de las filas del CSV: tiene que llevar el mismo valor
    que la 186 puso a las fuentes que ya estaban, o el primer catalog-load lo borra."""
    import re

    sql = next(Path(__file__).resolve().parents[2].glob("db/migrations/186_*.up.sql")).read_text(
        encoding="utf-8")
    bloque = sql.split("UPDATE raw.raw_sources s", 1)[1].split("AS v(id, spdx)", 1)[0]
    sembradas = dict(re.findall(r"\('([a-z0-9_]+)',\s*'([^']+)'\)", bloque))
    assert len(sembradas) == 7
    rows = {row.source_id: row for row in load_source_catalog()}
    for sid, spdx in sembradas.items():
        if sid in rows:
            assert rows[sid].licencia_spdx == spdx, sid
