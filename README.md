# histopos-ingest

> **English summary.** Ingestion pipeline and database schema for **Histopos**, a database
> and explorer for *any datum tied to a place and a time*. This repository owns the
> PostgreSQL/PostGIS schema (SQL migrations) and the Python ETL that fills it: statistical
> series, administrative and historical boundaries, and election results from about 70
> public sources. Every datum follows the same path (capture → immutable evidence →
> proposal → canonical model) behind a **licence gate**: nothing is published without a
> traceable licence and its attribution. The web application lives in
> [`jjenci/histopos`](https://github.com/jjenci/histopos). Code is MIT; third-party data
> keeps its own licence (see [`CREDITS.md`](CREDITS.md)). The documentation is in Spanish.

Ingesta de datos y **dueño del esquema de la base de datos** de
[Histopos](https://github.com/jjenci/histopos): la base de datos y el explorador de
**cualquier dato ligado a una ubicación y a un tiempo**. Este repositorio es el que llena
esa base: un ETL en Python (series de indicadores, geometrías, fronteras históricas,
elecciones) y las migraciones SQL del esquema.

Todo lo que entra acaba en la misma forma canónica:

```
observación = indicador × ubicación × periodo × serie (fuente + licencia)
```

> **Sobre los nombres.** `datamaps` es el nombre interno del proyecto y se conserva en los
> identificadores técnicos: el paquete `datamaps_ingest`, la base de datos y el rol
> `datamaps`, la red Docker `datamaps_net`, los contenedores `datamaps-*` y las variables
> `DATAMAPS_*`.

## La tubería

```
fuentes externas ─► captura ─► raw.*      evidencia inmutable: el byte original, su
                                          procedencia y la licencia leída ese día
                      │
                      ▼
                    staging.*             propuesta: filas normalizadas, validaciones
                      │                   y lo que no se supo colocar
                      ▼
                    canónico              indicadores.*  geo.*  world.*  elections.*  hist.*
                      │
                      ▼
                    la web (solo lectura, con la atribución de cada fuente)
```

- **Trazabilidad como invariante.** Desde una observación publicada se llega a su fuente,
  al documento descargado, a la captura concreta (sha256) y a la ejecución que la
  normalizó.
- **Licencia antes que dato.** Cada fuente lleva cuatro flags (`redistribuible`,
  `derivable`, `comercial`, `copyleft`) y de dónde salen (`evidencia`, `inferida`,
  `manual`). La ingesta aborta si una fuente no es redistribuible, y un flag vacío cierra
  la puerta al servir: la web pregunta `IS TRUE`. Las fuentes de fronteras con licencia
  no comercial o copyleft viven aisladas en su propia interpretación y la web las apaga
  por defecto.
- **Lo determinista ejecuta; la IA solo propone.** Los adaptadores son código repetible.
  Un modelo de lenguaje solo interviene para proponer mapeos versionados
  (`ingest/prompts/`), que una persona revisa.
- **Operable desde la web sin darle poder de ejecución.** La web encola trabajos en
  `ops.job`; el `worker` de este repositorio los ejecuta contra una lista blanca cerrada
  en código. Un vigilante (`watch`) comprueba qué fuentes han publicado algo nuevo sin
  descargarlas enteras.

El diseño completo está en
[`docs/arquitectura-ingesta-normalizacion.md`](docs/arquitectura-ingesta-normalizacion.md).

## Contrato con la web

Histopos son dos repositorios sobre **una sola base de datos** (PostgreSQL 16 + PostGIS):

| Repositorio | Papel |
|---|---|
| `jjenci/histopos-ingest` (este) | versiona y aplica las migraciones; escribe `raw`, `staging`, `indicadores`, `geo`, `world`, `elections`, `hist` |
| [`jjenci/histopos`](https://github.com/jjenci/histopos) | la web: lee el esquema ya migrado, escribe `analysis.*` y encola en `ops.job` |

- El reparto de escritura lo impone la BD con el rol `app_web` (migración 148):
  [`docs/rol-app-web.md`](docs/rol-app-web.md).
- Lo que cada lado puede dar por hecho (vistas materializadas del catálogo, niveles por
  cartografía, geometría a varias resoluciones, traducciones, cola de trabajos…) está en
  [`docs/contrato-bd.md`](docs/contrato-bd.md), con la migración que introdujo cada punto.
- Una migración aplicada no se reescribe. La versión vigente se consulta con
  `docker compose run --rm migrate version`.

## Puesta en marcha

Requisitos: Docker con Compose y una instancia de PostgreSQL 16 + PostGIS accesible en la
red Docker `datamaps_net`. Lo normal es levantar antes el stack de la web
([`jjenci/histopos`](https://github.com/jjenci/histopos)), que crea la red y el contenedor
`datamaps-db`.

```bash
cp .env.example .env          # y pon tu DATABASE_URL

# BD NUEVA (vacía): baseline + migraciones + catálogo + geometrías de España.
# `migrate up` a secas sobre una BD vacía NO funciona: ver docs/operacion-bd.md.
DATABASE_URL=postgres://… db/bootstrap.sh

# Migraciones sobre una BD ya inicializada
docker compose run --rm migrate version
docker compose run --rm migrate up
docker compose run --rm migrate down 1

# ETL
docker compose run --rm ingest python -m datamaps_ingest.cli --help
docker compose run --rm ingest python -m datamaps_ingest.cli catalog-validate
docker compose run --rm ingest python -m datamaps_ingest.cli catalog-load

# Series (INE, FMI, Banco Mundial, Eurostat…): un solo camino, una fuente por --source
docker compose run --rm ingest python -m datamaps_ingest.cli series-catalog
docker compose run --rm ingest python -m datamaps_ingest.cli \
    series-ingest --source ine_datos_abiertos --nult 5

# Vigilancia: qué fuentes tocan y por qué (sin red ni escrituras)
docker compose run --rm ingest python -m datamaps_ingest.cli watch --dry-run

# Geometrías y elecciones (dominios con carga propia)
docker compose run --rm ingest python -m datamaps_ingest.cli ingest-geo
docker compose run --rm ingest python -m datamaps_ingest.cli ingest-seccionado
docker compose run --rm ingest python -m datamaps_ingest.cli ingest-elecciones --pais PT

# Worker de la cola (lo que la web encola)
docker compose up -d worker
```

Arrancar desde cero, los pasos opcionales por dominio, las copias de seguridad cifradas
(`ops/backup/`), la restauración y el mantenimiento están en
[`docs/operacion-bd.md`](docs/operacion-bd.md).

## Fuentes y licencias

Dos catálogos en CSV son la fuente de verdad y se cargan en la BD:

| Catálogo | Fichero | Destino |
|---|---|---|
| Fuentes: quién publica, con qué licencia, por qué método | `ingest/catalogs/phase1_spain_sources.csv` | `raw.raw_sources` |
| Series: qué se ingiere de cada fuente y a qué indicador va | `ingest/catalogs/series_catalog.csv` | `indicadores.fuente_serie` |

Hay adaptadores para organismos estadísticos (INE, Eurostat, Banco Mundial, FMI, BdE,
BCE, BIS, OIT…), cartografía de España (IGN/CNIG, secciones censales del INE), fronteras
históricas (OpenHistoricalMap, Cliopatria, CShapes, Historical Basemaps), Wikidata y
resultados electorales oficiales de seis países. Los países y divisiones del mundo
(geoBoundaries, Natural Earth) llegan de un proyecto aparte
([`docs/world-dataset.md`](docs/world-dataset.md)). El criterio de cada fuente y sus trampas
están en [`docs/fuentes-datos.md`](docs/fuentes-datos.md) y en los `docs/ingesta-*.md`.
Añadir una fuente de series es implementar un protocolo corto
(`fetch`, `parse`, `admitir`) y dar de alta sus filas en los dos catálogos, **con su
licencia**: sin ella la ingesta se detiene antes de escribir nada.

**Este repositorio no contiene los datos de las fuentes**: se descargan al ingerir. Lo
único de terceros que viaja en el repo son recortes mínimos para los tests y algunos
catálogos derivados, cada uno con su atribución en [`CREDITS.md`](CREDITS.md).

## Tests y CI

```bash
cd ingest
pip install -e ".[dev]"
ruff check .
pytest -q                     # sin red ni BD: adaptadores, parsers y reglas con fixtures
DATAMAPS_TEST_DSN=postgres://… pytest -q     # además, los tests contra una BD de pruebas
```

La CI (`.github/workflows/ci.yml`) tiene dos trabajos: `ingest` (linter y tests) y
`bd-desde-cero`, que levanta un PostGIS vacío, ejecuta `db/bootstrap.sh --ci`
(baseline → migraciones → catálogo → geometrías), corre una selección de tests con BD y los de
`ops/` (copias, restauración y mantenimiento contra un Postgres efímero) y comprueba que
la última migración tiene `down`. Toda migración nueva tiene que pasar sobre el baseline
sin datos.

## Estructura

| Ruta | Qué hay |
|---|---|
| `ingest/datamaps_ingest/` | el paquete: CLI (`cli.py`), tubería común (`pipeline.py`), adaptadores (`sources/`), cola y worker (`ops.py`, `worker.py`), vigilancia (`vigilancia.py`) |
| `ingest/catalogs/` | catálogos versionados: fuentes, series, calendario de vigilancia, traducciones, curación editorial |
| `ingest/prompts/` | prompts versionados de mapeo (la etapa en la que un modelo propone) |
| `ingest/tests/` | tests y sus fixtures |
| `db/migrations/` | migraciones SQL numeradas (golang-migrate). El **147** está saltado a propósito |
| `db/baseline/` | esquema y semillas congelados a una versión: el punto de partida de una BD vacía |
| `db/bootstrap.sh` | la secuencia única para levantar una BD desde cero |
| `ops/backup/`, `ops/mantenimiento/` | copias diarias cifradas, restauración, simulacro mensual y VACUUM por visibilidad |
| `scripts/` | verificadores de solo lectura (`verify_*.sql`), siembras y cargas puntuales de OHM y Wikidata |
| `docs/` | arquitectura, contrato con la web, operación, y una ficha por fuente |

## Documentación

- [`docs/arquitectura-ingesta-normalizacion.md`](docs/arquitectura-ingesta-normalizacion.md): la tubería por etapas.
- [`docs/contrato-bd.md`](docs/contrato-bd.md): lo que la web puede dar por hecho del esquema.
- [`docs/operacion-bd.md`](docs/operacion-bd.md): arrancar desde cero, copias, restauración.
- [`docs/rol-app-web.md`](docs/rol-app-web.md): permisos de la web en la BD.
- [`docs/fuentes-datos.md`](docs/fuentes-datos.md): catálogos, flags de licencia y fuentes.
- [`docs/vigilancia-watcher.md`](docs/vigilancia-watcher.md): detección de cambios en las fuentes.
- [`docs/world-dataset.md`](docs/world-dataset.md): países y divisiones del mundo (`world.*`).
- [`docs/adr-001-registros-nativos-jsonb.md`](docs/adr-001-registros-nativos-jsonb.md): decisión de diseño sobre registros nativos.
- `docs/ingesta-*.md`: una ficha por fuente (INE, FMI, Eurostat, Banco Mundial, BdE, SEPE,
  Hacienda, Maddison, OpenHistoricalMap, Cliopatria, CShapes, Historical Basemaps,
  ChronoAtlas, gobiernos, elecciones).

## Licencia

El **código** de este repositorio se publica bajo la licencia [MIT](LICENSE).

La licencia MIT **no cubre los datos de terceros**: ni los que la ingesta descarga, ni los
recortes de prueba de `ingest/tests/fixtures/`, ni los catálogos derivados de
`ingest/catalogs/`, ni las semillas de `db/baseline/`. Cada uno conserva la licencia de su
fuente; el detalle, con la atribución que exige cada una, está en
[`CREDITS.md`](CREDITS.md). Dos de esos recortes llevan licencias con condiciones propias:
CShapes 2.0 (CC BY-NC-SA 4.0, no comercial) e Historical Basemaps (GPL-3.0).
