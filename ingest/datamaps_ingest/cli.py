"""CLI principal del ingest.

Uso:
    docker compose run --rm ingest python -m datamaps_ingest.cli ping
    db/bootstrap.sh   # BD nueva: baseline + migraciones + catálogo + geometrías
    docker compose run --rm ingest python -m datamaps_ingest.cli bootstrap  # geo+secciones+23J
    docker compose run --rm ingest python -m datamaps_ingest.cli ingest-geo
    docker compose run --rm ingest python -m datamaps_ingest.cli ingest-23j
    docker compose run --rm ingest python -m datamaps_ingest.cli catalog-validate
    docker compose run --rm ingest python -m datamaps_ingest.cli catalog-load
"""

from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path

import click
from tqdm import tqdm

from . import (
    asentamientos,
    catalog,
    colores_partido,
    congreso_es,
    destacadas,
    eje_cartografia,
    elecciones_catalogo,
    elecciones_load,
    entidad_clase,
    equivalencias,
    fechas_completar,
    indicadores,
    licencias_serie,
    load,
    meta_sync,
    niveles,
    observacion_validar,
    ops,
    pipeline,
    prerrequisitos,
    prompts,
    resincronizar,
    resoluciones,
    soberania,
    traducciones,
    vigilancia,
)
from . import worker as worker_mod
from .db import bitacora_connection, connection
from .net import PoliteSession
from .sources import asentamientos_mundo, esatlas, ign_nomenclator, ine_seccionado, mir

CACHE = Path("/app/_cache")

# Mapeo provincia INE → CCAA INE (lo necesitamos al insertar provincias).
PROVINCIA_A_CCAA: dict[str, str] = {
    # Andalucía (01)
    "04": "01", "11": "01", "14": "01", "18": "01",
    "21": "01", "23": "01", "29": "01", "41": "01",
    # Aragón (02)
    "22": "02", "44": "02", "50": "02",
    # Asturias (03)
    "33": "03",
    # Baleares (04)
    "07": "04",
    # Canarias (05)
    "35": "05", "38": "05",
    # Cantabria (06)
    "39": "06",
    # Castilla y León (07)
    "05": "07", "09": "07", "24": "07", "34": "07",
    "37": "07", "40": "07", "42": "07", "47": "07", "49": "07",
    # Castilla-La Mancha (08)
    "02": "08", "13": "08", "16": "08", "19": "08", "45": "08",
    # Cataluña (09)
    "08": "09", "17": "09", "25": "09", "43": "09",
    # Comunidad Valenciana (10)
    "03": "10", "12": "10", "46": "10",
    # Extremadura (11)
    "06": "11", "10": "11",
    # Galicia (12)
    "15": "12", "27": "12", "32": "12", "36": "12",
    # Madrid (13)
    "28": "13",
    # Murcia (14)
    "30": "14",
    # Navarra (15)
    "31": "15",
    # País Vasco (16)
    "01": "16", "20": "16", "48": "16",
    # La Rioja (17)
    "26": "17",
    # Ceuta (18)
    "51": "18",
    # Melilla (19)
    "52": "19",
}


@click.group()
def main() -> None:
    """DataMaps ingest — comandos ETL."""


@main.command()
def ping() -> None:
    """Comprobar conectividad con Postgres."""
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT version(), PostGIS_Version()")
        pg, postgis = cur.fetchone()
    click.echo(f"PostgreSQL: {pg.splitlines()[0]}")
    click.echo(f"PostGIS:    {postgis}")


@main.command("catalog-validate")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de fuentes. Por defecto usa catalogs/phase1_spain_sources.csv.",
)
def catalog_validate(catalog_path: Path | None) -> None:
    """Valida el catalogo CSV de fuentes Fase 1."""
    rows = catalog.load_source_catalog(catalog_path)
    # Sin clasificar no es un error del CSV (una candidata puede esperar), pero se
    # dice: esa fuente no podra activarse (CHECK de la 078) ni servirse (NULL cierra).
    for aviso in catalog.avisos_licencia(rows):
        click.echo(f"  ⚠ {aviso}")
    click.echo(f"✓ Catalogo valido: {len(rows)} fuentes")
    # Licencia por serie: toda serie de una fuente que republica a terceros (el
    # WDI) declara su publicador original, y cada origen su evidencia literal.
    errores = licencias_serie.validar(pipeline.load_series_catalog())
    if errores:
        for e in errores:
            click.echo(f"  ✗ {e}")
        raise click.ClickException(f"{len(errores)} error(es) en series_licencias.csv")
    click.echo(f"✓ Licencias por serie: {len(licencias_serie.load_series_licencias())} series "
               f"con origen, {len(licencias_serie.load_origenes())} origenes")
    # Calendario de vigilancia (146): fuente y método existentes, y con qué ejecutarlo.
    try:
        calendario = vigilancia.load_calendario()
    except vigilancia.CalendarioError as exc:
        raise click.ClickException(str(exc)) from exc
    errores = vigilancia.validar_calendario(
        calendario, {r.source_id for r in rows}, adaptadores=vigilancia.fuentes_vigilables()
    )
    if errores:
        for e in errores:
            click.echo(f"  ✗ {e}")
        raise click.ClickException(f"{len(errores)} error(es) en calendario_fuentes.csv")
    click.echo(f"✓ Calendario de vigilancia: {len(calendario)} fuentes")
    # Decisiones humanas de identidad (160): referencias estables, sin uuid.
    from . import hist_fuentes

    try:
        click.echo(f"✓ Identidad revisada: {len(hist_fuentes.identidad_revisada())} decisiones")
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    # Traducciones del catálogo (159): ámbitos, campos y hashes bien formados, sin duplicados.
    try:
        click.echo(f"✓ Traducciones: {len(traducciones.load_traducciones())} filas")
    except traducciones.CatalogoTraduccionError as exc:
        raise click.ClickException(f"catálogo de traducciones: {exc}") from exc
    # Expresiones destacadas (163): ids, órdenes y expresiones sin repetir, JSON bien formado.
    try:
        click.echo(f"✓ Expresiones destacadas: {len(destacadas.load_destacadas())} atajos")
    except destacadas.CatalogoDestacadasError as exc:
        raise click.ClickException(f"catálogo de expresiones destacadas: {exc}") from exc
    # Colores curados de partido (181): jurisdicción, sigla y #RRGGBB, sin repetir.
    try:
        click.echo(f"✓ Colores de partido: {len(colores_partido.load_colores())} curados")
    except colores_partido.CatalogoColoresError as exc:
        raise click.ClickException(f"catálogo de colores de partido: {exc}") from exc


@main.command("catalog-load")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de fuentes. Por defecto usa catalogs/phase1_spain_sources.csv.",
)
@ops.con_job("catalog-load")
def catalog_load(catalog_path: Path | None) -> None:
    """Carga/actualiza raw.raw_sources desde el catalogo CSV.

    No toca `ingestion_status`: ese es estado operativo y su dueño es la sección
    /ingesta de la app, no el catálogo CSV.
    """
    rows = catalog.load_source_catalog(catalog_path)
    with connection() as conn:
        n = catalog.upsert_raw_sources(conn, rows)
        # Despues de las fuentes: la evidencia cuelga de raw_sources por FK.
        ev = licencias_serie.cargar_evidencia(conn)
        conn.commit()
    click.echo(f"✓ Fuentes cargadas en raw.raw_sources: {n}")
    click.echo(f"✓ Evidencias de licencia por origen nuevas: {ev}")
    # El calendario de vigilancia cuelga de raw_sources por FK, así que va después, y en su
    # propia transacción: un CSV de calendario roto no debe impedir cargar las fuentes.
    with connection() as conn:
        try:
            cal, retiradas = vigilancia.cargar_calendario(conn)
        except vigilancia.CalendarioError as exc:
            raise click.ClickException(str(exc)) from exc
        conn.commit()
    click.echo(f"✓ Calendario de vigilancia: {cal} fuentes ({retiradas} retiradas)")


@main.command("sources-reconcile")
@ops.con_job("sources-reconcile")
def sources_reconcile() -> None:
    """Promueve a `active` toda fuente `candidate` con series publicadas.

    Solo promueve: nunca degrada `active`/`paused`/`retired` ni toca
    `descartada`. Es el mismo criterio que `run_ingest` aplica solo al
    terminar cada ingesta; este comando lo rehace a mano sobre todo el catalogo.
    """
    with connection() as conn:
        promovidas = catalog.reconciliar_estado_fuentes(conn)
        conn.commit()
    for source_id in promovidas:
        click.echo(f"  candidate → active  {source_id}")
    if promovidas:
        click.echo(f"✓ Estado de fuentes reconciliado: {len(promovidas)} promovidas")
    else:
        click.echo("✓ Estado de fuentes al día: 0 promovidas")


@main.command("hist-relaciones-load")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de relaciones. Por defecto catalogs/hist_relaciones.csv.",
)
@ops.con_job("hist-relaciones-load")
def hist_relaciones_load(catalog_path: Path | None) -> None:
    """Carga el catalogo editorial de relaciones entre agentes en `hist.relation`.

    Afirmacion editorial (sin fuente externa), una por nivel de confianza. Idempotente:
    relanzarlo no duplica, y una fila borrada del CSV se borra de la BD (solo las suyas).
    Los cargadores de Wikidata y OHM son scripts manuales aparte (red).
    """
    from . import relaciones_hist_db

    with connection() as conn:
        cuenta = relaciones_hist_db.carga_editorial(
            conn, catalog_path or relaciones_hist_db.CSV_RELACIONES)
        conn.commit()
    click.echo(
        f"✓ Relaciones editoriales: {cuenta.get('afirmadas', 0)} afirmadas, "
        f"{cuenta.get('nuevas', 0)} nuevas, {cuenta.get('purgadas', 0)} purgadas")


@main.command("traduccion-load")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de traducciones. Por defecto catalogs/traducciones_en.csv.",
)
@click.option("--idioma", type=click.Choice(traducciones.IDIOMAS), default="en", show_default=True,
              help="Idioma de las filas del CSV.")
@click.option("--dry-run", is_flag=True, default=False,
              help="Hace toda la carga y la deshace (ROLLBACK).")
def traduccion_load(catalog_path: Path | None, idioma: str, dry_run: bool) -> None:
    """Carga las traducciones del catálogo en meta.traduccion (159). Idempotente: upsert, y una
    fila que no cambia no se toca. No borra: lo que sobre sale como huérfana en la cobertura."""
    try:
        filas = traducciones.load_traducciones(catalog_path)
    except traducciones.CatalogoTraduccionError as exc:
        raise click.ClickException(f"catálogo de traducciones: {exc}") from exc
    with connection() as conn:
        try:
            c = traducciones.cargar(conn, filas, idioma)
        except traducciones.SinMigracionError as exc:
            raise click.ClickException(str(exc)) from exc
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
    click.echo(f"✓ Traducciones ({idioma}): {c['nuevas']} nuevas, {c['cambiadas']} cambiadas, "
               f"{c['iguales']} iguales")
    if dry_run:
        click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")


@main.command("soberania-load")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de soberanía y país actual. Por defecto catalogs/soberania.csv.",
)
@click.option("--dry-run", is_flag=True, default=False,
              help="Hace toda la carga y la deshace (ROLLBACK).")
def soberania_load(catalog_path: Path | None, dry_run: bool) -> None:
    """Carga la soberanía de hoy y el país actual (189) como aristas de geo.entidad_jerarquia.

    Tipos 'soberania' y 'pais_actual', fuente datamaps_editorial. Idempotente: deja exactamente
    las del CSV (añade las que faltan, quita las que sobran de esos dos tipos)."""
    try:
        filas = soberania.load_soberania(catalog_path)
    except soberania.CatalogoSoberaniaError as exc:
        raise click.ClickException(f"catálogo de soberanía: {exc}") from exc
    with connection() as conn:
        try:
            c = soberania.cargar(conn, filas)
        except soberania.SinMigracionError as exc:
            raise click.ClickException(str(exc)) from exc
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
    for tipo, n in c["por_tipo"].items():
        click.echo(f"  {tipo}: {n['filas']} filas, {n['resueltas']} resueltas, "
                   f"{n['aristas']} aristas")
    for t, e, cod, a, motivo in c["sin_resolver"]:
        click.echo(f"  sin resolver: {t} {e}:{cod} → {a} ({motivo})")
    click.echo(f"✓ Soberanía: {c['nuevas']} aristas nuevas, {c['borradas']} borradas, "
               f"{len(c['sin_resolver'])} filas sin resolver")
    if dry_run:
        click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")


@main.command("destacadas-load")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de expresiones destacadas. Por defecto catalogs/expresiones_destacadas.csv.",
)
@click.option("--dry-run", is_flag=True, default=False,
              help="Hace toda la carga y la deshace (ROLLBACK).")
@click.option("--permitir-vacio", is_flag=True, default=False,
              help="Acepta un CSV sin filas (borra todas las destacadas).")
@click.option("--permitir-borrado", is_flag=True, default=False,
              help="Acepta borrar más de la mitad de las destacadas que hay en la BD.")
def destacadas_load(catalog_path: Path | None, dry_run: bool, permitir_vacio: bool,
                    permitir_borrado: bool) -> None:
    """Carga las expresiones destacadas (atajos) en indicadores.expresion_destacada (163).
    El CSV manda: upsert por id, y lo que no esté en el CSV se borra. Idempotente. Un CSV
    vacío, o que borraría más de la mitad de lo que hay, falla sin tocar nada."""
    try:
        filas = destacadas.load_destacadas(catalog_path)
    except destacadas.CatalogoDestacadasError as exc:
        raise click.ClickException(f"catálogo de expresiones destacadas: {exc}") from exc
    with connection() as conn:
        try:
            c = destacadas.cargar(conn, filas, permitir_vacio=permitir_vacio,
                                  permitir_borrado=permitir_borrado)
        except (destacadas.SinMigracionError, destacadas.CargaPeligrosaError) as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
    click.echo(f"✓ Expresiones destacadas: {c['nuevas']} nuevas, {c['cambiadas']} cambiadas, "
               f"{c['iguales']} iguales, {c['borradas']} borradas")
    if dry_run:
        click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")


@main.command("colores-partido-load")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de colores curados. Por defecto catalogs/colores_partido.csv.",
)
@click.option("--dry-run", is_flag=True, default=False,
              help="Hace toda la carga y la deshace (ROLLBACK).")
@click.option("--permitir-vacio", is_flag=True, default=False,
              help="Acepta un CSV sin filas (borra todos los colores curados).")
@click.option("--permitir-borrado", is_flag=True, default=False,
              help="Acepta borrar más de la mitad de los colores curados que hay en la BD.")
def colores_partido_load(catalog_path: Path | None, dry_run: bool, permitir_vacio: bool,
                         permitir_borrado: bool) -> None:
    """Carga los colores curados de partido en elections.color_partido_curado (181). El CSV
    manda: upsert por (jurisdicción, sigla) y lo que no esté se borra. Idempotente. Nunca toca
    elections.partido.color_hex, y rechaza jurisdicciones que pintan el color de la BD tal cual."""
    try:
        filas = colores_partido.load_colores(catalog_path)
    except colores_partido.CatalogoColoresError as exc:
        raise click.ClickException(f"catálogo de colores de partido: {exc}") from exc
    with connection() as conn:
        try:
            c = colores_partido.cargar(conn, filas, permitir_vacio=permitir_vacio,
                                       permitir_borrado=permitir_borrado)
        except (colores_partido.SinMigracionError, colores_partido.CargaPeligrosaError) as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
    click.echo(f"✓ Colores de partido: {c['nuevas']} nuevos, {c['cambiadas']} cambiados, "
               f"{c['iguales']} iguales, {c['borradas']} borrados")
    if dry_run:
        click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")


@main.command("entidad-clase")
@click.option("--lote", type=click.IntRange(min=1), default=entidad_clase.LOTE,
              show_default=True, help="Ids de geo.entidad por lote (un COMMIT por lote).")
@click.option("--vacuum/--sin-vacuum", default=True, show_default=True,
              help="VACUUM de geo.entidad tras cada lote, para que la tabla no doble su tamaño.")
def entidad_clase_cmd(lote: int, vacuum: bool) -> None:
    """Rellena geo.entidad.clase (migración 168) por lotes y valida su FK y su CHECK.
    Va fuera de la migración para no retener el ACCESS EXCLUSIVE de geo.entidad: cada lote
    solo bloquea sus filas. Idempotente. Después, `VACUUM ANALYZE geo.entidad`."""
    with connection() as conn:
        try:
            c = entidad_clase.rellenar_clase(conn, lote=lote, vacuum=vacuum,
                                             progreso=click.echo)
        except entidad_clase.SinMigracionError as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
    click.echo(f"✓ Clase de entidad: {c['filas']} filas en {c['lotes']} lotes, "
               f"{c['validadas']} restricciones validadas")


@main.command("niveles-load")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de niveles. Por defecto catalogs/niveles_locales.csv.",
)
@click.option("--dry-run", is_flag=True, default=False,
              help="Hace toda la carga y la deshace (ROLLBACK).")
def niveles_load(catalog_path: Path | None, dry_run: bool) -> None:
    """Carga las etiquetas, el zoom y el nivel del dato de cada nivel por ámbito y cartografía
    en geo.nivel_local (169). Upsert; no borra. Idempotente. Un ámbito que aún no existe (sin
    el mundo cargado) se salta. El inglés, en traducciones_en.csv (ámbito nivel_local)."""
    try:
        filas = niveles.load_niveles(catalog_path)
    except niveles.CatalogoNivelesError as exc:
        raise click.ClickException(f"catálogo de niveles: {exc}") from exc
    with connection() as conn:
        try:
            c = niveles.cargar(conn, filas)
        except (niveles.SinMigracionError, niveles.CatalogoNivelesError) as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
        if dry_run:
            conn.rollback()
        else:
            conn.commit()
    click.echo(f"✓ Niveles: {c['nuevas']} nuevos, {c['cambiadas']} cambiados, "
               f"{c['iguales']} iguales, {c['sin_ambito']} sin ámbito en la BD")
    if dry_run:
        click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")


@main.command("niveles-refrescar")
@click.option("--cartografia", default=None,
              help="Solo esta cartografía (id de geo.cartografia). Por defecto, todas las que "
                   "declaran fuentes.")
def niveles_refrescar(cartografia: str | None) -> None:
    """Rehace geo.ubicacion_nivel y los recuentos de geo.nivel_local (169) con
    geo.refrescar_niveles, una cartografía por transacción (solo bloquea filas de esas dos
    tablas: la web sigue leyendo). Por diferencia: una segunda pasada no toca nada. Después
    de la primera, VACUUM ANALYZE geo.ubicacion_nivel."""
    with connection() as conn:
        try:
            r = niveles.refrescar(conn, cartografia, progreso=click.echo)
        except niveles.SinMigracionError as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
    click.echo(f"✓ Niveles refrescados: {len(r)} cartografías, "
               f"{sum(f['ubicaciones'] for f in r)} ubicaciones")


@main.command("equivalencias-calcular")
@click.option("--criterio", "criterios", multiple=True, type=click.Choice(equivalencias.CRITERIOS),
              help="Solo este criterio; se puede repetir. Por defecto, los dos.")
@click.option("--pais", default=None,
              help="Solo este país (token: iso_3166_1_alpha3:ESP, id:N). Por defecto, todos.")
@click.option("--umbral", type=click.FloatRange(min=0, max=1, min_open=True),
              default=equivalencias.UMBRAL, show_default=True,
              help="IoU mínimo del criterio iou.")
def equivalencias_calcular(criterios: tuple[str, ...], pais: str | None, umbral: float) -> None:
    """Calcula las candidatas de geo.entidad_equivalencia (171): mismo ISO 3166-2 con el punto en
    el polígono, e IoU >= umbral a la misma profundidad, un país por transacción (la web sigue
    leyendo). Después valida la FK y el CHECK de geo.entidad.canonica_id. Por diferencia; nunca
    acepta nada (aceptar: UPDATE geo.entidad_equivalencia SET aceptada = true)."""
    with connection() as conn:
        try:
            r = equivalencias.calcular(conn, criterios or equivalencias.CRITERIOS, pais=pais,
                                       umbral=umbral, progreso=click.echo)
            tabla = equivalencias.resumen(conn)
        except (equivalencias.SinMigracionError, ValueError) as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
    for criterio, iso3, total, aceptadas in tabla:
        click.echo(f"  {criterio:<11} {iso3 or '—':<4} {total:>6} candidatas, "
                   f"{aceptadas} aceptadas")
    fallidas = sum(f["fallidas"] for f in r)
    click.echo(f"✓ Equivalencias: {len(r)} cálculos, {sum(f['candidatas'] for f in r)} candidatas "
               f"(+{sum(f['altas'] for f in r)} −{sum(f['bajas'] for f in r)}), {fallidas} fallos "
               "de GEOS")


@main.command("equivalencias-aceptar")
@click.option("--pais", required=True,
              help="País cuyas candidatas se aceptan (token: iso_3166_1_alpha3:USA, id:N).")
@click.option("--criterio", type=click.Choice(equivalencias.CRITERIOS), default="iso_3166_2",
              show_default=True, help="Criterio de las candidatas que se aceptan.")
@click.option("--dry-run", is_flag=True, default=False,
              help="Hace todo y lo deshace (ROLLBACK).")
def equivalencias_aceptar(pais: str, criterio: str, dry_run: bool) -> None:
    """Acepta las candidatas de geo.entidad_equivalencia (171) de un criterio con un lado en un
    país: la decisión del usuario. De cada entidad, la de mayor medida, si aún no tiene una
    aceptada; el trigger pone geo.entidad.canonica_id y rechaza cadenas. Tras la 171 y
    equivalencias-calcular: --pais iso_3166_1_alpha3:USA --criterio iso_3166_2 (la del plan)."""
    with connection() as conn:
        try:
            n = equivalencias.aceptar(conn, criterio, pais, confirmar=not dry_run)
        except (equivalencias.SinMigracionError, ValueError) as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
        if dry_run:
            conn.rollback()
    click.echo(f"✓ Equivalencias aceptadas: {n} ({criterio}, {pais})")
    if dry_run:
        click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")


@main.command("observacion-validar")
@click.option("--intentos", type=click.IntRange(min=1), default=observacion_validar.INTENTOS,
              show_default=True,
              help="Intentos (NOWAIT, cada 0,1 s) del ACCESS EXCLUSIVE del SET NOT NULL.")
def observacion_validar_cmd(intentos: int) -> None:
    """Cierra la migración 172 en una BD con datos: valida las FK de nivel de
    indicadores.observacion y fuente_serie y el CHECK de entidad_id (sin bloquear lecturas ni
    escrituras) y deja entidad_id NOT NULL sin recorrer la tabla (milisegundos de ACCESS
    EXCLUSIVE). Idempotente; no escribe filas (sin VACUUM después)."""
    with connection() as conn:
        try:
            r = observacion_validar.validar(conn, intentos=intentos, progreso=click.echo)
        except (observacion_validar.SinMigracionError,
                observacion_validar.TablaOcupadaError) as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
    click.echo(f"✓ Observaciones: {len(r['validadas'])} restricciones validadas, entidad_id "
               + ("NOT NULL" if r["not_null"] else "ya era NOT NULL"))


@main.command("fechas-completar")
@click.option("--lote", type=click.IntRange(min=1), default=fechas_completar.LOTE,
              show_default=True, help="Filas por lote (un COMMIT por lote).")
@click.option("--desde-id", type=click.IntRange(min=1), default=None,
              help="Empezar por este id de observacion (para reanudar: el que dio el último "
                   "lote). Por defecto, el primero.")
@click.option("--dry-run", is_flag=True, default=False,
              help="No escribe: cuenta por lotes lo que rellenaría y lo que no sabe convertir.")
def fechas_completar_cmd(lote: int, desde_id: int | None, dry_run: bool) -> None:
    """Rellena indicadores.observacion.fecha donde es NULL con el primer día de su periodo
    (indicadores.fecha_de_periodo, migración 176), por lotes de ids y un COMMIT por lote, sin
    bloquear lecturas. Idempotente y reanudable (--desde-id). Al final cuenta las nulas que
    quedan en toda la tabla (tienen que ser 0 para la 177) y lista las etiquetas que no sabe
    convertir; si queda alguna, sale con error. Después, VACUUM (ANALYZE) de la tabla."""
    with connection() as conn:
        try:
            r = fechas_completar.completar(conn, lote=lote, desde_id=desde_id,
                                           simulacro=dry_run, progreso=click.echo)
        except (fechas_completar.SinMigracionError, fechas_completar.TablaOcupadaError) as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
    lote_max = max(r.segundos_por_lote, default=0.0)
    if dry_run:
        click.echo(f"SIMULACRO: se rellenarían {r.convertibles} fechas en {r.lotes} lotes "
                   f"({r.segundos} s; el lote más lento {lote_max} s). Nada se ha escrito.")
    else:
        click.echo(f"✓ {r.rellenadas} fechas rellenadas en {r.lotes} lotes ({r.segundos} s; el "
                   f"lote más lento {lote_max} s).")
    if r.sin_convertir:
        click.echo("Etiquetas que fecha_de_periodo no sabe convertir (filas): " + ", ".join(
            f"{p!r} ({n})" for p, n in r.sin_convertir.most_common(50)))
    click.echo(f"Observaciones con fecha NULL en toda la tabla: {r.quedan}")
    if r.quedan and not dry_run:
        raise click.ClickException(
            "quedan observaciones sin fecha: " + ", ".join(
                f"{p!r} ({n})" for p, n in r.quedan_por_etiqueta.most_common(50))
            + ". La 177 no se puede aplicar hasta que sean 0.")
    if not dry_run and r.rellenadas:
        click.echo("Siguiente: VACUUM (ANALYZE) indicadores.observacion (cada fila rellenada "
                   "deja una versión muerta).")


@main.command("resoluciones-refrescar")
@click.option("--fuente", "fuentes", multiple=True,
              help="Solo esta fuente (fuente_id de geo.entidad_frontera); se puede repetir. Por "
                   "defecto, las de las cartografías sin fecha (geo.fuentes_resoluciones()).")
@click.option("--lote-puntos", type=click.IntRange(min=1), default=resoluciones.LOTE_PUNTOS,
              show_default=True, help="Puntos crudos por lote (un COMMIT por lote).")
@click.option("--rehacer", is_flag=True, default=False,
              help="Recalcula también lo ya calculado (tras cambiar geo.resolucion).")
@click.option("--geos-con-fallo", is_flag=True, default=False,
              help="Rellena aunque la GEOS del servidor sea 3.12.0-3.12.2 (tumba backends al "
                   "simplificar). Solo contra una BD desechable.")
def resoluciones_refrescar(fuentes: tuple[str, ...], lote_puntos: int, rehacer: bool,
                           geos_con_fallo: bool) -> None:
    """Llena geo.frontera_resolucion (170): la geometría de cada frontera poligonal simplificada a
    las tolerancias de geo.resolucion, por lotes con COMMIT (la web sigue leyendo
    geo.entidad_frontera). Por diferencia: una segunda pasada solo calcula fronteras nuevas.
    Un backend nuevo por lote; si el servidor cae (GEOS 3.12.0-3.12.2, ver resoluciones.py),
    para sin reintentar. Después de la primera, VACUUM ANALYZE geo.frontera_resolucion."""
    with connection() as conn:
        try:
            r = resoluciones.refrescar(conn, fuentes or None, lote_puntos=lote_puntos,
                                       rehacer=rehacer, conectar=connection,
                                       permitir_geos_con_fallo=geos_con_fallo,
                                       progreso=click.echo)
        except resoluciones.SinMigracionError as exc:
            conn.rollback()
            raise click.ClickException(str(exc)) from exc
        except (resoluciones.ServidorCaidoError, resoluciones.EnMarchaError,
                resoluciones.GeosConFalloError) as exc:
            raise click.ClickException(str(exc)) from exc
    fallidas = sum(len(f["fallidas"]) for f in r)
    click.echo(f"✓ Resoluciones: {len(r)} fuentes, {sum(f['fronteras'] for f in r)} fronteras, "
               f"{sum(f['filas'] for f in r)} filas, {fallidas} fallidas")
    if fallidas:
        raise click.ClickException(f"{fallidas} fronteras sin simplificar: quedan pendientes")


@main.command("eje-cartografia-refresh")
@ops.con_job("eje-cartografia-refresh")
def eje_cartografia_refresh() -> None:
    """Repuebla geo.eje_cartografia (187): los años de cada cartografía con fecha.

    Unos segundos; la primera vez en bloque, después concurrente (no bloquea a quien lee).
    Los hist-*-sync lo llaman al terminar."""
    with connection() as conn:
        anios = eje_cartografia.refrescar(conn, progreso=click.echo)
    if anios is None:
        raise click.ClickException("la BD no tiene geo.eje_cartografia (migración 187)")
    click.echo(f"✓ Eje de cartografías: {sum(anios.values())} filas en {len(anios)} cartografías")


@main.command("divisiones-resincronizar")
@click.option("--dry-run", is_flag=True, default=False,
              help="Solo cuenta las divisiones desfasadas, por fuente, país y nivel (lectura).")
@click.option("--fuente", default=None,
              help="Resincronizar esta fuente de world.admin_area aunque no haya desfase (tras "
                   "un empuje con divisiones nuevas). Con --iso3 y --nivel acota la tanda.")
@click.option("--iso3", default=None, help="Solo este país (ISO 3166-1 alfa-3); con --fuente.")
@click.option("--nivel", type=click.IntRange(min=1, max=5), default=None,
              help="Solo este nivel (1-5); con --fuente.")
def divisiones_resincronizar(dry_run: bool, fuente: str | None, iso3: str | None,
                             nivel: int | None) -> None:
    """Tras un empuje de worldgeo que cambia padres: cuenta las divisiones de world.admin_area
    cuya posición en los niveles (geo.ubicacion_nivel) no cuelga de su padre, y encadena
    geo.sincronizar_admin_area (por fuente, país y nivel desfasados; un COMMIT por tanda),
    niveles-refrescar de las cartografías de esas fuentes y resoluciones-refrescar de esas
    fuentes. Idempotente: sin desfase no hace nada. Al final vuelve a contar (tiene que dar 0)."""
    if (iso3 or nivel) and not fuente:
        raise click.UsageError("--iso3 y --nivel van con --fuente")
    with connection() as conn:
        if dry_run:
            conn.read_only = True
        try:
            tandas = resincronizar.desfasadas(conn)
        except resincronizar.SinMigracionError as exc:
            raise click.ClickException(str(exc)) from exc
        finally:
            conn.rollback()
        click.echo(f"Divisiones desfasadas: {sum(t.desfasadas for t in tandas)} en "
                   f"{len(tandas)} tandas (fuente, país, nivel)")
        for t in tandas:
            click.echo(f"  {t}: {t.desfasadas}")
        if dry_run:
            click.echo("SIMULACRO: nada se ha escrito.")
            return
        if fuente:
            tandas = [resincronizar.Tanda(fuente, iso3.upper() if iso3 else None, nivel)]
        if not tandas:
            click.echo("✓ Nada que resincronizar.")
            return

        r = resincronizar.sincronizar(conn, tandas, progreso=click.echo)
        click.echo(f"✓ sincronizar_admin_area: {len(r)} tandas, "
                   f"{sum(f['divisiones'] for f in r)} divisiones, "
                   f"{sum(f['aristas'] for f in r)} aristas nuevas")
        fuentes = sorted({t.fuente for t in tandas if t.fuente})
        cartografias = resincronizar.cartografias_de(conn, fuentes)
        conn.rollback()
        for c in cartografias:
            niveles.refrescar(conn, c, progreso=click.echo)
        try:
            res = resoluciones.refrescar(conn, fuentes, conectar=connection, progreso=click.echo)
        except (resoluciones.SinMigracionError, resoluciones.ServidorCaidoError,
                resoluciones.EnMarchaError, resoluciones.GeosConFalloError) as exc:
            conn.rollback()
            raise click.ClickException(
                f"resoluciones: {exc}. Lo anterior está confirmado: relanza "
                "resoluciones-refrescar") from exc
        fallidas = sum(len(f["fallidas"]) for f in res)
        click.echo(f"✓ Resoluciones: {sum(f['fronteras'] for f in res)} fronteras, "
                   f"{fallidas} fallidas")
        quedan = sum(t.desfasadas for t in resincronizar.desfasadas(conn))
        conn.rollback()
    click.echo(f"Divisiones desfasadas al acabar: {quedan}")
    click.echo("Siguiente: catalogo-refrescar (la cobertura por ámbito lee los niveles).")
    if quedan or fallidas:
        raise click.ClickException(f"quedan {quedan} divisiones desfasadas y {fallidas} "
                                   "fronteras sin simplificar")


@main.command("traduccion-cobertura")
@click.option("--idioma", type=click.Choice(traducciones.IDIOMAS), default="en", show_default=True,
              help="Idioma que se comprueba.")
@click.option("--ambito", type=click.Choice(sorted(traducciones.ORIGENES)), default=None,
              help="Limitar a un ámbito.")
@click.option("--detalle", is_flag=True, default=False,
              help="Lista cada texto que falta u obsoleto, con su español y su md5.")
@click.option("--estricto", is_flag=True, default=False,
              help="Sale con 1 si falta algo o hay algo obsoleto.")
def traduccion_cobertura(idioma: str, ambito: str | None, detalle: bool, estricto: bool) -> None:
    """Qué textos del catálogo no tienen traducción (falta) o la tienen de un español que ya
    cambió (obsoleta), por ámbito. Solo lee. Las huérfanas (fila sin texto de origen) se cuentan,
    pero no hacen fallar `--estricto`: la web nunca las pide."""
    with connection() as conn:
        try:
            informe = traducciones.cobertura(conn, idioma)
        except traducciones.SinMigracionError as exc:
            raise click.ClickException(str(exc)) from exc
    if ambito:
        informe = {ambito: informe[ambito]}

    click.echo(f"{'ámbito':<20}{'textos':>8}{'al día':>8}{'faltan':>8}"
               f"{'obsoletas':>11}{'huérfanas':>11}")
    for a, c in sorted(informe.items()):
        click.echo(f"{a:<20}{c.total:>8}{c.al_dia:>8}{len(c.faltan):>8}"
                   f"{len(c.obsoletas):>11}{len(c.huerfanas):>11}")
    pendientes = sum(len(c.faltan) + len(c.obsoletas) for c in informe.values())
    total = sum(c.total for c in informe.values())
    al_dia = sum(c.al_dia for c in informe.values())
    click.echo(f"{'TOTAL':<20}{total:>8}{al_dia:>8}"
               f"{sum(len(c.faltan) for c in informe.values()):>8}"
               f"{sum(len(c.obsoletas) for c in informe.values()):>11}"
               f"{sum(len(c.huerfanas) for c in informe.values()):>11}")

    if detalle:
        for a, c in sorted(informe.items()):
            for etiqueta, filas in (("FALTA", c.faltan), ("OBSOLETA", c.obsoletas)):
                for clave, campo, espanol in filas:
                    click.echo(f"{etiqueta}\t{a}\t{clave}\t{campo}\t"
                               f"{traducciones.hash_origen(espanol)}\t{espanol}")
            for clave, campo in c.huerfanas:
                click.echo(f"HUÉRFANA\t{a}\t{clave}\t{campo}")

    if estricto and pendientes:
        raise SystemExit(1)


@main.command("hist-lindes-load")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de lindes editoriales. Por defecto catalogs/hist_lindes_editoriales.csv "
    "(las GeoJSON, en hist_lindes/ junto al CSV).",
)
@click.option("--dry-run", is_flag=True, default=False,
              help="Hace toda la carga y la deshace (ROLLBACK).")
@ops.con_job("hist-lindes-load")
def hist_lindes_load(catalog_path: Path | None, dry_run: bool) -> None:
    """Carga las lindes editoriales (correcciones propias de fronteras de OHM) en
    hist.territory_shape con src_ref editorial:<clave>, que prevalecen sobre las de OHM en
    hist.v_shape. Idempotente. Lanzar hist-reparto despues. Ver docs/ingesta-ohm.md."""
    from . import hist_lindes

    with connection() as conn:
        try:
            c, est = hist_lindes.carga(conn, catalog_path or hist_lindes.CSV_LINDES,
                                       dry_run=dry_run, progreso=click.echo)
        except hist_lindes.SinMigracionError as exc:
            raise click.ClickException(str(exc)) from exc
        except ValueError as exc:
            raise click.ClickException(f"catalogo de lindes: {exc}") from exc
    click.echo("✓ Lindes editoriales: " + ", ".join(f"{k}={v}" for k, v in sorted(c.items())))
    for a in est.avisos():
        click.echo(f"   AVISO {a}")
    if dry_run:
        click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")


@main.command("hist-gobiernos-load")
@click.option(
    "--path",
    "catalog_path",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="CSV de gobiernos. Por defecto catalogs/hist_gobiernos.csv.",
)
@ops.con_job("hist-gobiernos-load")
def hist_gobiernos_load(catalog_path: Path | None) -> None:
    """Carga los catalogos editoriales de gobiernos (151-153).

    `hist_gobiernos.csv` (mandatos, afiliaciones y posiciones editoriales, que prevalecen sobre
    Wikidata) y el casamiento de `hist_partidos.csv` (hist.party -> elections.partido).
    Idempotente: relanzarlo no duplica, y una fila borrada del CSV se borra de la BD (solo las
    suyas). El cargador de Wikidata es un script manual aparte (red).
    """
    from . import gobiernos, gobiernos_db

    with connection() as conn:
        cuenta = gobiernos_db.carga_editorial(conn, catalog_path or gobiernos.CSV_GOBIERNOS)
        conn.commit()
    click.echo(
        f"✓ Gobiernos editoriales: {cuenta.get('afirmadas', 0)} afirmadas, "
        f"{cuenta.get('nuevas', 0)} nuevas, {cuenta.get('purgadas', 0)} purgadas · "
        f"partidos casados {cuenta.get('casados', 0)} "
        f"(sin hist.party {cuenta.get('casamiento_sin_partido_hist', 0)}, "
        f"sin elections.partido {cuenta.get('casamiento_sin_partido_electoral', 0)})")


@main.command("hist-ohm-sync")
@click.option("--archivo", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              default=None, help="Instantánea ya descargada (.ndjson.gz de sources.ohm_fronteras).")
@click.option("--guardar", type=click.Path(dir_okay=False, path_type=Path), default=None,
              help="Además de usarla, deja la instantánea descargada en este fichero.")
@click.option("--dry-run", is_flag=True, default=False,
              help="Hace toda la sincronización y la deshace (ROLLBACK). No registra la descarga.")
@click.option("--sin-cobertura", is_flag=True, default=False,
              help="No recalcula hist.cobertura_anual al terminar (unos 30 min).")
@click.option("--sin-wikidata", is_flag=True, default=False,
              help="No consulta Wikidata (ISO 3166 y clase P31). Para pruebas sin red.")
@ops.con_job("hist-ohm-sync")
def hist_ohm_sync(archivo: Path | None, guardar: Path | None, dry_run: bool,
                  sin_cobertura: bool, sin_wikidata: bool) -> None:
    """Sincroniza las fronteras históricas de OpenHistoricalMap con hist.* y el modelo de
    entidades: descarga reproducible, ensamblado, agrupación de versiones, enlace con los
    países actuales y cobertura. Idempotente. Ver docs/ingesta-ohm.md."""
    from . import hist_ohm
    from .sources import ohm_fronteras

    if archivo is not None:
        crudo = archivo.read_bytes()
    else:
        click.echo("→ OpenHistoricalMap: descargando …")
        crudo = ohm_fronteras.descargar(PoliteSession(timeout=1200, min_interval=2.0),
                                        progreso=click.echo)
    if guardar is not None:
        guardar.write_bytes(crudo)
    ins = ohm_fronteras.leer(crudo)
    click.echo(f"   {len(ins.relaciones)} relaciones, {len(ins.ways)} ways, "
               f"base {ins.meta.get('timestamp_osm_base')}")
    with connection() as conn:
        if not dry_run:
            _snap, sha256, es_nuevo = pipeline.registrar_descarga(
                conn, hist_ohm.SOURCE_ID, ohm_fronteras.URL_OVERPASS_OHM, crudo, "application/gzip",
                cache_dir=CACHE, blob_subdir=hist_ohm.SOURCE_ID, extension="ndjson.gz",
                agent_name="hist-ohm-sync", http_status=None if archivo else 200)
            conn.commit()
            click.echo(f"   {len(crudo)} bytes · sha256 {sha256}"
                       f"{'' if es_nuevo else ' (snapshot ya registrado)'}")
        try:
            inf = hist_ohm.sincroniza(conn, ins, dry_run=dry_run, wikidata=not sin_wikidata,
                                      progreso=click.echo)
        except (hist_ohm.SinMigracionError, hist_ohm.InterpretacionAjenaError) as exc:
            raise click.ClickException(str(exc)) from exc
        hist_ohm.imprime_informe(inf)
        if dry_run:
            click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")
        else:
            if not sin_cobertura:
                hist_ohm.refresca_cobertura(conn, progreso=click.echo)
            # El eje de años de la cartografía (187) sale de las lindes y de la cobertura.
            eje_cartografia.refrescar(conn, progreso=click.echo)
    if inf.errores:
        raise click.ClickException(f"{len(inf.errores)} errores (ver arriba); el resto se cargó")


def _comando_hist_fuente(nombre: str, source_id: str, ayuda: str) -> None:
    """Un comando por fuente de fronteras con interpretación propia (160). Ver hist_fuentes."""

    @main.command(nombre, help=ayuda)
    @click.option("--archivo", type=click.Path(exists=True, dir_okay=False, path_type=Path),
                  default=None,
                  help="Fichero ya descargado. Se verifica contra el sha256 fijado igual que "
                       "una descarga.")
    @click.option("--archivo-extra", "extra", multiple=True,
                  type=click.Path(exists=True, dir_okay=False, path_type=Path),
                  help="Otros ficheros de la captura, si la fuente los usa.")
    @click.option("--guardar", type=click.Path(dir_okay=False, path_type=Path), default=None,
                  help="Además de usarla, deja la captura en este fichero.")
    @click.option("--dry-run", is_flag=True, default=False,
                  help="Hace toda la carga y la deshace (ROLLBACK). No registra la descarga.")
    # Solo desde la terminal: el worker no lo expone (worker.COMANDOS), para que quitar el freno
    # sea siempre una decisión de alguien que está mirando.
    @click.option("--permitir-borrado", is_flag=True, default=False,
                  help="Confirma la carga aunque el lote venga vacío o se borre o se rechace más "
                       "de lo admisible (hist_fuentes.UMBRAL_BORRADO y UMBRAL_RECHAZO).")
    @ops.con_job(nombre)
    def _sync(archivo: Path | None, extra: tuple[Path, ...], guardar: Path | None,
              dry_run: bool, permitir_borrado: bool) -> None:
        from . import hist_fuentes

        sesion = PoliteSession(timeout=1200, min_interval=1.0)
        with connection() as conn:
            try:
                c = hist_fuentes.ejecuta(source_id, conn, sesion, archivo=archivo, extra=extra,
                                         guardar=guardar, dry_run=dry_run, cache_dir=CACHE,
                                         progreso=click.echo, permitir_borrado=permitir_borrado)
            except hist_fuentes.FrenoDeSeguridad as exc:
                if exc.contadores:
                    click.echo(f"  {hist_fuentes.resumen(exc.contadores)}")
                raise click.ClickException(f"freno de seguridad: {exc}") from exc
            except (hist_fuentes.SinMigracionError, hist_fuentes.VersionNoFijada,
                    hist_fuentes.InterpretacionAjenaError, ValueError) as exc:
                raise click.ClickException(str(exc)) from exc
            if not dry_run:
                # El eje de años de la cartografía de esta interpretación (187).
                eje_cartografia.refrescar(conn, progreso=click.echo)
        click.echo(f"✓ {nombre}: {hist_fuentes.resumen(c)}")
        if dry_run:
            click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")
        # Como hist-ohm-sync: lo demás se cargó, pero quien lanzó esto tiene que enterarse.
        if c["lindes_rechazadas_bd"]:
            raise click.ClickException(
                f"{c['lindes_rechazadas_bd']} lindes rechazadas por la BD (ver hist.fuente_informe)"
                + ("" if dry_run else "; el resto se cargó"))


@main.command("hist-fuentes-reconcilia")
@click.option("--dry-run", is_flag=True, default=False,
              help="Hace todo y lo deshace (ROLLBACK).")
@ops.con_job("hist-fuentes-reconcilia")
def hist_fuentes_reconcilia(dry_run: bool) -> None:
    """Abre en staging las contradicciones de identidad entre fuentes de fronteras. No cambia
    ninguna equivalencia ni el mapa. Después de cargar las fuentes; idempotente."""
    from . import hist_fuentes

    with connection() as conn:
        c = hist_fuentes.reconcilia(conn, dry_run=dry_run, progreso=click.echo)
    click.echo(f"✓ hist-fuentes-reconcilia: {hist_fuentes.resumen(c)}")
    if dry_run:
        click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")


_comando_hist_fuente(
    "hist-cliopatria-sync", "cliopatria",
    "Carga Cliopatria (CC BY 4.0) en su propia interpretación, desde el release fijado. "
    "No cambia el mapa por defecto. Idempotente. Ver docs/ingesta-cliopatria.md.")
_comando_hist_fuente(
    "hist-cshapes-sync", "cshapes_2_0",
    "Carga CShapes 2.0 (CC BY-NC-SA 4.0, aislada) en su propia interpretación, desde el "
    "fichero fijado por sha256. Idempotente. Ver docs/ingesta-cshapes.md.")
_comando_hist_fuente(
    "hist-hbm-sync", "historical_basemaps",
    "Carga las instantáneas de Historical Basemaps (GPL-3.0, no comercial, aislada) en su "
    "propia interpretación, desde el commit fijado. Idempotente. "
    "Ver docs/ingesta-historical-basemaps.md.")
_comando_hist_fuente(
    "hist-chronoatlas-sync", "chronoatlas",
    "Carga los eventos y las fuentes propios de ChronoAtlas (CC0) y publica sus cruces de "
    "identidad en staging. Idempotente. Ver docs/ingesta-chronoatlas.md.")


@main.command("hist-reparto")
@click.option("--dataset", default="ggdc_mpd", show_default=True,
              help="Dataset de origen (indicadores.dataset_version.dataset).")
@click.option("--dry-run", is_flag=True, default=False,
              help="Mide, calcula y escribe todo y lo deshace (ROLLBACK).")
@click.option("--sin-areas", is_flag=True, default=False,
              help="No mide lindes nuevas: reparte con las areas ya medidas.")
@click.option("--rehacer-areas", is_flag=True, default=False,
              help="Borra y vuelve a medir TODAS las lindes y solapes (horas).")
@click.option("--metodo", type=click.Choice(["todos", "area", "proxy"]), default="todos",
              show_default=True,
              help="area: solo areas, pesos por area y series de area. proxy: parte de los "
                   "pesos de area ya escritos y recalcula los pesos proxy y sus series.")
@ops.con_job("hist-reparto")
def hist_reparto(dataset: str, dry_run: bool, sin_areas: bool, rehacer_areas: bool,
                 metodo: str) -> None:
    """Reparte las series por pais actual de un dataset a las polities historicas (por area
    y, si la fila lo declara, por proxy): mide las lindes nuevas, calcula los pesos por año
    y escribe las series `referencia=epoca` (calculo repartido), con el per capita como
    cociente. Lanzar despues de hist-ohm-sync. Ver docs/ingesta-maddison.md."""
    from . import hist_reparto as hr

    if sin_areas and rehacer_areas:
        raise click.UsageError("--sin-areas y --rehacer-areas se excluyen")
    with connection() as conn:
        try:
            inf = hr.repartir(conn, dataset, dry_run=dry_run, sin_areas=sin_areas,
                              rehacer_areas=rehacer_areas, metodo=metodo, progreso=click.echo)
        except (hr.SinMigracionError, hr.RepartoError) as exc:
            raise click.ClickException(str(exc)) from exc
        hr.imprime_informe(inf)
        if dry_run:
            click.echo("SIMULACRO: nada se ha confirmado (ROLLBACK).")
    if inf.errores:
        raise click.ClickException(f"{len(inf.errores)} errores (ver arriba); el resto se cargó")


@main.command("ingest-geo")
@click.option("--desde-dir", "desde_dir", default=None,
              type=click.Path(exists=True, file_okay=False, path_type=Path),
              help="Directorio con los tres TopoJSON de es-atlas: carga sin red. "
                   "CI usa ingest/tests/fixtures/esatlas.")
@ops.con_job("ingest-geo")
def ingest_geo(desde_dir: Path | None = None) -> None:
    """Descarga y carga geometrías CCAA + provincias + municipios desde es-atlas."""
    with connection() as conn:
        prerrequisitos.comprobar(conn)
        origen = f"de {desde_dir}" if desde_dir else f"desde es-atlas {esatlas.ESATLAS_VERSION}"
        click.echo(f"→ Leyendo CCAA, provincias y municipios {origen} …")
        ccaa = esatlas.fetch_ccaa(CACHE / "esatlas", desde_dir)
        provs = esatlas.fetch_provincias(CACHE / "esatlas", desde_dir)
        munis = esatlas.fetch_municipios(CACHE / "esatlas", desde_dir)
        click.echo(f"   {len(ccaa)} CCAA, {len(provs)} provincias, {len(munis)} municipios")

        n_ca = load.upsert_ccaa(conn, ccaa)
        n_pr = load.upsert_provincias(conn, provs, PROVINCIA_A_CCAA)
        n_mu = load.upsert_municipios(conn, tqdm(munis, desc="municipios", unit="m"))
        conn.commit()
    click.echo(f"✓ Insertados: CCAA={n_ca}, provincias={n_pr}, municipios={n_mu}")


@main.command("ingest-seccionado")
@click.option("--anio", default=2023, type=int, help="Vintage del seccionado INE (año).")
@click.option("--url", default=None, help="URL alternativa del zip del seccionado.")
@ops.con_job("ingest-seccionado")
def ingest_seccionado(anio: int, url: str | None) -> None:
    """Descarga y carga la geometría de secciones censales (INE) en geo.seccion_censal."""
    with connection() as conn:
        prerrequisitos.comprobar(conn)
        click.echo(f"→ Descargando seccionado censal INE {anio} (≈65 MB) …")
        feats = ine_seccionado.fetch_secciones(CACHE / "seccionado", anio=anio, url=url)
        click.echo(f"   {len(feats)} secciones leídas (reproyectadas a 4326)")
        n = load.upsert_secciones(conn, tqdm(feats, desc="secciones", unit="s"))
        conn.commit()
    click.echo(f"✓ Insertadas/actualizadas {n}/{len(feats)} secciones "
               f"({len(feats) - n} sin municipio en geo.municipio)")


@main.command("ingest-nomenclator")
@click.option(
    "--zip", "zip_local",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="BD_Municipios-Entidades.zip ya descargado (ruta dentro del contenedor). "
         "Sin esto, se intenta bajar del Centro de Descargas del CNIG.",
)
@ops.con_job("ingest-nomenclator")
def ingest_nomenclator(zip_local: Path | None) -> None:
    """Carga el Nomenclátor del IGN: entidades de población, y población y capital
    de cada municipio. Deja los asentamientos sincronizados en el modelo único.

    No es una serie de indicadores y no toca los nombres de `geo.municipio`.
    """
    fuente = ign_nomenclator.SOURCE_ID
    with connection() as conn:
        # El gate de licencia, antes de bajar ni escribir nada.
        pipeline.read_source_license(conn, fuente)

        if zip_local is not None:
            click.echo(f"→ Usando el ZIP local {zip_local} …")
            contenido = zip_local.read_bytes()
            if not ign_nomenclator.es_zip(contenido):
                raise click.ClickException(f"{zip_local} no es un ZIP")
            zip_path, http_status, cabeceras = zip_local, None, {"origen": "descarga manual"}
        else:
            click.echo("→ Descargando el Nomenclátor (NGMEP) del CNIG (≈10 MB) …")
            try:
                zip_path, resp = ign_nomenclator.descargar(
                    CACHE / "ign_nomenclator", PoliteSession()
                )
            except ign_nomenclator.DescargaNoAutorizadaError as exc:
                raise click.ClickException(str(exc)) from exc
            contenido, http_status, cabeceras = resp.content, resp.status, resp.headers

        # La captura es un hecho del raw lake: se confirma antes de parsear, igual
        # que en `run_ingest`, para que un parser roto no se lleve la evidencia.
        _snap, sha256, es_nuevo = pipeline.registrar_descarga(
            conn, fuente, ign_nomenclator.URL_DESCARGA, contenido, "application/zip",
            cache_dir=CACHE, blob_subdir="ign_nomenclator", extension="zip",
            agent_name=ign_nomenclator.AGENT_NAME,
            http_status=http_status, headers=cabeceras,
        )
        conn.commit()
        vintage = ign_nomenclator.vintage(zip_path)
        click.echo(f"   vintage {vintage} · {len(contenido)} bytes · sha256 {sha256}"
                   f"{'' if es_nuevo else ' (snapshot ya registrado)'}")

        entidades = ign_nomenclator.leer_entidades(zip_path)
        municipios = ign_nomenclator.leer_municipios(zip_path)
        click.echo(f"   {len(entidades)} entidades y {len(municipios)} municipios leídos")
        por_tipo: dict[str, int] = defaultdict(int)
        for e in entidades:
            por_tipo[e.tipo] += 1
        for tipo, n in sorted(por_tipo.items(), key=lambda kv: -kv[1]):
            click.echo(f"     {n:>7}  {tipo}")

        # Una sola transacción: entidades, municipios (la capital apunta a una
        # entidad) y el modelo único. O entra todo o no entra nada.
        carga = load.upsert_entidades_poblacion(conn, entidades)
        casados, sin_capital = load.upsert_poblacion_y_capital_municipio(conn, municipios)
        modelo = load.sincronizar_asentamientos(conn)
        conn.commit()
        # Fuera de la transacción de carga: si el refresco falla, los datos ya están.
        dibujables = load.refrescar_mapa_asentamientos(conn)
        conn.commit()

    click.echo(f"✓ Entidades: {carga.cargadas} cargadas ({carga.escritas} nuevas o cambiadas), "
               f"{carga.descartadas} descartadas")
    if carga.sin_coordenadas:
        click.echo(f"  ⚠ {carga.sin_coordenadas} sin coordenadas en la fuente")
    if carga.sin_municipio:
        # Descarte esperado, no error: se dice cuáles para poder investigarlo.
        detalle = ", ".join(f"{cod} ({n})" for cod, n in carga.sin_municipio.items())
        click.echo(f"  ⚠ {sum(carga.sin_municipio.values())} entidades de "
                   f"{len(carga.sin_municipio)} municipios que no están en geo.municipio: "
                   f"{detalle}")
    click.echo(f"✓ Municipios con población y capital: {casados}/{len(municipios)}"
               + (f" ({sin_capital} sin capital resuelta)" if sin_capital else ""))
    click.echo("✓ Modelo único (asentamientos): "
               + ", ".join(f"{k}={v}" for k, v in modelo.items()))
    if dibujables is not None:
        click.echo(f"✓ Mapa de puntos refrescado: {dibujables} asentamientos dibujables")


# ── Elecciones genéricas (117-119) ───────────────────────────────────────────

#: País (ISO-2) → módulo adaptador en `sources/`. Importados perezosamente: cada
#: uno trae su propia parafernalia (geopandas, openpyxl…) y no hace falta cargarla
#: para `ping`.
FUENTES_ELECCIONES: dict[str, str] = {
    "DE": "de_elecciones",
    "PT": "pt_elecciones",
    "IT": "it_elecciones",
    "FR": "fr_elecciones",
    "CZ": "cz_elecciones",
}


def _fuente_elecciones(pais: str):  # noqa: ANN202 — módulo que cumple FuenteElecciones
    import importlib

    return importlib.import_module(f".sources.{FUENTES_ELECCIONES[pais]}", __package__)


def _ingest_eleccion(
    conn, fuente, meta, session: PoliteSession, *, geometrias: bool, archivo: Path | None,
) -> None:
    """Una elección, de principio a fin, con la misma secuencia que `ingest-nomenclator`:
    gate de licencia → descarga → snapshot confirmado → parse y validación → una
    transacción de carga → geometrías aparte. El run de `normalization_runs` va por
    la conexión lateral de bitácora para que un parser roto deje un rojo honesto."""
    from .sources import elecciones_base

    anio = meta.fecha.year
    cc = meta.jurisdiccion_id[:2].lower()
    click.echo(f"→ {meta.denominacion} ({meta.slug}) …")
    pipeline.read_source_license(conn, meta.source_id)

    if archivo is not None:
        descargas = [elecciones_base.Descarga(
            url=f"file://{archivo.name}", content=archivo.read_bytes(),
            content_type="application/octet-stream", extension=archivo.suffix.lstrip(".") or "bin",
            http_status=None, headers={"origen": "descarga manual"},
        )]
    else:
        descargas = fuente.descargar(session, anio, CACHE)
    snapshot_id, input_hash = None, ""
    for d in descargas:
        snap, sha, es_nuevo = pipeline.registrar_descarga(
            conn, meta.source_id, d.url, d.content, d.content_type,
            cache_dir=CACHE, blob_subdir=f"elecciones_{cc}", extension=d.extension,
            agent_name=fuente.AGENT_NAME, http_status=d.http_status, headers=dict(d.headers),
        )
        snapshot_id, input_hash = snapshot_id or snap, sha
        click.echo(f"   {len(d.content):>10,} bytes  {d.url[:90]}"
                   f"{'' if es_nuevo else '  (snapshot ya registrado)'}")
    conn.commit()

    with bitacora_connection() as bit:
        runs = pipeline.RunLogger(bit)
        run_id = runs.open_run(
            meta.source_id, snapshot_id, input_hash, agent_name=fuente.AGENT_NAME,
            parser_version=fuente.PARSER_VERSION, mapping_version=meta.esquema_circ,
            job_id=ops.job_actual(),
        )
        try:
            parseado = fuente.parse(descargas, anio)
            conteos = elecciones_base.validar(meta, parseado)
            click.echo("   " + ", ".join(f"{k}={v}" for k, v in conteos.items()))
            elecciones_load.upsert_eleccion_generica(conn, meta)
            mapa_circ = elecciones_load.upsert_circunscripciones(
                conn, meta, parseado.circunscripciones)
            mapa_cand = elecciones_load.upsert_partidos_jurisdiccion(conn, meta, parseado.partidos)
            borradas = elecciones_load.borrar_resultados_eleccion(conn, meta.slug)
            n = elecciones_load.upsert_resultados_genericos(
                conn, meta, parseado.filas, mapa_circ, mapa_cand)
            _, n_part = elecciones_load.upsert_participacion_generica(
                conn, meta, parseado.participacion, mapa_circ)
            enlace = elecciones_load.enlazar_parlgov(conn, meta)
            if parseado.evidencia_licencia:
                elecciones_load.guardar_evidencia_licencia(
                    conn, meta.source_id, descargas[0].url, parseado.evidencia_licencia,
                    capturado_por=fuente.AGENT_NAME,
                )
            conn.commit()
        except Exception as exc:
            conn.rollback()
            runs.fail_run(run_id, decision_reason=f"{type(exc).__name__}: {exc}", validations={})
            raise
        # normalization_runs_status_check no admite 'ok': la carga ya está confirmada.
        runs.close_run(run_id, status="published", validations=conteos)
    click.echo(f"✓ {n} resultados ({borradas} previos sustituidos), "
               f"{len(mapa_circ)} circunscripciones, {len(mapa_cand)} candidaturas, "
               f"participación de {n_part}"
               + (f", ParlGov: {enlace}" if any(enlace.values()) else ""))

    if geometrias and fuente.SOURCE_ID_GEOMETRIA:
        pipeline.read_source_license(conn, fuente.SOURCE_ID_GEOMETRIA)
        try:
            desc_geo = fuente.descargar_geometria(session, anio, CACHE)
        except RuntimeError as exc:
            click.echo(f"  ⚠ geometría no cargada: {exc}")
            return
        for d in desc_geo:
            pipeline.registrar_descarga(
                conn, fuente.SOURCE_ID_GEOMETRIA, d.url, d.content, d.content_type,
                cache_dir=CACHE, blob_subdir=f"elecciones_{cc}_geo", extension=d.extension,
                agent_name=fuente.AGENT_NAME, http_status=d.http_status, headers=dict(d.headers),
            )
        conn.commit()
        formas = fuente.parse_geometria(desc_geo, anio)
        escritas, sin_entidad = elecciones_load.upsert_fronteras_circunscripcion(
            conn, meta, fuente.SOURCE_ID_GEOMETRIA, formas)
        conn.commit()
        click.echo(f"✓ Fronteras: {escritas} escritas o cambiadas de {len(formas)}"
                   + (f"; sin entidad: {sin_entidad[:10]}" if sin_entidad else ""))


@main.command("ingest-elecciones")
@click.option("--pais", required=True, type=click.Choice(sorted(FUENTES_ELECCIONES)),
              help="País (ISO-2) cuyas elecciones generales se cargan.")
@click.option("--anio", type=int, default=None,
              help="Año de la elección. Sin él se cargan todas las conocidas, "
                   "de la más antigua a la más reciente.")
@click.option("--geometrias/--no-geometrias", default=True,
              help="Cargar también las fronteras de circunscripción de la fuente geométrica.")
@click.option("--archivo", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              default=None,
              help="Fichero de resultados ya descargado (ruta dentro del contenedor); "
                   "exige --anio.")
@ops.con_job("ingest-elecciones")
def ingest_elecciones(
    pais: str, anio: int | None, geometrias: bool, archivo: Path | None,
) -> None:
    """Carga las elecciones generales de un país (resultados por circunscripción) desde
    su fuente primaria oficial a las tablas genéricas de la 117."""
    fuente = _fuente_elecciones(pais)
    todas = fuente.elecciones()
    if anio is not None:
        if anio not in todas:
            raise click.ClickException(
                f"{pais}: no conozco la elección de {anio}. Hay: {sorted(todas)}")
        seleccion = [todas[anio]]
    else:
        if archivo is not None:
            raise click.ClickException("--archivo exige --anio")
        seleccion = [todas[a] for a in sorted(todas)]
    session = PoliteSession()
    fallos: list[str] = []
    with connection() as conn:
        for meta in seleccion:
            try:
                _ingest_eleccion(
                    conn, fuente, meta, session, geometrias=geometrias, archivo=archivo,
                )
            except Exception as exc:  # noqa: BLE001 — se sigue con la siguiente (ingest-all-congreso)
                conn.rollback()
                fallos.append(f"{meta.slug}: {type(exc).__name__}: {exc}")
                click.echo(f"✗ {meta.slug}: {exc}", err=True)
                if len(seleccion) == 1:
                    raise
    if fallos:
        raise click.ClickException(
            f"{len(fallos)} elección(es) no cargadas:\n  " + "\n  ".join(fallos)
        )


@main.command("elecciones-fuentes-load")
@ops.con_job("elecciones-fuentes-load")
def elecciones_fuentes_load() -> None:
    """Vuelca el índice de procedencia (catalogs/elecciones_fuentes_indice.csv) en
    elections.jurisdiccion_fuente. Solo enlaces: no se lee nada de poliwave.com.
    El CSV no viene con el repositorio (ver docs/ingesta-elecciones.md)."""
    try:
        filas = elecciones_catalogo.load_indice()
    except FileNotFoundError as e:
        raise click.ClickException(str(e)) from e
    with connection() as conn:
        n = elecciones_catalogo.upsert_indice(conn, filas)
        conn.commit()
    r = elecciones_catalogo.resumen(filas)
    click.echo(f"✓ Índice de fuentes: {n} filas escritas · {r['jurisdicciones']} jurisdicciones · "
               f"{r['adoptados']} enlaces adoptados como fuente propia · "
               f"{r['modeladas']} jurisdicciones modeladas")


# ── España fuera del Congreso: Senado, europeas, municipales (155-157) ───────


def _ingest_mir(
    conn, tipo_nombre: str, anio: int, mes: int, zip_local: Path | None,
    session: PoliteSession,
) -> None:
    """Una elección del Ministerio que no es el Congreso, con la secuencia de
    `_ingest_eleccion`: gate de licencia → descarga → snapshot por fichero confirmado
    → parse y validación contra el fichero oficial → una transacción de carga →
    fronteras de las islas aparte. Si la licencia no es publicable (ni evidencia verificada
    ni clasificación manual del dueño), la elección queda en borrador (`eleccion.deleted_at`)."""
    from .sources import elecciones_base, mir_es

    tipo = mir_es.TIPOS[tipo_nombre]
    clave = mir.clave_zip(tipo, anio, mes)
    click.echo(f"→ {tipo_nombre} {anio}-{mes:02d} ({clave}) …")
    pipeline.read_source_license(conn, mir_es.SOURCE_ID)

    if zip_local is not None:
        contenido = zip_local.read_bytes()
        descargas = [elecciones_base.Descarga(
            url=mir.url_zip_oficial(clave),
            content=contenido, content_type="application/zip", extension="zip",
            http_status=None, headers={"origen": f"descarga manual: {zip_local.name}"},
        )]
    else:
        descargas = mir_es.descargar_mirror(session, tipo, anio, mes)
    snapshot_id, input_hash = None, ""
    for d in descargas:
        snap, sha, es_nuevo = pipeline.registrar_descarga(
            conn, mir_es.SOURCE_ID, d.url, d.content, d.content_type,
            cache_dir=CACHE, blob_subdir="elecciones_es", extension=d.extension,
            agent_name=mir_es.AGENT_NAME, http_status=d.http_status, headers=dict(d.headers),
        )
        snapshot_id, input_hash = snapshot_id or snap, sha
        click.echo(f"   {len(d.content):>10,} bytes  {d.url[-60:]}"
                   f"{'' if es_nuevo else '  (snapshot ya registrado)'}")
    conn.commit()

    publicada, motivo = elecciones_load.licencia_publicable(conn, mir_es.SOURCE_ID)
    with bitacora_connection() as bit:
        runs = pipeline.RunLogger(bit)
        run_id = runs.open_run(
            mir_es.SOURCE_ID, snapshot_id, input_hash, agent_name=mir_es.AGENT_NAME,
            parser_version=mir_es.PARSER_VERSION, mapping_version=mir_es.ESQUEMA_CIRC[tipo],
            job_id=ops.job_actual(),
        )
        try:
            ficheros = mir_es.ficheros_por_nn(
                tipo, anio, mes, mir_es.dats_de_descargas(descargas))
            carga = mir_es.construir(tipo, ficheros)
            click.echo("   " + ", ".join(f"{k}={v}" for k, v in carga.validaciones.items()))
            for aviso in carga.avisos[:20]:
                click.echo(f"  ⚠ {aviso}")
            if len(carga.avisos) > 20:
                click.echo(f"  ⚠ … y {len(carga.avisos) - 20} avisos más")
            n = elecciones_load.cargar_mir_es(conn, carga, publicada=publicada)
            conn.commit()
        except Exception as exc:
            conn.rollback()
            runs.fail_run(run_id, decision_reason=f"{type(exc).__name__}: {exc}", validations={})
            raise
        # 'published' si la app la va a listar, 'validated' si queda en borrador
        # (normalization_runs_status_check no admite 'ok').
        runs.close_run(run_id, status="published" if publicada else "validated",
                       validations={**carga.validaciones, "publicada": int(publicada)})
    click.echo(f"✓ {carga.meta.denominacion} ({carga.meta.slug}): "
               + ", ".join(f"{k}={v}" for k, v in n.items()))
    if publicada:
        click.echo(f"✓ Publicada ({motivo})")
    else:
        click.echo(f"  ⚠ En BORRADOR: {motivo}. Ver docs/ingesta-elecciones.md, "
                   "«Publicar Senado, europeas y municipales».")

    if carga.islas:
        escritas, sin = elecciones_load.upsert_fronteras_union_municipios(
            conn, carga.meta, carga.islas)
        conn.commit()
        click.echo(f"✓ Fronteras insulares: {escritas} escritas o cambiadas de {len(carga.islas)}"
                   + (f"; sin entidad o sin geometría: {sin}" if sin else ""))


@main.command("ingest-mir")
@click.option("--tipo", "tipo_nombre", required=True,
              type=click.Choice(["senado", "europeas", "municipales"]),
              help="Tipo de elección del Ministerio del Interior.")
@click.option("--anio", required=True, type=int, help="Año de la elección (p. ej. 2019).")
@click.option("--mes", required=True, type=int, help="Mes de la elección (p. ej. 11).")
@click.option("--zip", "zip_local", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              default=None,
              help="ZIP oficial TTYYYYMM_MUNI.zip ya descargado (ruta dentro del contenedor). "
                   "Sin esto se leen los DAT del mirror JaimeObregon (hasta 2019).")
@ops.con_job("ingest-mir")
def ingest_mir(tipo_nombre: str, anio: int, mes: int, zip_local: Path | None) -> None:
    """Carga Senado, europeas o municipales (hasta municipio) del Ministerio del Interior:
    desglose por provincia y municipio en las tablas españolas y circunscripciones con
    su regla en las genéricas. El Congreso va por ingest-23j / ingest-congreso."""
    with connection() as conn:
        _ingest_mir(conn, tipo_nombre, anio, mes, zip_local, PoliteSession())


#: Fuente de `ingest-asentamientos` → (source_id, url de procedencia, tipo, extensión).
_FUENTES_ASENTAMIENTOS = {
    "wikidata": (asentamientos.FUENTE_WIKIDATA, asentamientos_mundo.URL_WDQS,
                 "application/json", "json"),
    "pleiades": (asentamientos.FUENTE_PLEIADES, asentamientos_mundo.URL_PLEIADES,
                 "application/gzip", "csv.gz"),
    "ohm": (asentamientos.FUENTE_OHM, asentamientos_mundo.URL_OVERPASS_OHM,
            "application/json", "json"),
}


@main.command("asentamientos-fusionar")
def asentamientos_fusionar() -> None:
    """Funde los asentamientos que son el mismo lugar (por nombre y cercanía) y
    refresca el mapa. Las fusiones por relaciones de Wikidata necesitan esas
    relaciones: las hace `ingest-asentamientos --fuente wikidata`."""
    with connection() as conn:
        fusion = load.fusionar_asentamientos(conn)
        conn.commit()
        dibujables = load.refrescar_mapa_asentamientos(conn)
        conn.commit()
    click.echo("✓ Fusión: " + ", ".join(f"{k}={v}" for k, v in fusion.items()))
    if fusion.get("observaciones_borradas"):
        click.echo("  Lo publicado de las absorbidas se ha borrado con ellas: lanza "
                   "`asentamientos-publicar` para publicarlo en las supervivientes.")
    if dibujables is not None:
        click.echo(f"✓ Mapa de puntos refrescado: {dibujables} asentamientos dibujables")


@main.command("asentamientos-publicar")
@click.option("--dry-run", is_flag=True, default=False,
              help="No escribe: compara el origen con lo publicado (nuevas, corregidas, iguales, "
                   "sobrantes) en una transacción de solo lectura.")
@click.option("--podar", is_flag=True, default=False,
              help="Borra las observaciones publicadas cuya fila ya no está en el origen. Sin "
                   "esto solo se listan.")
@click.option("--sin-refrescar", is_flag=True, default=False,
              help="No refresca el catálogo al acabar (hay que lanzar catalogo-refrescar).")
def asentamientos_publicar_cmd(dry_run: bool, podar: bool, sin_refrescar: bool) -> None:
    """Publica la población de los asentamientos (geo.asentamiento_poblacion) como serie del
    catálogo: indicador poblacion, expresión normalizacion=total, nivel `asentamiento`, una serie
    por asentamiento (por su código vigente del nivel) y una observación por (asentamiento, año),
    con su fuente, su edición, su licencia y su procedencia (pipeline.run_ingest). Es el ÚNICO
    camino de esta serie (series-ingest no la conoce). Idempotente: sin cambios en el origen no
    reescribe ninguna observación. Lo publicado que ya no es la de una fila del origen se lista y
    solo se borra con --podar. Al acabar, ANALYZE de fuente_serie y observacion, y
    catalogo-refrescar (salvo --sin-refrescar). La tabla de
    origen no cambia."""
    from . import asentamientos_publicar as ap

    if dry_run and podar:
        raise click.UsageError("--dry-run y --podar se excluyen")
    entry = ap.entrada_catalogo()

    def avisar_sin_codigo(conn) -> None:
        filas, entidades, ejemplos = ap.sin_codigo(conn)
        if filas:
            mas = f" y {entidades - len(ejemplos)} más" if entidades > len(ejemplos) else ""
            click.echo(f"⚠ {entidades} asentamientos ({filas} filas) sin código vigente del nivel "
                       f"{ap.NIVEL!r}: no se publican (van a no mapeables): " + ", ".join(
                           f"{e} {n!r}" for e, n in ejemplos) + mas)

    with connection() as conn:
        prerrequisitos.comprobar(conn, catalogo=True)
        with conn.cursor() as cur:
            cur.execute("SELECT EXISTS (SELECT 1 FROM indicadores.nivel_esquema WHERE nivel = %s)",
                        (ap.NIVEL,))
            if not cur.fetchone()[0]:
                raise click.ClickException(f"indicadores.nivel_esquema no tiene el nivel "
                                           f"{ap.NIVEL!r} (migración 172)")
        conn.rollback()
        if dry_run:
            conn.read_only = True
            d = ap.diferencias(conn, entry)
            n, ejemplos = ap.sobrantes(conn, entry)
            click.echo(f"Origen ({ap.ORIGEN}, {ap.FUENTE}): {d.filas} filas de {d.entidades} "
                       f"asentamientos, años {d.anyo_min} a {d.anyo_max} ({d.anyo_cero} con año 0)"
                       f"; {d.sin_codigo} filas sin código del nivel")
            avisar_sin_codigo(conn)
            conn.rollback()
            click.echo(f"SIMULACRO: {d.nuevas} observaciones nuevas, {d.corregidas} corregidas, "
                       f"{d.iguales} iguales; {d.por_reemplazar} se reemplazan por el código "
                       f"nuevo de su asentamiento (se borran solas); {d.sobrantes} sobrantes (no "
                       f"se borran sin --podar)"
                       f"; edición en dataset_version: {'sí' if d.edicion else 'no (se creará)'}. "
                       "Nada se ha escrito.")
            for codigo, periodo, valor in ejemplos:
                click.echo(f"  sobra {codigo} {periodo} = {valor:g}")
            return

        # Una pasada a la vez: con el candado, un run de este agente en `running` es de una
        # pasada cortada, y se cierra como fallido.
        if not ap.tomar_candado(conn):
            raise click.ClickException("otra asentamientos-publicar está en curso")
        try:
            abandonados = ap.cerrar_runs_abandonados(conn)
            conn.commit()
            if abandonados:
                click.echo(f"✓ {abandonados} run(s) de una pasada cortada cerrados como fallidos")
            antes = ap.diferencias(conn, entry)
            avisar_sin_codigo(conn)
            conn.rollback()
            creado = ap.asegurar_edicion(conn)
            conn.commit()
            if creado["dataset"] or creado["edicion"]:
                dataset = "creado" if creado["dataset"] else "ya estaba"
                edicion = "creada" if creado["edicion"] else "ya estaba"
                click.echo(f"✓ Edición de {ap.FUENTE}: dataset {dataset}, dataset_version "
                           f"{edicion}")
            res = pipeline.run_ingest(conn, PoliteSession(), ap.AsentamientosPoblacionSource(),
                                      entry, CACHE)
            conn.commit()
            nuevo = "snapshot nuevo" if res.snapshot_nuevo else "snapshot ya existente"
            sin_mapear = f", {res.series_no_mapeadas} sin mapear" if res.series_no_mapeadas else ""
            click.echo(f"✓ {res.series_publicadas}/{res.series_total} series, {res.observaciones} "
                       f"observaciones{sin_mapear} ({nuevo}); según el origen antes de la "
                       f"pasada: {antes.nuevas} nuevas, {antes.corregidas} corregidas, "
                       f"{antes.iguales} iguales")

            # Lo publicado con un código viejo cuyo (entidad, año) acaba de publicarse con el
            # vigente: siempre fuera (no se pierde nada y no quedan dos series de un lugar).
            obs, series = ap.quitar_reemplazadas(conn, entry)
            conn.commit()
            if obs:
                click.echo(f"✓ {obs} observaciones reemplazadas por el código nuevo de su "
                           f"asentamiento, borradas ({series} series vacías borradas)")
            n, ejemplos = ap.sobrantes(conn, entry)
            if n and podar:
                obs, series = ap.podar(conn, entry)
                conn.commit()
                click.echo(f"✓ Podadas {obs} observaciones que ya no son las de una fila del "
                           f"origen ({series} series vacías borradas)")
            elif n:
                click.echo(f"⚠ {n} observaciones publicadas ya no son las de una fila del origen "
                           f"(no se borran; --podar las borra):")
                for codigo, periodo, valor in ejemplos:
                    click.echo(f"  sobra {codigo} {periodo} = {valor:g}")
            c = ap.comprobar(conn, entry)
            conn.rollback()
        finally:
            ap.soltar_candado(conn)
            conn.commit()
    click.echo(f"{'✓' if c.ok else '✗'} Comprobación: {c.publicadas} observaciones de {c.series} "
               f"series ({c.entidades} asentamientos, años {c.anyo_min} a {c.anyo_max}) frente a "
               f"{c.origen} filas del origen; duplicadas {c.duplicados}, reemplazadas sin "
               f"borrar {c.reemplazadas}, sobran {c.sin_fila}, valor distinto "
               f"{c.valor_distinto}, sin publicar {c.sin_publicar} (sin código {c.sin_codigo}), "
               f"otra entidad {c.entidad_distinta}, sin fecha {c.sin_fecha}, fecha mal "
               f"{c.fecha_mal}, año 0 {c.anyo_cero}")

    # Estadísticas nuevas antes del catálogo (que también las usa). No es fatal: el dato ya está
    # publicado, y sin ellas solo se lee más despacio.
    tablas = " y ".join(ap.TABLAS_ANALIZAR)
    try:
        with connection() as conn:
            ap.analizar(conn)
        click.echo(f"✓ ANALYZE de {tablas}")
    except Exception as exc:  # noqa: BLE001 - el dato ya está publicado; esto es aparte
        click.echo(f"⚠ ANALYZE NO hecho ({type(exc).__name__}: {exc}): lanza ANALYZE de {tablas} "
                   "a mano.", err=True)

    if sin_refrescar:
        click.echo("Catálogo sin refrescar: lanza `catalogo-refrescar` para que la web lo vea.")
    else:
        try:
            with connection() as conn:
                ref = pipeline.refrescar_catalogo(conn)
            click.echo(f"✓ Catálogo refrescado en {ref.ms / 1000:.1f}s "
                       f"({ref.n_variantes} variantes, {ref.n_serie_nivel} series x nivel)")
        except Exception as exc:  # noqa: BLE001 - el dato ya está publicado; esto es aparte
            click.echo(f"⚠ Catálogo NO refrescado ({type(exc).__name__}: {exc}): lanza "
                       f"`catalogo-refrescar`.", err=True)
    if not c.ok:
        raise click.ClickException("lo publicado no casa con el origen (ver la comprobación)")


@main.command("ingest-asentamientos")
@click.option("--fuente", type=click.Choice(sorted(_FUENTES_ASENTAMIENTOS)), required=True,
              help="wikidata (ciudades actuales e históricas), pleiades (mundo antiguo) "
                   "u ohm (OpenHistoricalMap). Cargar en ese orden: Wikidata enlaza las otras.")
@click.option("--archivo", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              default=None, help="Volcado ya descargado (Pleiades .csv.gz u Overpass .json).")
@click.option("--limite", type=int, default=None,
              help="Solo las N primeras ciudades de Wikidata (para probar).")
@ops.con_job("ingest-asentamientos")
def ingest_asentamientos(fuente: str, archivo: Path | None, limite: int | None) -> None:
    """Carga asentamientos del mundo y de la historia en el modelo único y refresca
    el mapa de puntos. Casa cada lugar con lo que ya hay antes de crear nada."""
    source_id, url, tipo, ext = _FUENTES_ASENTAMIENTOS[fuente]
    # Wikidata y Overpass contestan despacio a consultas grandes.
    sesion = PoliteSession(timeout=600)
    with connection() as conn:
        pipeline.read_source_license(conn, source_id)

        click.echo(f"→ {fuente}: descargando …")
        if fuente == "wikidata":
            if archivo is not None:
                raise click.ClickException("--archivo no aplica a Wikidata")
            crudo, lugares = asentamientos_mundo.consultar_wikidata(
                sesion, limite=limite, progreso=click.echo)
        elif fuente == "pleiades":
            crudo = archivo.read_bytes() if archivo else None
            if crudo is None:
                crudo, lugares = asentamientos_mundo.descargar_pleiades(sesion)
            else:
                lugares = asentamientos_mundo.leer_pleiades(crudo)
        else:
            crudo = archivo.read_bytes() if archivo else None
            if crudo is None:
                crudo, lugares = asentamientos_mundo.descargar_ohm(sesion)
            else:
                lugares = asentamientos_mundo.leer_ohm(crudo)

        _snap, sha256, es_nuevo = pipeline.registrar_descarga(
            conn, source_id, url, crudo, tipo,
            cache_dir=CACHE, blob_subdir=source_id, extension=ext,
            agent_name="ingest-asentamientos",
            http_status=None if archivo else 200,
        )
        conn.commit()
        click.echo(f"   {len(crudo)} bytes · sha256 {sha256}"
                   f"{'' if es_nuevo else ' (snapshot ya registrado)'}")
        click.echo(f"   {len(lugares)} lugares: "
                   + ", ".join(f"{c}={k}" for c, k in
                               sorted(asentamientos_mundo.resumen_por_clase(lugares).items())))

        resumen = load.upsert_lugares(conn, lugares, source_id)
        conn.commit()
        # El mismo lugar con varias entidades (otro QID, otra fuente, otro idioma):
        # se funde antes de refrescar el mapa, o saldría repetido.
        mismos, sucesiones = load.relaciones_resueltas(conn, lugares)
        fusion = load.fusionar_asentamientos(conn, mismos, sucesiones)
        conn.commit()
        dibujables = load.refrescar_mapa_asentamientos(conn)
        conn.commit()

    click.echo("✓ " + ", ".join(f"{k}={v}" for k, v in resumen.items()))
    click.echo("✓ Fusión: " + ", ".join(f"{k}={v}" for k, v in fusion.items()))
    if fusion.get("observaciones_borradas"):
        click.echo("  Lo publicado de las absorbidas se ha borrado con ellas: lanza "
                   "`asentamientos-publicar` para publicarlo en las supervivientes.")
    if dibujables is not None:
        click.echo(f"✓ Mapa de puntos refrescado: {dibujables} asentamientos dibujables")


def _cargar_mesas(
    conn,
    eleccion_id: str,
    totales_mesa: dict[str, mir.TotalesMesa],
    votos_mesa: dict[tuple[str, str], int],
    map_codigo_id: dict[str, int],
) -> tuple[int, int, int]:
    """Carga el detalle por mesa: registro geo.mesa_electoral + resultados + censo.

    Devuelve (n_mesas, n_resultados, n_censo). Idempotente (upserts)."""
    with conn.cursor() as cur:
        cur.execute("SELECT elections.add_eleccion_partition_mesa(%s)", (eleccion_id,))
        cur.execute("SELECT elections.add_eleccion_partition_censo_mesa(%s)", (eleccion_id,))
    mesas = [(mc, mir.cusec(t)) for mc, t in totales_mesa.items()]
    mesa_id_map = load.upsert_mesas(conn, tqdm(mesas, desc="mesas", unit="m"))
    n_res = load.upsert_resultados_mesa(
        conn, eleccion_id, votos_mesa, map_codigo_id, mesa_id_map,
    )
    n_cen = load.upsert_censo_mesa(conn, eleccion_id, totales_mesa, mesa_id_map)
    return len(mesa_id_map), n_res, n_cen


@main.command("ingest-23j")
@click.option("--mesas/--no-mesas", default=True,
              help="Cargar también el detalle por mesa electoral (sección + mesa).")
@ops.con_job("ingest-23j")
def ingest_23j(mesas: bool) -> None:
    """Descarga y carga resultados Generales 23 julio 2023."""
    with connection() as conn:
        prerrequisitos.comprobar(conn, catalogo=True)
    _run_ingest_congreso(2023, 7, mesas=mesas)


# Tabla de elecciones generales conocidas: (año, mes) → (fecha ISO, denominación).
CONGRESO_ELECTIONS: dict[tuple[int, int], tuple[str, str]] = {
    (1996,  3): ("1996-03-03", "Generales 3M 1996"),
    (2000,  3): ("2000-03-12", "Generales 12M 2000"),
    (2004,  3): ("2004-03-14", "Generales 14M 2004"),
    (2008,  3): ("2008-03-09", "Generales 9M 2008"),
    (2011, 11): ("2011-11-20", "Generales 20N 2011"),
    (2015, 12): ("2015-12-20", "Generales 20D 2015"),
    (2016,  6): ("2016-06-26", "Generales 26J 2016"),
    (2019,  4): ("2019-04-28", "Generales 28A 2019"),
    (2019, 11): ("2019-11-10", "Generales 10N 2019"),
    (2023,  7): ("2023-07-23", "Generales 23J 2023"),
}

TIPO_MIR = "02"


def _run_ingest_congreso(anio: int, mes: int, mesas: bool = True) -> None:
    """Lógica compartida de ingesta de una elección de Congreso.

    Escaños y votos provinciales: los oficiales del 08 (electos y votos por
    candidatura, CERA incluido) con la magnitud del 07, comprobados contra D'Hondt y
    contra el total de 350. Municipios y mesas: del 09/10, conciliados con el 06
    (`congreso_es.conciliar_mesas`). Si algo no cuadra la carga para sin escribir."""
    key = (anio, mes)
    if key not in CONGRESO_ELECTIONS:
        raise click.ClickException(
            f"Elección {anio}/{mes:02d} no reconocida. Añádela a CONGRESO_ELECTIONS."
        )
    fecha, denominacion = CONGRESO_ELECTIONS[key]
    eleccion_id = f"generales-{fecha}"

    click.echo(f"→ Preparando DAT files para {denominacion} ({eleccion_id}) …")
    p = {kind: mir.download_dat(TIPO_MIR, anio, mes, kind, CACHE)
         for kind in ("candidaturas", "votos_municipio", "totales_ambito", "votos_ambito",
                      "totales_mesa", "votos_mesa")}
    click.echo(f"   candidaturas={p['candidaturas'].stat().st_size:,} bytes")

    click.echo("→ Parseando candidaturas …")
    candidaturas = mir.parse_candidaturas(p["candidaturas"])
    click.echo(f"   {len(candidaturas)} candidaturas")

    click.echo("→ Leyendo provincias (07) y electos por candidatura (08) …")
    circ = congreso_es.leer_circunscripciones(
        p["totales_ambito"].read_bytes(), p["votos_ambito"].read_bytes())
    click.echo(f"   {len(circ.magnitud)} provincias, {sum(circ.magnitud.values())} escaños, "
               f"{sum(circ.escanos.values())} electos")

    click.echo("→ Parseando mesas (09/10) y conciliando con el 06 …")
    totales_mesa = mir.totales_por_mesa(mir.parse_totales_mesa(p["totales_mesa"]))
    votos_mesa = mir.aggregate_votos_mesa(mir.parse_votos_mesa(p["votos_mesa"]))
    con = congreso_es.conciliar_mesas(
        totales_mesa, votos_mesa,
        congreso_es.votos_municipio_06(p["votos_municipio"].read_bytes()),
    )
    totales_mesa, votos_mesa = con.totales_mesa, con.votos_mesa
    click.echo(
        f"   {len(totales_mesa)} mesas; {len(con.completadas)} completadas con el 06 "
        f"(+{sum(con.completadas.values())} votos), {len(con.recontadas)} con "
        f"«votos a candidaturas» rehecho con el 10 ({sum(con.recontadas.values()):+d})"
    )

    problemas, avisos = congreso_es.comprobar_carga(circ, totales_mesa, votos_mesa)
    for a in avisos:
        click.echo(f"   aviso: {a}")
    if con.sin_resolver:
        problemas.append(f"municipios con votos del 06 sin atribuir a una mesa: "
                         f"{con.sin_resolver[:10]}")
    if problemas:
        raise click.ClickException(
            f"{eleccion_id}: no cuadra, no se carga:\n  " + "\n  ".join(problemas))
    click.echo("   ✓ cuadre: Σ candidaturas = válidos − blancos en todas las mesas; "
               "electos = magnitud en cada provincia; 350 en total")

    totales_mun = mir.totales_municipio_desde_mesa(totales_mesa)
    votos_mun = mir.votos_municipio_desde_mesa(votos_mesa)

    click.echo("→ Cargando a Postgres …")
    with connection() as conn:
        # Crear partición dedicada si no existe (la default absorbe el resto). La del
        # 23J se creó a mano con otro nombre (`…_20230723`): se mira por el valor, no
        # por el nombre, o `add_eleccion_partition` choca con ella.
        with conn.cursor() as cur:
            cur.execute("""
                SELECT elections.add_eleccion_partition(%(e)s)
                 WHERE NOT EXISTS (
                       SELECT 1 FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                        WHERE i.inhparent = 'elections.resultado_municipio'::regclass
                          AND pg_get_expr(c.relpartbound, c.oid)
                              = format('FOR VALUES IN (%%L)', %(e)s::text))
            """, {"e": eleccion_id})
        load.upsert_eleccion(conn, eleccion_id, "generales", fecha, denominacion,
                             jurisdiccion_id=congreso_es.JURISDICCION)
        map_codigo_id, nuevas = load.upsert_candidaturas(conn, eleccion_id, candidaturas)
        if nuevas:
            click.echo(f"   nuevas siglas creadas: {sorted(nuevas)[:10]}…")
        n_mun  = load.upsert_resultados_municipio(conn, eleccion_id, votos_mun, map_codigo_id)
        # La provincia se rehace entera: con el 08 puede faltar alguna fila que la
        # suma de mesas sí tenía (y que se quedaría con sus escaños viejos).
        with conn.cursor() as cur:
            cur.execute("DELETE FROM elections.resultado_provincia WHERE eleccion_id = %s",
                        (eleccion_id,))
        n_prov = load.upsert_resultados_provincia(
            conn, eleccion_id, circ.votos, circ.escanos, map_codigo_id)
        n_cmun = load.upsert_censo_municipio(conn, eleccion_id, totales_mun)
        n_cprov = load.upsert_censo_provincia(
            conn, eleccion_id, congreso_es.totales_provincia(circ))
        n_esc = load.upsert_escanos_circunscripcion(conn, fecha, circ.magnitud)
        # La copia en las tablas genéricas (178): circunscripción con la magnitud recién
        # escrita, resultado y participación. En la misma transacción.
        n_gen = load.sincronizar_provincias_genericas(conn, eleccion_id)
        if mesas:
            click.echo("→ Cargando detalle por mesa (sección + mesa) …")
            n_mesas, n_rmesa, n_cmesa = _cargar_mesas(
                conn, eleccion_id, totales_mesa, votos_mesa, map_codigo_id,
            )
            click.echo(f"   {n_mesas} mesas, {n_rmesa} resultados, {n_cmesa} censo")
        conn.commit()
    click.echo(
        f"✓ {denominacion}: {n_prov} resultados prov., {n_mun} mun., "
        f"censo {n_cprov} prov. / {n_cmun} mun., magnitud de {n_esc} provincias; "
        f"tablas genéricas {n_gen}"
    )


@main.command("ingest-congreso")
@click.option("--anio", required=True, type=int, help="Año de la elección (p.ej. 2019).")
@click.option("--mes",  required=True, type=int, help="Mes de la elección (p.ej. 11).")
@click.option("--mesas/--no-mesas", default=True,
              help="Cargar también el detalle por mesa electoral (sección + mesa).")
@ops.con_job("ingest-congreso")
def ingest_congreso(anio: int, mes: int, mesas: bool) -> None:
    """Carga una elección de Congreso (DAT deben estar en caché)."""
    with connection() as conn:
        prerrequisitos.comprobar(conn, catalogo=True)
    _run_ingest_congreso(anio, mes, mesas=mesas)


@main.command("ingest-all-congreso")
@click.option("--mesas/--no-mesas", default=True,
              help="Cargar también el detalle por mesa electoral (sección + mesa).")
@ops.con_job("ingest-all-congreso")
def ingest_all_congreso(mesas: bool) -> None:
    """Carga todas las elecciones de Congreso pendientes (excepto 23J que ya está)."""
    with connection() as conn:
        prerrequisitos.comprobar(conn, catalogo=True)
    pending = [(a, m) for (a, m) in CONGRESO_ELECTIONS if (a, m) != (2023, 7)]
    pending.sort()
    click.echo(f"→ {len(pending)} elecciones pendientes de ingesta …")
    for anio, mes in pending:
        click.echo(f"\n{'='*60}")
        try:
            _run_ingest_congreso(anio, mes, mesas=mesas)
        except Exception as exc:  # noqa: BLE001
            click.echo(f"✗ Error en {anio}/{mes:02d}: {exc}", err=True)


@main.command("series-catalog")
@click.option("--source", "source_id", default=None,
              help="Filtra por fuente (ine_datos_abiertos, imf_weo_2026_10…).")
def series_catalog(source_id: str | None) -> None:
    """Lista el catálogo unificado de series (catalogs/series_catalog.csv)."""
    rows = pipeline.load_series_catalog(source_id=source_id)
    if not rows:
        raise click.ClickException(f"Ninguna serie catalogada para la fuente {source_id!r}.")
    click.echo(f"{len(rows)} series catalogadas:")
    for r in rows:
        nivel = f" · solo {r.nivel_filtro}" if r.nivel_filtro else ""
        click.echo(
            f"  [{r.source_id:<19} {r.serie_externa:>9}] "
            f"{r.indicador:<20} {r.periodicidad:<11} {r.nombre}{nivel}"
        )


@main.command("series-ingest")
@click.option("--source", "source_id", required=True,
              help="Fuente a ingerir (ine_datos_abiertos, imf_weo_2026_10…).")
@click.option("--indicador", default=None, help="Filtra por indicador (poblacion, pib, ipc…).")
@click.option("--serie", "serie_externa", default=None,
              help="Solo esta serie por su id en el proveedor (tabla INE, código WEO…).")
@click.option("--nult", type=int, default=None,
              help="Solo los N últimos periodos (menos carga). Aplica a fuentes que lo soporten.")
@click.option("--min-interval", type=float, default=None, help="Segundos mínimos entre peticiones.")
@ops.con_job("series-ingest")
def series_ingest(
    source_id: str,
    indicador: str | None,
    serie_externa: str | None,
    nult: int | None,
    min_interval: float | None,
) -> None:
    """Captura, normaliza y publica series de una fuente en el esquema `indicadores`.

    Camino único de publicación de series (ver pipeline.run_ingest): gate de
    licencia, snapshot inmutable en raw.*, normalization_run en staging.* y
    upsert idempotente a indicadores.*. Educado por defecto: rate-limit +
    backoff + UA identificable (ver datamaps_ingest/net.py).
    """
    try:
        source = indicadores.get_source(source_id)
    except KeyError as exc:
        raise click.ClickException(str(exc)) from None
    with connection() as conn:
        prerrequisitos.comprobar(conn, catalogo=True)

    rows = pipeline.load_series_catalog(source_id=source_id)
    if serie_externa:
        rows = [r for r in rows if r.serie_externa == serie_externa]
    if indicador:
        rows = [r for r in rows if r.indicador == indicador]
    if not rows:
        raise click.ClickException("Ninguna serie coincide con el filtro.")
    # Todas las periodicidades, antes de la primera descarga (176): una mala pararía la carga a
    # mitad, con las entradas de antes ya publicadas.
    with connection() as conn:
        try:
            pipeline.exigir_frecuencias(conn, rows)
        except pipeline.FrecuenciaDesconocidaError as exc:
            raise click.ClickException(str(exc)) from None

    session = PoliteSession(min_interval=min_interval)
    click.echo(
        f"→ {len(rows)} serie(s) de {source_id}; intervalo mínimo "
        f"{session.min_interval:.1f}s, reintentos {session.max_retries}, "
        f"UA {session.user_agent.split()[0]}"
    )
    total_obs = 0
    for r in rows:
        click.echo(f"  [{r.serie_externa}] {r.indicador} — capturando …")
        with connection() as conn:
            res = pipeline.run_ingest(
                conn, session, source, r, CACHE, opciones={"nult": nult}
            )
            conn.commit()
        total_obs += res.observaciones
        nuevo = "snapshot nuevo" if res.snapshot_nuevo else "snapshot ya existente"
        sin_mapear = (
            f", {res.series_no_mapeadas} sin mapear" if res.series_no_mapeadas else ""
        )
        filtro = f", {res.series_filtradas} fuera de alcance" if res.series_filtradas else ""
        click.echo(
            f"    ✓ {res.series_publicadas}/{res.series_total} series, "
            f"{res.observaciones} observaciones{sin_mapear}{filtro} ({nuevo})"
        )
    click.echo(f"✓ Total: {total_obs} observaciones publicadas en indicadores.observacion")

    # El catálogo que sirve el selector de la web es un derivado materializado de
    # `observacion` (migración 050): si no se refresca aquí, la fuente recién
    # publicada NO aparece en la portada, y no da ninguna señal de por qué. Va una
    # sola vez al final y no dentro del bucle: cuesta ~7 s y una fuente son cientos
    # de entradas.
    #
    # Un fallo aquí se avisa pero NO tumba el comando: las observaciones ya están
    # publicadas y son correctas, y `REFRESH ... CONCURRENTLY` deja a la web
    # sirviendo el catálogo anterior. Convertir eso en un error de ingesta invitaría
    # a reintentar una captura entera para arreglar un refresco de siete segundos.
    try:
        with connection() as conn:
            ref = pipeline.refrescar_catalogo(conn)
        click.echo(
            f"✓ Catálogo refrescado en {ref.ms / 1000:.1f}s "
            f"({ref.n_variantes} variantes, {ref.n_serie_nivel} series x nivel)"
        )
    except Exception as exc:  # noqa: BLE001 - el dato ya está publicado; esto es aparte
        click.echo(
            f"⚠ Catálogo NO refrescado ({type(exc).__name__}: {exc}). Los datos están "
            f"publicados, pero el selector de la web no los verá hasta que se ejecute "
            f"`catalogo-refrescar`.",
            err=True,
        )


@main.command("catalogo-refrescar")
@click.option("--no-concurrente", is_flag=True,
              help="Bloquea las lecturas mientras dura (más rápido; solo offline).")
@ops.con_job("catalogo-refrescar")
def catalogo_refrescar(no_concurrente: bool) -> None:
    """Reconstruye el catálogo materializado que sirve el selector de la web.

    `series-ingest` ya lo hace al terminar. Esto es para cuando `observacion`
    cambia por otro camino: una migración que retira series, un arreglo puntual, o
    un refresco que falló y hay que rehacer.
    """
    with connection() as conn:
        ref = pipeline.refrescar_catalogo(conn, concurrente=not no_concurrente)
    click.echo(
        f"✓ Catálogo refrescado en {ref.ms / 1000:.1f}s "
        f"({ref.n_variantes} variantes, {ref.n_serie_nivel} series x nivel)"
    )


@main.command("series-validate")
def series_validate() -> None:
    """Comprueba los invariantes del catálogo unificado de series.

    Hoy verifica que todas las series de una misma CELDA `(indicador,
    dimensiones)` se publiquen en la MISMA unidad: es lo que sostiene los
    agregados. Si dos fuentes intercambiables llegan en escalas distintas,
    sumarlas o promediarlas da un número sin significado, y el frontend no tiene
    forma de detectarlo.

    Desde la 084 el invariante es por celda, no por indicador: el PIB se publica
    a propósito en varias monedas y bases de precios bajo un solo código, y eso
    es correcto siempre que cada combinación tenga una sola unidad.

    Desde la 149 valida también el catálogo del reparto (`hist_reparto_series.csv`
    y `hist_reparto_proxies.csv`): métodos, proxies, cocientes y licencias.
    """
    from . import hist_reparto as hr

    rows = pipeline.load_series_catalog()
    click.echo(f"✓ {len(rows)} series cargadas, factores y claves válidos")

    # El catálogo del reparto (143/149): métodos, proxies, cocientes y licencias.
    errores_reparto, avisos_reparto = hr.valida_catalogo()
    for a in avisos_reparto:
        click.echo(f"⚠ reparto: {a}")
    for e in errores_reparto:
        click.echo(f"✗ reparto: {e}")
    if not errores_reparto:
        click.echo(f"✓ Catálogo del reparto válido ({hr.CSV_SERIES.name}, {hr.CSV_PROXIES.name})")

    conflictos = pipeline.conflictos_de_unidad(rows)
    if not conflictos:
        click.echo("✓ Sin conflictos de unidad: cada celda se publica en una sola unidad")
        if errores_reparto:
            raise click.ClickException(
                f"{len(errores_reparto)} errores en el catálogo del reparto (ver arriba)")
        return

    click.echo(f"\n⚠ {len(conflictos)} celda(s) con unidades incompatibles:")
    for (indicador, dims), unidades in sorted(conflictos.items()):
        click.echo(f"  {indicador}{' · ' + dims if dims else ''}:")
        for u in sorted(unidades):
            fuentes = sorted({
                f"{r.source_id}/{r.serie_externa}"
                for r in rows
                if r.indicador == indicador
                and r.clave_dimensiones == dims
                and r.unidad_publicada == u
            })
            muestra = ", ".join(fuentes[:3]) + (" …" if len(fuentes) > 3 else "")
            click.echo(f"    {u!r:<28} ← {muestra}")
    raise click.ClickException(
        "Agregar estas series entre fuentes produce valores sin significado. "
        "Arréglalo con `unidad_canonica`+`factor_canonico`, declarando `dimensiones` "
        "distintas si de verdad son formas distintas del dato, o separando el indicador."
    )


@main.command("series-discover")
@click.option("--source", "source_id", required=True,
              help="Fuente a interrogar (debe publicar catálogo: imf_weo_2026_10…).")
@click.option("--out", "out_path", type=click.Path(dir_okay=False, path_type=Path),
              default=None, help="CSV de propuesta. Por defecto _cache/discovery/<source>.csv")
@click.option("--grupo", default=None,
              help="Filtra por agrupación del proveedor (dataset del FMI: WEO, AFRREO…).")
@click.option("--solo-nuevas", is_flag=True, default=False,
              help="Omite las series ya presentes en series_catalog.csv.")
@click.option("--min-interval", type=float, default=None, help="Segundos mínimos entre peticiones.")
def series_discover(
    source_id: str,
    out_path: Path | None,
    grupo: str | None,
    solo_nuevas: bool,
    min_interval: float | None,
) -> None:
    """Enumera el catálogo que publica una fuente y lo vuelca a un CSV de propuesta.

    Etapa S0 (descubrimiento): NO ingiere ni decide nada. El CSV resultante es el
    insumo del mapeo asistido (ver ingest/prompts/) y de la revisión humana antes
    de dar de alta series en catalogs/series_catalog.csv.
    """
    try:
        source = indicadores.get_source(source_id)
    except KeyError as exc:
        raise click.ClickException(str(exc)) from None
    if not hasattr(source, "descubrir"):
        raise click.ClickException(
            f"La fuente {source_id!r} no publica un catálogo legible por máquina "
            f"(no implementa `descubrir`). Cataloga sus series a mano en series_catalog.csv."
        )

    session = PoliteSession(min_interval=min_interval)
    url, series = source.descubrir(session)
    click.echo(f"→ {len(series)} series publicadas por {source_id} ({url})")

    ya = {r.serie_externa for r in pipeline.load_series_catalog(source_id=source_id)}
    if grupo:
        series = [s for s in series if s.grupo == grupo]
    if solo_nuevas:
        series = [s for s in series if s.serie_externa not in ya]
    if not series:
        raise click.ClickException("Ninguna serie coincide con el filtro.")

    por_grupo = defaultdict(int)
    nuevas = 0
    for s in series:
        por_grupo[s.grupo or "—"] += 1
        nuevas += s.serie_externa not in ya
    click.echo(f"  {nuevas} sin catalogar, {len(series) - nuevas} ya en series_catalog.csv")
    for g, n in sorted(por_grupo.items(), key=lambda kv: (-kv[1], kv[0])):
        click.echo(f"    {g:<10} {n:>4}")

    destino = out_path or (CACHE / "discovery" / f"{source_id}.csv")
    pipeline.write_discovery_csv(destino, source_id, series, ya_catalogadas=ya)
    click.echo(f"✓ Propuesta escrita en {destino}")
    click.echo(
        "  Siguiente paso: mapeo asistido (ingest/prompts/) → revisión → "
        "alta en catalogs/series_catalog.csv"
    )


@main.command("prompts")
def prompts_list() -> None:
    """Lista los artefactos de prompt versionados (etapa S4)."""
    artefactos = prompts.list_prompts()
    if not artefactos:
        raise click.ClickException("No hay prompts en ingest/prompts/.")
    click.echo(f"{len(artefactos)} prompt(s) versionado(s):")
    for p in artefactos:
        click.echo(
            f"  {p.name:<20} version={p.version:<16} "
            f"modelo={p.metadata.get('modelo_recomendado', '—')} "
            f"effort={p.metadata.get('effort_recomendado', '—')}"
        )
        click.echo(f"    {p.metadata.get('proposito', '')}")


# ── Alias por fuente (compatibilidad con los comandos anteriores) ─────────────


@main.command("ine-catalog")
@click.pass_context
def ine_catalog(ctx: click.Context) -> None:
    """Alias de `series-catalog --source ine_datos_abiertos`."""
    ctx.invoke(series_catalog, source_id=indicadores.INE.source_id)


@main.command("ine-ingest")
@click.option("--indicador", default=None, help="Filtra por indicador (poblacion, ipc, pib…).")
@click.option("--id", "ine_id", default=None, help="Ingerir solo esta tabla/serie INE por id.")
@click.option("--nult", type=int, default=None, help="Solo los N últimos periodos (menos carga).")
@click.option("--min-interval", type=float, default=None, help="Segundos mínimos entre peticiones.")
@click.pass_context
def ine_ingest(
    ctx: click.Context,
    indicador: str | None,
    ine_id: str | None,
    nult: int | None,
    min_interval: float | None,
) -> None:
    """Alias de `series-ingest --source ine_datos_abiertos`."""
    ctx.invoke(
        series_ingest,
        source_id=indicadores.INE.source_id,
        indicador=indicador,
        serie_externa=ine_id,
        nult=nult,
        min_interval=min_interval,
    )


@main.command("imf-catalog")
@click.pass_context
def imf_catalog(ctx: click.Context) -> None:
    """Alias de `series-catalog --source <IMF.source_id>` (el WEO vigente)."""
    ctx.invoke(series_catalog, source_id=indicadores.IMF.source_id)


@main.command("imf-ingest")
@click.option("--indicador", default=None, help="Filtra por indicador (pib, poblacion, pib_ppp…).")
@click.option("--subject", "weo_subject", default=None,
              help="Solo este código WEO (NGDPD, LUR, POILBRE…).")
@click.option("--min-interval", type=float, default=None, help="Segundos mínimos entre peticiones.")
@click.pass_context
def imf_ingest(
    ctx: click.Context,
    indicador: str | None,
    weo_subject: str | None,
    min_interval: float | None,
) -> None:
    """Alias de `series-ingest --source <IMF.source_id>` (el WEO vigente)."""
    ctx.invoke(
        series_ingest,
        source_id=indicadores.IMF.source_id,
        indicador=indicador,
        serie_externa=weo_subject,
        nult=None,
        min_interval=min_interval,
    )


@main.command()
@click.pass_context
@ops.con_job("bootstrap")
def bootstrap(ctx: click.Context) -> None:
    """Carga de España: geometrías + seccionado + Generales 23J 2023.

    NO es la secuencia completa de arranque: esa es `db/bootstrap.sh` (baseline,
    migraciones, catálogo, geometrías), que deja la BD lista para esto. Aquí se
    exige esquema al día y catálogo cargado antes de descargar nada.
    """
    with connection() as conn:
        prerrequisitos.comprobar(conn, catalogo=True)
    ctx.invoke(ingest_geo)
    ctx.invoke(ingest_seccionado)
    ctx.invoke(ingest_23j)


# ── Plano de control: cola `ops` ──────────────────────────────────────────────


@main.command("ops-worker")
@click.option("--poll-interval", type=float, default=2.0,
              help="Segundos entre sondeos de la cola cuando está vacía.")
@click.option("--once", is_flag=True, default=False,
              help="Procesa un job (o sale si no hay) y termina. Para tests y CI.")
def ops_worker(poll_interval: float, once: bool) -> None:
    """Consume la cola ops.job y ejecuta los comandos pedidos desde la web.

    Es un proceso de larga duración: en producción va como servicio `worker` del
    compose, con `restart: unless-stopped`.

    Para más paralelismo, levanta más réplicas en vez de hilos: el `FOR UPDATE
    SKIP LOCKED` del reclamo ya garantiza que dos workers nunca cojan el mismo
    job. Ten en cuenta que la ingesta es educada con las fuentes externas, así
    que subir la concurrencia rara vez es lo que hace falta.
    """
    worker_id = os.environ.get("DATAMAPS_WORKER_ID", f"worker-{os.getpid()}")
    w = worker_mod.Worker(worker_id, poll_interval=poll_interval, once=once)
    w.instalar_señales()
    click.echo(f"[worker] {worker_id} escuchando la cola (poll {poll_interval}s)")
    raise SystemExit(w.run())


@main.command("adapters-sync")
@ops.con_job("adapters-sync")
def adapters_sync() -> None:
    """Vuelca el registro SOURCES de Python a ops.adaptador.

    Sin esto la UI no puede distinguir una fuente catalogada (22) de una que
    sabemos ingerir (las que tienen adaptador): esa diferencia solo vivía en un
    dict de Python.
    """
    with bitacora_connection() as conn:
        n = worker_mod.sincronizar_adaptadores(conn)
    click.echo(f"✓ {n} adaptadores sincronizados en ops.adaptador")


@main.command("meta-sync")
@click.option("--objeto", default=None, help="Limitar a un objeto del metamodelo.")
@click.option("--dry-run", is_flag=True, default=False,
              help="Solo informa de la deriva; no escribe. Sale con 1 si hay cambios.")
@ops.con_job("meta-sync")
def meta_sync_cmd(objeto: str | None, dry_run: bool) -> None:
    """Cuadra meta.campo con el esquema real, por introspección.

    Con `--dry-run` sirve de lint: sale con código 1 si el metamodelo se ha
    quedado atrás respecto a una migración, en el mismo espíritu que el test que
    comprueba que toda fuente catalogada tiene adaptador.
    """
    with connection() as conn:
        cambios = meta_sync.sincronizar(conn, solo_objeto=objeto, dry_run=dry_run)
        if not dry_run:
            conn.commit()

    for c in cambios:
        click.echo(f"  {c}")

    if not cambios:
        click.echo("✓ El metamodelo está al día")
        return

    click.echo(f"{'Deriva detectada' if dry_run else '✓ Sincronizados'}: {len(cambios)} cambios")
    if dry_run:
        raise SystemExit(1)


@main.command("watch")
@click.option("--source", "source", default=None,
              help="Limitar a una fuente (por defecto, todas las que tocan).")
@click.option("--dry-run", is_flag=True,
              help="No escribe nada ni toca la red: dice qué fuentes tocan y por qué.")
@click.option("--sondear", is_flag=True,
              help="Con --dry-run: hace las lecturas y dice qué encolaría, sin escribir.")
@click.option("--forzar", is_flag=True,
              help="Comprueba aunque no toque (y encola en la primera comprobación).")
@click.option("--max-encolados", type=click.IntRange(1, 50), default=vigilancia.MAX_ENCOLADOS,
              show_default=True, help="Tope de jobs que encola una pasada.")
@click.option("--max-sondas", type=click.IntRange(1, 200), default=vigilancia.MAX_SONDAS,
              show_default=True, help="Tope de fuentes que se comprueban en una pasada.")
@click.option("--aceptar", is_flag=True,
              help="Con --source: da por resuelta la revisión (lo observado pasa a ser la "
                   "referencia). Decisión humana: no está en la cola.")
@ops.con_job("watch")
def watch(source: str | None, dry_run: bool, sondear: bool, forzar: bool,
          max_encolados: int, max_sondas: int, aceptar: bool) -> None:
    """Watcher S1: comprueba qué fuentes han publicado algo nuevo y encola su ingesta.

    Mira `ops.calendario` (qué fuentes y cada cuánto). Sin descargar la fuente entera
    decide si cambió: si hay datos nuevos encola `series-ingest` con origen `cron`; si
    cambió la forma de lo publicado solo marca la fuente para revisión (nada se ingiere
    solo). Es idempotente: dos pasadas seguidas encolan un único job por fuente.
    """
    if source is not None and source not in vigilancia.fuentes_vigilables():
        raise click.BadParameter(
            f"{source!r} no es una fuente con adaptador", param_hint="--source"
        )
    if aceptar and not source:
        raise click.UsageError("--aceptar necesita --source")
    if sondear and not dry_run:
        raise click.UsageError("--sondear solo tiene sentido con --dry-run")
    ahora = vigilancia.ahora_utc()
    with connection() as conn:
        repo = vigilancia.RepoSQL(conn)
        if aceptar:
            assert source is not None
            if not vigilancia.aceptar(repo, source, ahora):
                raise click.ClickException(f"{source}: sin estado de vigilancia que aceptar")
            click.echo(f"✓ {source}: revisión aceptada; lo observado es ahora la referencia")
            return
        vigilancia.vigilar(
            repo, ahora, source=source, forzar=forzar, dry_run=dry_run, sondear=sondear,
            max_encolados=max_encolados, max_sondas=max_sondas, out=click.echo,
        )


@main.command("ops-purge")
@click.option("--dias", type=int, default=30,
              help="Antigüedad mínima, en días, de los jobs terminados a borrar.")
@ops.con_job("ops-purge")
def ops_purge(dias: int) -> None:
    """Borra jobs terminados antiguos y su log.

    Está en la propia lista blanca a propósito: el mantenimiento de la cola se
    agenda como un job más, sin cron aparte.
    """
    with bitacora_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT ops.purgar(%s)", (dias,))
        n = cur.fetchone()[0]
    click.echo(f"✓ {n} jobs purgados (terminados hace más de {dias} días)")


if __name__ == "__main__":
    main()
