# Dataset mundial (`world.*`) — países y regiones con fronteras

Esquema **independiente** del modelo electoral (`geo.*`): no lo toca ni depende de
él. Aporta una base estandarizada de **países y regiones del mundo con sus
fronteras** (geometrías), pensada para usos no electorales y para futuras
ampliaciones multi-país.

Producido por **`worldgeo`**, un proyecto aparte que no forma parte de este repositorio,
multi-fuente y con **puerta de licencia por unidad**. La estructura la crearon las migraciones
`025_world_schema` y `054_world_dataset_unit_admin_area` (esta última porta el modelo
particionado de worldgeo); los datos se cargan aparte (ver más abajo).

## Tablas

| Tabla | Contenido |
|-------|-----------|
| `world.source` | Fuentes de datos con su licencia y atribución (obligatorias). |
| `world.dataset_unit` | **La partición `(fuente, país, nivel)`**: licencia, `license_class`, atribución, año representado y estado (`pendiente` → `descargado` → `cargado`; `excluido`, `error`). `iso3 NULL` = unidad global. |
| `world.country` | ADM0 canónico por ISO 3166-1 (alpha-2/alpha-3/numérico + nombres es/en). |
| `world.country_boundary` | Geometría de país **por fuente** (`MultiPolygon, 4326`), con su `dataset_unit_id` y la columna generada `geom_simple`. |
| `world.admin_area` | **ADM1..ADM5 unificados** con `level`, `parent_id` (contención espacial) y `geom_simplificada` persistida. Sustituye a `world.region` y `world.subregion`. |

Geometrías saneadas con `ST_MakeValid` en la carga; todas válidas y `MultiPolygon` 4326.

### Por qué la licencia cuelga de la unidad y no de la fuente

geoBoundaries anuncia CC-BY 4.0, pero **cada fichero hereda la licencia de su fuente
original**: ~36 % del corpus `gbOpen` es copyleft de base de datos (225 ODbL + 33 CC BY-SA).
Como la web **acredita en pantalla** la cartografía que dibuja, el crédito tiene que
viajar a la granularidad en la que se descarga el dato: `(fuente, país, nivel)`.
`license_class` separa `permisiva` de `share_alike`, `no_comercial` y `desconocida`; en
worldgeo esas tres últimas no entran sin decisión explícita, y lo excluido queda anotado
con su motivo en vez de desaparecer sin más.

## Fuentes

| source_id | proveedor | licencia | niveles |
|-----------|-----------|----------|---------|
| `geoboundaries_cgaz` | William & Mary geoLab — [geoBoundaries](https://www.geoboundaries.org) CGAZ | CC-BY 4.0 | ADM0/1/2 (mundial) |
| `natural_earth` | [Natural Earth](https://www.naturalearthdata.com) (NACIS) | Dominio público (CC0) | ADM0/1 (mundial) |

**La clave de `country_boundary` es `(country_id, source_id)`: el mundo se guarda una vez
por fuente y conviven.** No es redundancia: las fuentes no dicen lo mismo (CGAZ va clipado
y trae 198 países; NE trae 238 porque reconoce entidades sin ISO), y la web deja **elegir
al usuario** con qué fronteras dibuja (`GET /api/geom?nivel=pais&fuente=<source_id>`).
Quien añada una fuente aquí la está añadiendo a ese selector: sin licencia y atribución en
`world.source` no debe entrar.

> Atribución (CC-BY 4.0): *Runfola, D. et al. (2020) geoBoundaries: A global database
> of political administrative boundaries.* Almacenada en `world.source.attribution`.

## Carga de referencia

Cifras de una carga completa de ADM0 y ADM1, como orden de magnitud:

- 249 países sembrados (ISO 3166-1).
- 198 fronteras de país (ADM0) de geoBoundaries CGAZ — 198/198 válidas.
- 238 fronteras de país (ADM0) de Natural Earth 1:10m.
- 3.224 regiones (ADM1) de CGAZ en `world.admin_area` — 3.224/3.224 válidas.
- 3 unidades en `world.dataset_unit`: CGAZ ADM0 (198) y ADM1 (3.224), NE ADM0 (238).
- ADM2 (cientos de miles de polígonos) disponible en la fuente; cargar bajo demanda.

## Cómo (re)cargar los datos

Opción A — desde el proyecto `worldgeo` apuntando a esta BD:

```bash
cd worldgeo        # el checkout del proyecto aparte
# DATABASE_URL → BD de datamaps (red datamaps, host=db, puerto interno 5432)
docker run --rm --network datamaps_net \
  -e DATABASE_URL="postgres://datamaps:<PASS>@db:5432/datamaps?sslmode=disable" \
  -v worldgeo_ingest_cache:/app/_cache -v "$PWD/ingest":/app -w /app \
  worldgeo-ingest:latest python -m worldgeo.cli bootstrap --no-adm2
```

Opción B — publicar una fuente concreta desde worldgeo (**la vigente**):

```bash
scripts/push_adm0_a_datamaps.sh natural_earth
```

> El `pg_dump -n world` de worldgeo **sigue sin valer**, aunque los dos esquemas ya
> compartan modelo (allí migración 002, aquí la 054): los ids son autonuméricos de cada BD
> y aquí `country_boundary` lleva encima la columna generada `geom_simple`. El script copia
> catálogo + **unidad** + ADM0 casando por ISO-3, y se niega a correr si esta BD no tiene
> todavía `world.dataset_unit`.

## Consultar

```sql
SELECT c.iso_a2, c.name_es, ST_Area(cb.geom)
FROM world.country c JOIN world.country_boundary cb ON cb.country_id = c.id
ORDER BY c.name_es;

-- Regiones (ADM1) de un país
SELECT a.name FROM world.admin_area a
JOIN world.country c ON c.id = a.country_id
WHERE c.iso_a2 = 'ES' AND a.level = 1 ORDER BY a.name;

-- Qué se ha cargado, con qué licencia y en qué estado
SELECT source_id, coalesce(iso3, 'ALL') AS ambito, level, license, license_class,
       status, feature_count
FROM world.dataset_unit ORDER BY source_id, level;
```
