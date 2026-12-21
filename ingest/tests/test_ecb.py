from __future__ import annotations

from pathlib import Path

from datamaps_ingest.indicadores import SOURCES, EcbSource
from datamaps_ingest.pipeline import CatalogEntry
from datamaps_ingest.sources import ecb

FIXTURE = Path(__file__).parent / "fixtures" / "ecb_exr_recorte.csv"
CTX = {"USA", "GRC", "ROU"}


def _entry() -> CatalogEntry:
    return CatalogEntry(
        source_id="ecb_data_portal", serie_externa="M", indicador="tipo_cambio_eur",
        nombre="Tipo de cambio", periodicidad="mensual", unidad="moneda nacional por €",
    )


def test_una_serie_por_divisa_con_pais_emisor() -> None:
    series = {s.cod: s for s in ecb.parse_datos(FIXTURE.read_bytes(), "M")}
    assert set(series) == {"M.USD", "M.GRD", "M.RON"}
    assert series["M.USD"].codigo_ine == "USA" and series["M.USD"].nivel == "pais"
    assert series["M.GRD"].codigo_ine == "GRC"
    assert series["M.RON"].codigo_ine == "ROU"


def test_valor_sin_invertir_y_periodo() -> None:
    usd = next(s for s in ecb.parse_datos(FIXTURE.read_bytes(), "M") if s.cod == "M.USD")
    assert [d.periodo for d in usd.datos] == ["1999-M01", "2000-M12", "2026-M07", "2026-M08"]
    assert 0.8 < usd.datos[0].valor < 1.3  # dólares por euro, no euros por dólar
    assert usd.datos[-1].fecha.isoformat() == "2026-08-01"


def test_divisa_desconocida_se_descarta() -> None:
    csv_ = (b"KEY,FREQ,CURRENCY,TIME_PERIOD,OBS_VALUE,OBS_STATUS\n"
            b"x,M,XXX,2026-08,1.5,A\nx,M,USD,2026-08,1.1,A\n")
    assert [s.cod for s in ecb.parse_datos(csv_, "M")] == ["M.USD"]


def test_divisas_cubren_44_paises_distintos() -> None:
    assert len(ecb.DIVISA_PAIS) == 44 and len(set(ecb.DIVISA_PAIS.values())) == 44


def test_admitir_filtra_pais_fuera_de_world() -> None:
    src = EcbSource()
    series = ecb.parse_datos(FIXTURE.read_bytes(), "M")
    usd = next(s for s in series if s.cod == "M.USD")
    assert src.admitir(usd, _entry(), CTX).decision == "publicar"
    assert src.admitir(usd, _entry(), set()).decision == "filtrar"


def test_registrada() -> None:
    assert SOURCES["ecb_data_portal"].source_id == "ecb_data_portal"
