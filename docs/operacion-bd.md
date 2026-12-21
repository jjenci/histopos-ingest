# Operación de la base de datos: arrancar desde cero, copias y restauración

Cómo se levanta una BD de Histopos sin partir de otra, cómo se copia cada noche y cómo se
restaura. Lo que hay que saber antes de tocar nada está en el mapa; el resto son recetas.
Los nombres `datamaps`, `datamaps-db`, `datamaps_net`… son los identificadores internos del
proyecto (BD, contenedores, red) y se usan tal cual en los comandos.

## 1. Mapa

| Pieza | Dónde vive | Quién la escribe |
|---|---|---|
| Postgres (`postgis/postgis:16-3.5-alpine`) | compose de la **web** ([`jjenci/histopos`](https://github.com/jjenci/histopos), servicio `db`, contenedor `datamaps-db`, volumen `datamaps_db_data`) | las migraciones de este repo, la ingesta y la app |
| Esquema (golang-migrate, `db/migrations`) y su baseline (`db/baseline`) | este repo | solo este repo |
| Raw lake (capturas inmutables de las fuentes) | volumen `datamaps-ingest_ingest_cache`, ruta `/app/_cache/raw/<fuente>/…/<sha256>.<ext>` en los contenedores `ingest`/`worker` | la ingesta (`pipeline.registrar_descarga`, `_write_blob`) |
| `world.*` (países y divisiones del mundo) | se carga desde un proyecto aparte, `worldgeo`, que normaliza Natural Earth y geoBoundaries (no forma parte de este repo; ver [`world-dataset.md`](world-dataset.md)) | `worldgeo/scripts/push_a_datamaps.sh` |
| Copias | `BACKUP_DIR` del servidor (solo la última) y un remoto rclone cifrado | `ops/backup/backup.sh` |

Qué se puede volver a generar y qué no:

| Esquema / tabla | ¿Se reconstruye desde fuentes? | Cómo |
|---|---|---|
| `geo.comunidad_autonoma/provincia/municipio` | sí | `ingest-geo` (es-atlas 0.6.0; copia local en `ingest/tests/fixtures/esatlas`) |
| `geo.seccion_censal`, `geo.mesa_electoral` | sí | `ingest-seccionado`, elecciones |
| `geo.entidad*`, `geo.asentamiento*`, `geo.entidad_poblacion` | sí, lento | derivadas de las cargas de geo, mundo, nomenclátor y asentamientos |
| **`geo.entidad_cambio`** y lo editado en `/admin/territorios` | **no** | solo copia |
| `world.*` | sí, si existe worldgeo | `push_a_datamaps.sh natural_earth`, `geoboundaries_cgaz` |
| `indicadores.indicador`, `dataset*`, `dimension*`, `preferencia_dato` | catálogo: viaja en el baseline | ediciones de `/admin` sobre `indicador`: solo copia |
| `indicadores.fuente_serie`, `observacion*` | sí | `series-ingest --source …` por fuente (horas en total) |
| `elections.partido`, `bloque`, `espectro` | catálogo: viaja en el baseline | colores y nombres editados en `/admin`: solo copia |
| `elections.eleccion`, `resultado*`, `censo*` | sí | `ingest-23j`, `ingest-all-congreso`, `ingest-elecciones --pais` |
| `elections.jurisdiccion` | sí, tras el mundo | `scripts/sembrar_jurisdicciones.sql` |
| `hist.*` | sí, lento | `hist-ohm-sync`, `hist-relaciones-load`, `scripts/load_wikidata_*`, `hist-reparto` |
| `hist.linde_editorial` (154) y las filas editoriales de `hist.party/affiliation/party_position/party_ideology` (151-153) | sí | catálogos versionados en el repo (`ingest/catalogs/hist_lindes_editoriales.csv`, `hist_gobiernos.csv`, `hist_partidos.csv`): `hist-lindes-load`, `scripts/load_wikidata_gobiernos.py`. Por eso no van en el dump editorial |
| `hist.equivalencia` y las propuestas de `staging.hist_identidad_propuesta` (160) | lo automático y lo de `catalogs/hist_identidad_revisada.csv`, con los `hist-*-sync` | **no** las propuestas revisadas ni una `revision_humana` escrita a mano, que no está en el catálogo. Van en el dump editorial, pero una equivalencia apunta por uuid y una reingesta los cambia: tras reconstruir se recuperan las propuestas (por su clave estable, y sus candidatos guardan la referencia `wikidata:Q…`/`ohm_relation:N`); una decisión que tenga que durar se escribe en el catálogo |
| `raw.raw_sources` | catálogo: CSV del repo + baseline | estado y licencia editados desde la app: copia |
| **`raw.raw_license_evidence`** añadida desde la app | **no** | copia |
| `raw.raw_documents/snapshots`, `staging.*` | sí, reingiriendo | el raw lake en disco es la otra mitad: copia |
| **`analysis.*`** (vistas guardadas, escenarios) | **no** | solo copia |
| **`ops.job*`**, **`public.audit_log`**, `meta.*` | **no** | solo copia (`meta.campo` se realinea con `meta-sync`) |

## 2. Arrancar una BD desde cero

### Por qué no basta `migrate up`

Unas 20 migraciones leen o asertan sobre datos que solo carga la ingesta (series del INE y
del FMI, más de 350.000 observaciones del WDI, países de worldgeo…) y la 081 lee una tabla
que no crea nadie hasta la 109. Como una migración aplicada no se reescribe, el estado que
producen hasta una versión está congelado en `db/baseline/` y `db/bootstrap.sh` parte de ahí.
Detalle y regla para migraciones nuevas: `db/baseline/README.md`.

### La secuencia (`db/bootstrap.sh`)

Siempre sobre una BD **nueva** (nunca la viva: `datamaps`), creada vacía en el mismo Postgres:

```bash
cd histopos-ingest        # la raíz de este repo
docker exec datamaps-db createdb -U datamaps -T template0 datamaps_nueva
DATABASE_URL=postgres://datamaps:…@datamaps-db:5432/datamaps_nueva db/bootstrap.sh
```

`PSQL`, `MIGRATE` e `INGEST` salen de `DATABASE_URL` (el `psql` por defecto es el del
contenedor `datamaps-db` conectando a esa URL); si das un `PSQL` propio, el paso 0 comprueba
que `current_database()` es la de la URL y para si no.

| Paso | Hace | Si falla, dice |
|---|---|---|
| 0 | conexión, Postgres 16, misma BD que `DATABASE_URL`, lee `schema_migrations` | `PSQL` apunta a otra BD; BD sucia (`dirty`) → `migrate force N` tras revisar; BD por debajo del baseline → no se mezcla |
| 1 | exige BD vacía (se toleran las tablas de extensiones) | lista lo que sobra |
| 2 | carga `esquema.sql`, `privilegios.sql` (si existe), `semillas.sql`, `refrescar_matviews.sql` | qué comprobación no pasa |
| 3 | `migrate force <VERSION>` | versión que devuelve `migrate` |
| 4 | `migrate up` hasta la última | «la migración N aborta sobre el baseline sin datos: viola la regla…» |
| 5 | `catalog-load` (el CSV manda sobre las semillas) | fuente base que falta |
| 6 | `ingest-geo` (`--desde-dir` con `--ci`) | recuento de CCAA/provincias/municipios |
| 7 | `catalogo-refrescar`, `adapters-sync`, `meta-sync --dry-run` (aviso) | — |
| 8 | resumen y pasos opcionales | — |

Es reentrante: sobre una BD ya inicializada salta al paso 4 (migraciones pendientes) y para
ahí; con `--repasar` sigue y repasa catálogo y geometrías (pasos 5-8). Opciones:
`--solo-esquema` (hasta el paso 4), `--ci` (sin red), `--hasta N` (0-8), `--repasar`.

Dónde corre y con qué:

| Entorno | `PSQL` | `MIGRATE` | `INGEST` |
|---|---|---|---|
| Máquina con compose (defecto) | `docker exec -i datamaps-db psql "$DATABASE_URL"` | `docker compose run --rm -T migrate` | `docker compose run --rm -T ingest python -m datamaps_ingest.cli` |
| BD en otro contenedor | `docker exec -i <ct> psql "$DATABASE_URL"` | `docker run --rm --network datamaps_net -v $PWD/db/migrations:/migrations:ro migrate/migrate:v4.17.1 -path=/migrations -database=$URL` | `docker run --rm --network datamaps_net -e DATABASE_URL=$URL -v $PWD/ingest:/app -v $PWD/db:/db:ro -w /app datamaps-ingest:latest python -m datamaps_ingest.cli` |
| CI (`.github/workflows/ci.yml`, job `bd-desde-cero`) | `psql -h localhost …` | binario `migrate` v4.17.1 | `python -m datamaps_ingest.cli` |

Como referencia, contra un postgis vacío tarda entre uno y dos minutos y deja el catálogo de
fuentes, 20 CCAA, 52 provincias y 8.119 municipios.

### Estado mínimo y pasos opcionales

Tras el bootstrap la web arranca y pinta España sin datos. Lo demás, por orden recomendado:

| Paso | Comando | Red | Duración | Necesita antes |
|---|---|---|---|---|
| Secciones censales | `ingest-seccionado` | INE, 65 MB | ~10 min | municipios |
| Mundo ADM0 | `worldgeo/scripts/push_a_datamaps.sh natural_earth` y `… geoboundaries_cgaz` | ninguna (worldgeo-db local) | minutos | proyecto worldgeo levantado |
| Mundo ADM1-5 | `push_a_datamaps.sh geoboundaries_cgaz 1` … | ídem | 10-30 min por nivel | ADM0 |
| Jurisdicciones | `docker exec -i datamaps-db psql -U datamaps -d datamaps -f - < scripts/sembrar_jurisdicciones.sql` y, si se tiene una copia del índice de procedencia (no viene con el repo: ver [`ingesta-elecciones.md`](ingesta-elecciones.md)), `elecciones-fuentes-load` | ninguna | segundos | países en `geo.entidad` |
| Cartografía de España (167) | `docker exec -i datamaps-db psql -U datamaps -d datamaps -f - < scripts/sembrar_ambito_cartografia.sql` | ninguna | segundos | países en `geo.entidad` |
| Niveles por cartografía (169) | `niveles-refrescar`, `niveles-load`, `traduccion-load` y `VACUUM ANALYZE geo.ubicacion_nivel` | ninguna | ~2 min con el mundo ADM1-5 | mundo, secciones (y lo que se quiera ver por niveles) |
| Geometría a varias resoluciones (170) | `resoluciones-refrescar` y `VACUUM ANALYZE geo.frontera_resolucion` | ninguna | ~38 min y 7,4 GB con el mundo ADM1-5 y las secciones (GEOS ≥ 3.12.3: ver [`contrato-bd.md`](contrato-bd.md)) | mundo, secciones (lo que tenga frontera) |
| Una entidad por territorio (171) | `ANALYZE geo.entidad`, `equivalencias-calcular` (candidatas por ISO 3166-2 e IoU; no acepta nada) y `equivalencias-aceptar --pais iso_3166_1_alpha3:USA --criterio iso_3166_2` | ninguna | ~1-2 min | mundo y niveles (169, `niveles-refrescar`) |
| Cobertura del catálogo por ámbito (173) | `catalogo-refrescar` (también tras `niveles-refrescar` o `equivalencias-aceptar`) | ninguna | ~1 min (la vista nueva, ~2 s) | niveles (169) y equivalencias (171) |
| Unidades excluidas de los niveles (174) | `niveles-refrescar --cartografia ign_es` (la de cada cartografía con filas en `geo.ubicacion_excluida`; también tras cambiarlas) | ninguna | segundos | niveles (169) |
| Divisiones al día tras un empuje de worldgeo | `divisiones-resincronizar --dry-run` y, si hay desfasadas, `divisiones-resincronizar` y `catalogo-refrescar` (ver abajo) | ninguna | 20-120 s el recuento; lo demás, según lo desfasado | mundo, niveles (169), resoluciones (170) |
| Fecha de cada observación (176) | copia de `indicadores.observacion`, `fechas-completar` (rellena las `fecha` NULL por lotes; tiene que acabar con 0 nulas) y `VACUUM (ANALYZE) indicadores.observacion` | ninguna | minutos (con 2,6 M filas) | series |
| Población de los asentamientos como serie | `asentamientos-publicar --dry-run` y `asentamientos-publicar` (hace `ANALYZE` de `fuente_serie` y `observacion` y refresca el catálogo) | ninguna | 1-2 min (45.147 filas) | asentamientos (Wikidata), 176 |
| Una fuente de series | `series-ingest --source ine_datos_abiertos` (o `imf_weo_2026_10`) | API | 5-20 min | catálogo |
| Resto de series | `series-ingest --source <id>` por cada fuente de `series-catalog` | API | horas | catálogo |
| Generales | `ingest-23j`, `ingest-all-congreso` | mirror GitHub | 10 min / 1-2 h | secciones (mesas) |
| Nomenclátor | `ingest-nomenclator --zip <ZIP del CNIG bajado a mano: reCAPTCHA>` | — | minutos | municipios |
| Asentamientos | `ingest-asentamientos --fuente wikidata`, `pleiades`, `ohm` | WDQS, Pleiades, Overpass | 14 + 7 + 7 (+16) min | municipios, mundo |
| Histórico | `hist-ohm-sync` (o `--archivo`), `hist-relaciones-load`, `scripts/load_wikidata_*`, `hist-reparto --dataset ggdc_mpd` | Overpass 43 MB, Wikidata | ~40 + 24 min | mundo (`natural_earth` y `geoboundaries_cgaz`), Maddison ingerido |
| Elecciones de otros países | `ingest-elecciones --pais DE/PT/IT/FR/CZ` | oficiales | minutos cada una | jurisdicciones |
| Trabajo humano | `ops/backup/restore-editorial.sh <editorial.dump> datamaps --forzar-produccion` (web y worker parados) | — | minutos | todo lo anterior |

**Tras cada empuje de worldgeo** (`push_a_datamaps.sh`, en el proyecto aparte, que solo escribe
`world.*`): si cambió el padre de alguna división, `geo.*` sigue con el viejo hasta que alguien
pasa `geo.sincronizar_admin_area` y rehace niveles y resoluciones.
`divisiones-resincronizar` lo encadena:

```bash
# 1. recuento, solo lectura: divisiones de world.admin_area cuya posición en una cartografía
#    que sirve su fuente y su nivel (geo.ubicacion_nivel) no cuelga de la entidad de su padre,
#    por fuente, país y nivel
docker compose run --rm ingest python -m datamaps_ingest.cli divisiones-resincronizar --dry-run
# 2. si hay alguna: sincronizar_admin_area por cada (fuente, país, nivel) desfasado, con un
#    COMMIT por tanda; niveles-refrescar de las cartografías de esas fuentes;
#    resoluciones-refrescar de esas fuentes; recuento otra vez (sale con error si no da 0)
docker compose run --rm ingest python -m datamaps_ingest.cli divisiones-resincronizar
docker compose run --rm ingest python -m datamaps_ingest.cli catalogo-refrescar
```

Sin desfase no escribe nada (es idempotente). Las divisiones NUEVAS (sin entidad todavía) no
cuentan como desfasadas: para ellas la tanda se fuerza, p. ej.
`divisiones-resincronizar --fuente geoboundaries_gbopen --iso3 FRA --nivel 4`. Si
`resoluciones-refrescar` se corta, lo anterior queda confirmado y se relanza solo ese comando.

Tiempos de referencia de una carga completa: asentamientos 14/7/7/16 min,
`hist-ohm-sync --archivo` 40 min, `hist-reparto` 24 min.

### Desplegar la 176 (frecuencia y fecha) en una BD con datos

El worker (y `docker compose run ingest`) ejecuta el código del **checkout montado**
(`./ingest` → `/app`), no el de la imagen. El código de la 176
falla sin la migración (`UndefinedTable: indicadores.frecuencia`, al comprobar las
periodicidades antes de descargar) y el de antes carga bien con ella (el trigger copia la
frecuencia de `periodicidad` y pone la fecha que falte). De ahí el orden:

1. Parar el worker (`docker stop datamaps-worker`): que no haya cargas a medias.
2. Copia de `indicadores.observacion` (`pg_dump -Fc -t indicadores.observacion`).
3. `migrate up` (175 y 176). La 176 pide el ACCESS EXCLUSIVE de `fuente_serie` y `observacion`
   con NOWAIT durante 30 s como mucho: si algo (una carga, un autovacuum) retiene `observacion`
   más tiempo, falla y deja `176 (dirty)` con el esquema intacto (todo iba en una transacción):
   `migrate force 175 && migrate up`.
4. Actualizar el checkout (`git pull`).
5. Arrancar el worker.
6. `fechas-completar --dry-run` y `fechas-completar` (tiene que acabar con 0 nulas; si se corta o
   choca con un lock, dice el `--desde-id` para seguir).
7. `VACUUM (ANALYZE) indicadores.observacion`.

Un borde de `trg_observacion_fecha_upd` (ningún comando hace ese UPDATE): si una sentencia cambia
el `periodo` y a la vez pone una `fecha` igual a la que ya tenía la fila, el trigger no ve que la
fecha se haya escrito (es la misma) y la recalcula con el periodo nuevo:
`SET periodo = '2101-T1', fecha = '2101-10-01'` sobre una fila que ya tenía `2101-10-01` deja
`2101-01-01`. Para forzar esa fecha, dos sentencias (el periodo primero, la fecha después).

### Desplegar la 177 (fecha obligatoria y catálogo con periodos tipados) en una BD con datos

Solo SQL: no hay código de la ingesta nuevo, y el de antes carga igual (los triggers de la 176 ya
ponían la fecha). Requiere la 176 y **0 observaciones sin fecha** (`fechas-completar` hecho); si
queda alguna, la migración falla al principio diciendo cuántas, sin cambiar nada (`177 (dirty)`:
`migrate force 176`, `fechas-completar` y otra vez `migrate up`).

1. Parar el worker (`docker stop datamaps-worker`): una carga retiene `observacion` y un
   `catalogo-refrescar` retiene `catalogo_cobertura`, y el último paso de la migración los
   necesita libres.
2. Copias: esquema (`pg_dump -s`) y `pg_dump -Fc -t indicadores.catalogo_cobertura` (1,4 MB). No
   reescribe ninguna fila de `observacion` (el NOT NULL es catálogo).
3. `migrate up`. Por orden: valida el CHECK de la 176 (recorre `observacion` con SHARE UPDATE
   EXCLUSIVE: no frena lecturas ni escrituras), crea y llena la vista nueva con un nombre
   provisional (recorre `observacion` como un refresco del catálogo; la web sigue leyendo la
   vieja) y, al final, en milisegundos, los RENAME y el SET NOT NULL. Para eso espera un hueco:
   cada 10 ms mira en `pg_locks` si alguien retiene `observacion` o lleva más de 20 ms con la
   vista; mientras sea así no intenta nada (ni toma locks ni hace cola: las lecturas siguen
   igual). Con hueco, toma la vista (como mucho 20 ms de cola, detrás de lecturas cortas) y solo
   entonces `observacion` (NOWAIT); si una falla, suelta las dos y vuelve a mirar. El tope es de
   tiempo, **120 s de reloj** desde que empieza ese paso: si no hay hueco, falla diciendo qué
   relación estaba ocupada y por qué pid, y deja `177 (dirty)` con todo como estaba:
   `migrate force 176 && migrate up` cuando acabe lo que la retenía.
4. Arrancar el worker. No hace falta `catalogo-refrescar`: la vista nueva nace con datos (los de
   `observacion` en ese momento; la vieja, `catalogo_cobertura_anterior_177`, se queda con los de
   su último refresco y nadie la vuelve a refrescar).

Comprobar: `observacion.fecha` NOT NULL y sin `observacion_fecha_no_nula`;
`catalogo_cobertura` con 12 columnas y tantas filas como la vieja (si la vieja estaba al día, las
nueve columnas comunes idénticas: `EXCEPT ALL` en los dos sentidos da 0); `catalogo_refresco.ms`
del siguiente `catalogo-refrescar`. Borrar `catalogo_cobertura_anterior_177` es decisión del
dueño (el down de la 177 la recrea con la definición de la 106 si ya no está).

**Regla para la app**: ninguna consulta lee `catalogo_cobertura` con
`SELECT *` ni `c.*`; siempre columnas por su nombre. Con postgres.js y sentencias preparadas, un
cambio del tipo fila de la vista (la 177 añade tres columnas) rompe las conexiones en pipeline: el
verificador de la 177 midió 808 errores y 2 consultas colgadas con `*`, y 0 nombrando columnas.

### Pasos tras ciertas migraciones en una BD con datos

Sobre una BD vacía no hacen falta (el `bootstrap` y los pasos opcionales de arriba los cubren).
En una BD que ya tiene datos, estas migraciones dejan trabajo que no cabe en una transacción
de `migrate` (rellenos por lotes, validaciones sin bloqueo, refrescos); cada comando es
idempotente. El contrato que introduce cada una está en [`contrato-bd.md`](contrato-bd.md).

Tras aplicar la 168 en una BD con datos (con 1,27 M entidades, ~4 min), el relleno de
la clase y la validación de sus restricciones (idempotente: una segunda pasada no toca nada):

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli entidad-clase
docker exec datamaps-db psql -U datamaps -d datamaps -c 'VACUUM ANALYZE geo.entidad'
```

Tras aplicar la 169 en una BD con datos (o tras cargar jerarquía nueva: el mundo, el
seccionado, la gestión de territorios), los niveles; `niveles-load` también tras editar el CSV:

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli niveles-refrescar   # ~2 min
docker compose run --rm ingest python -m datamaps_ingest.cli niveles-load
docker compose run --rm ingest python -m datamaps_ingest.cli traduccion-load
docker exec datamaps-db psql -U datamaps -d datamaps -c 'VACUUM ANALYZE geo.ubicacion_nivel'
```

Tras aplicar la 170 en una BD con datos (o tras cargar fronteras nuevas: el mundo, el
seccionado, unas elecciones con recortes), la geometría a varias resoluciones. Por fuente, de lo
que más lee la web a lo que menos (con GEOS ≥ 3.12.3; tiempos de referencia con
postgis/postgis:16-3.5-alpine); sin `--fuente`, todas seguidas:

```bash
R="docker compose run --rm ingest python -m datamaps_ingest.cli resoluciones-refrescar"
$R --fuente ign_cnig_lineas_limite        # ~1 min
$R --fuente ine_cartografia_seccionado    # ~2 min
$R --fuente natural_earth                 # ~1 min
$R --fuente geoboundaries_cgaz            # ~9 min
$R --fuente geoboundaries_gbopen          # ~24 min (899.000 divisiones: 9 de cada 10 filas)
docker exec datamaps-db psql -U datamaps -d datamaps -c 'VACUUM ANALYZE geo.frontera_resolucion'
docker compose run --rm ingest python -m datamaps_ingest.cli niveles-refrescar   # con_frontera de las subregiones
```

Tras aplicar la 171 en una BD con datos (con `geo.ubicacion_nivel` ya llena: `niveles-refrescar`
antes), las estadísticas de la columna nueva, las candidatas de equivalencia con la validación de
`geo.entidad.canonica_id` (idempotente; nunca acepta nada) y la decisión de EE. UU. (52: los 50
estados, DC y Puerto Rico). La aceptación se repite igual si una recarga borra entidades: sus
equivalencias se van con ellas (ON DELETE CASCADE).

```bash
docker exec datamaps-db psql -U datamaps -d datamaps -c 'ANALYZE geo.entidad'
docker compose run --rm ingest python -m datamaps_ingest.cli equivalencias-calcular   # ~1-2 min
docker compose run --rm ingest python -m datamaps_ingest.cli equivalencias-aceptar --pais iso_3166_1_alpha3:USA --criterio iso_3166_2
docker exec datamaps-db psql -U datamaps -d datamaps -c 'SELECT criterio, pais_iso3, count(*), count(*) FILTER (WHERE aceptada) FROM geo.v_entidad_equivalencia GROUP BY 1, 2 ORDER BY 1, 3 DESC'
```

Tras aplicar la 172 en una BD con datos (7 M observaciones), la validación de la FK de nivel de
`observacion` y `fuente_serie` y del CHECK de `entidad_id` (SHARE UPDATE EXCLUSIVE, uno por
transacción: la web lee y la ingesta escribe mientras tanto) y el NOT NULL de `entidad_id` (con
el CHECK validado no recorre la tabla: ~5 ms de ACCESS EXCLUSIVE, pedido con NOWAIT y
reintentos). Idempotente; no reescribe ninguna fila, así que no hace falta VACUUM. Tiempos de
una copia de la tabla en un Postgres como `datamaps-db`: FK 1-16 s y CHECK 1-14 s (en caché o en
frío), sin que ninguna lectura ni escritura espere.

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli observacion-validar
```

Tras aplicar la 173 en una BD con datos, el primer relleno de la cobertura por ámbito (sin
CONCURRENTLY la primera vez, ~2 s; el resto del catálogo, como siempre, ~1 min). También tras
`niveles-refrescar` o `equivalencias-aceptar`:

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli catalogo-refrescar
```

Tras aplicar la 174 en una BD con datos (o tras cambiar `geo.ubicacion_excluida`), los niveles
de las cartografías con exclusiones; hoy solo `ign_es` (segundos;
quita una fila de `geo.ubicacion_nivel` y deja la 1 de España en 19). Ni VACUUM ni
`catalogo-refrescar`: la 20 del INE no tiene dato ni nada debajo.

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli niveles-refrescar --cartografia ign_es
```

Tras aplicar la 176 en una BD con datos, la fecha de las observaciones que no la tienen (como referencia,
2,6 M anuales): por lotes de 100.000 filas en orden de `id`, un COMMIT por lote, sin bloquear
lecturas (`lock_timeout` de 2 s en cada consulta y reintentos: nunca se queda en la cola de un
lock). Idempotente; si se corta, relanzarlo sigue (o `--desde-id` con el id que dio el último
lote). Al final cuenta las nulas de toda la tabla (tienen que ser 0 para la 177; si no, sale con
error y las lista por etiqueta). Antes, una copia de `indicadores.observacion`; después, VACUUM
(cada fila rellenada deja una versión muerta). El orden de despliegue (worker parado, migración,
checkout, comando) y un borde del trigger de UPDATE, en `docs/operacion-bd.md` («Desplegar la
176»):

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli fechas-completar --dry-run
docker compose run --rm ingest python -m datamaps_ingest.cli fechas-completar
docker exec datamaps-db psql -U datamaps -d datamaps -c 'VACUUM (ANALYZE) indicadores.observacion'
```

La población de los asentamientos (`geo.asentamiento_poblacion`, que carga `ingest-asentamientos
--fuente wikidata`) como serie del catálogo: indicador `poblacion`, nivel
`asentamiento`, expresión `normalizacion=total`, anual, una serie por asentamiento (por su

código vigente del nivel: `P1082.<código>`) y una observación por (asentamiento, año), por
`pipeline.run_ingest` (licencia de la fuente, snapshot del documento del origen, run, entidades
por lotes). Es el único camino de esta serie: no está en `series_catalog.csv` ni en `SOURCES`
(`series-ingest` y la pantalla de procesos no la ofrecen). Crea el dataset y la edición de
`wikidata_asentamientos` si faltan. Una pasada a la vez (candado); cierra como fallido el run que
dejara una pasada cortada. Idempotente: sin cambios en el origen no reescribe ninguna
observación. Si el código vigente de un asentamiento cambia, la pasada publica sus años con el
nuevo y borra sola lo publicado con el viejo (no se pierde nada ni quedan dos series del mismo
lugar); lo que ya no está en el origen (la fila se borró, o el código se cerró) se lista y solo se
borra con `--podar`, con las series que se quedan vacías. La comprobación falla si algún (lugar,
año) tiene más de una observación; los asentamientos sin código vigente se nombran y no se publican. Al acabar
compara lo publicado con el origen y refresca el catálogo. La tabla de origen no cambia (la app
la sigue leyendo por `/api/asentamientos`). Lo publicado no impide fundir asentamientos: la
fusión lo borra con la absorbida (sus cifras pasan a la superviviente) y pide otra pasada.

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli asentamientos-publicar --dry-run
docker compose run --rm ingest python -m datamaps_ingest.cli asentamientos-publicar
```

### El baseline

`db/baseline/` congela esquema y semillas de catálogo a una versión (`db/baseline/VERSION`;
`migrate up` lleva de ahí a la última). Regenerar (`generar.sh`, solo lee la BD)
cuando se acumulen ~20 migraciones por encima, cuando una reconciliación cambie el esquema
base o para congelar semillas editoriales nuevas; nunca desde la BD de producción. Al regenerar por encima
de la 148, los GRANT (rol `app_web`) salen en `privilegios.sql`, que `bootstrap.sh` aplica
tras el esquema (creando antes NOLOGIN los roles que falten). `comprobar_drift.sh` compara las
tablas de `esquema.sql` con las que crean las migraciones (no mira ninguna BD): avisa de las
que están en el fichero y ninguna migración crea (deriva de la BD de desarrollo al generar;
las tres de ParlGov están en `excluir.txt`). **Regla**: toda migración nueva tiene
que pasar sobre el baseline sin datos; CI lo comprueba en cada PR.

## 3. Copias de seguridad

### Qué, cuándo, dónde

| Copia | Qué | Cuándo | Retención remota |
|---|---|---|---|
| Completa | `pg_dump -Fc -Z 6 --no-owner` de `datamaps` **con privilegios** (los GRANT de `app_web`, 148) y las 5 extensiones del proyecto (sin topology/tiger) + `globals-FECHA.sql` (roles, 0600) + `datamaps-FECHA.json` (versión, recuentos de 26 tablas, bytes por esquema, encoding/colación) | diaria 03:30 | 7 diarias + 4 semanales (domingos) |
| Editorial | solo lo irreproducible: `analysis.*`, `ops.*`, `meta.*`, `audit_log*`, `geo.entidad_cambio`, `raw.raw_license_evidence`, `raw.raw_sources`, `elections.partido/bloque/espectro`, `indicadores.indicador`, `hist.equivalencia`, `staging.hist_identidad_propuesta` (sin privilegios: se mezcla sobre una BD que ya tiene los suyos) | diaria | 30 |
| Raw lake | `rclone sync` del directorio `raw/` del volumen `ingest_cache` (contenido direccionado por sha256: solo sube lo nuevo) con `--backup-dir raw-lake-borrados/FECHA` de lo borrado | diaria | espejo + `RETENER_RAW_BORRADOS_DIAS` (30) días de borrados (`rotar_dias`) |

Los recuentos del `.json`, el dump completo y el editorial leen **la misma instantánea**: una
sesión abre `pg_export_snapshot()` y la mantiene hasta acabar los dos `pg_dump --snapshot`.
Así el drill compara fila a fila aunque la cola (`ops.job`) o la app (`audit_log`) escriban
mientras dura la copia.

Local (`BACKUP_DIR`, por defecto `~/backups/datamaps`): solo la última completa y la última
editorial. El resto vive en el remoto. Antes de empezar, `backup.sh` exige el doble del
último dump libre en disco (12 GB la primera vez). `backup.sh` y `drill.sh` comparten
cerrojo (`BACKUP_DIR/.lock`): el que llega segundo espera (1 h la copia, 3 h el drill).

**Destino** (`REMOTE`, por defecto `copias:`): cualquier remoto de rclone. La receta de aquí
usa un bucket privado de Backblaze B2 con una clave de aplicación limitada a ese bucket y,
encima, un remoto `crypt` de rclone (`copias:`) que cifra nombres y contenido; la comprobación de integridad usa `rclone cryptcheck` (hash real a través
del cifrado; `check` solo si el remoto no es crypt, en pruebas).

**Borrar en B2 es ocultar.** `rclone deletefile`/`purge` (rotación) y el `sync` del raw lake
no borran: dejan una versión oculta que sigue ocupando y facturándose. La limpieza la hace una
**regla de ciclo de vida del bucket** (consola de B2 → bucket → *Lifecycle Settings* →
*Custom*): prefijo vacío, `daysFromHidingToDeleting = 7`, `daysFromUploadingToHiding` vacío
(la retención por número de copias la lleva `rotar`). Con esa regla conviene que **la clave
del servidor no tenga `deleteFiles`** (capacidades `listBuckets, listFiles, readFiles, writeFiles`):
ocultar solo necesita `writeFiles`, así que la rotación funciona igual, pero quien robe la
clave del servidor no puede destruir versiones; lo oculto sigue 7 días recuperable desde la consola
(o con `rclone --b2-versions`) y después lo borra B2. No se usa `--b2-hard-delete`.

Coste (~6 $/TB/mes): vivo, unos 60 GB (11 completas × ~5 GB + editoriales + raw lake); oculto
por la regla, ~7 completas × 5 GB = 35 GB más (cada día se oculta una diaria y, los domingos,
una semanal) más lo que el raw lake mueva a `raw-lake-borrados`. En total **~100 GB ≈ 0,60
$/mes**; con 30 días de gracia en vez de 7 serían ~210 GB ≈ 1,30 $/mes. Descarga gratis hasta
3× lo almacenado.

**La contraseña del `crypt` es el punto único de fallo**: sin ella las copias son ruido. Vive
en `~/.config/rclone/rclone.conf` (0600) del servidor **y** en un gestor de contraseñas. Nunca
en el repo ni en ningún fichero en claro.

### Ficheros (`ops/backup/`)

| Fichero | Hace |
|---|---|
| `backup.sh [--local] [--sin-raw-lake]` | la copia diaria entera: espacio → instantánea → recuentos y dumps → sha256 → subida → `cryptcheck` → rotación → raw lake (y sus borrados a 30 días) → limpieza local. Idempotente por día; cerrojo compartido con el drill; `OnFailure` + healthchecks |
| `restore.sh <dump\|--desde-remoto FECHA\|ultimo> <bd> [--forzar-produccion] [--simular]` | crea `<bd>` desde `template0` con el encoding/colación del origen, crea NOLOGIN los roles que el dump necesita y falten, `pg_restore -j 2 --exit-on-error` (con los GRANT), `VACUUM ANALYZE` (con `ANALYZE` solo, el mapa de visibilidad quedaba a cero y los index-only scans leían el heap), compara recuentos con el `.json` del día. Si `<bd>` ya existe (`--forzar-produccion`), restaura en `<bd>_nueva` y solo si cuadra intercambia: la vieja queda en `<bd>_anterior`. `--simular` solo comprueba las guardas e imprime el plan |
| `drill.sh [FECHA]` | el simulacro: baja del remoto → `datamaps_drill` → versión, recuentos, consulta espacial → `DROP` → línea `OK` en `drills.log` (o `FALLO`, falle lo que falle) |
| `restore-editorial.sh <editorial.dump> <bd> [--forzar-produccion] [--simular]` | sobre una BD reconstruida, en una sola transacción: vacía (sin `CASCADE`) y copia las tablas de la app y `audit_log`; fusiona `ops.job`/`job_log` sin pisar los jobs de la reingesta (de ellos cuelgan runs y observaciones); mezcla por clave primaria los catálogos editados; devuelve las decisiones humanas de identidad (160: las propuestas revisadas por su clave estable, fuente, unidad, tipo y candidatos; las equivalencias `revision_humana` solo si sus uuid siguen existiendo, y avisa de las que no: lo del catálogo lo repone la carga); pone las secuencias al día. Sobre `datamaps`, las mismas guardas que `restore.sh` |
| `instalar-vps.sh [--sin-drill]` | comprueba prerrequisitos (rclone, remoto, env 0600, linger, docker) e instala los timers |
| `lib.sh`, `datamaps-backup.env.example`, `systemd/*`, `tests/*_test.sh` | comunes, configuración, unidades y los tests (corren en CI sin BD): rotación, lectura de la configuración, guardas de `restore.sh`/`restore-editorial.sh` y `FALLO` del drill con `docker`/`rclone` de mentira; `restauracion_pg_test.sh` levanta un Postgres efímero propio (docker) y prueba de verdad el editorial y el intercambio de `restore.sh` |

### Instalar en el servidor (una vez, con el usuario que ejecuta Docker)

```bash
# 1. rclone (binario, sin root)
curl -fsSL https://downloads.rclone.org/rclone-current-linux-amd64.zip -o /tmp/rclone.zip
unzip -j /tmp/rclone.zip '*/rclone' -d ~/.local/bin && chmod 755 ~/.local/bin/rclone
# 2. remotos: B2 (clave de aplicación SOLO del bucket de copias, sin deleteFiles:
#    listBuckets,listFiles,readFiles,writeFiles) y crypt encima. En la consola de B2, la
#    regla de ciclo de vida del bucket: daysFromHidingToDeleting=7 (ver «Borrar en B2 es ocultar»)
rclone config create b2-copias b2 account=<keyID> key=<applicationKey>
rclone config create copias crypt remote=b2-copias:<bucket> filename_encryption=standard directory_name_encryption=true
#    (pide la contraseña: generarla larga, guardarla en el gestor de contraseñas ANTES de seguir)
rclone lsd copias: && chmod 600 ~/.config/rclone/rclone.conf
# 3. configuración y healthchecks (check «datamaps-backup», periodo 1 día, gracia 3 h)
cp ~/datamaps-ingest/ops/backup/datamaps-backup.env.example ~/.config/datamaps-backup.env
chmod 600 ~/.config/datamaps-backup.env && $EDITOR ~/.config/datamaps-backup.env   # HC_URL, RAW_LAKE_DIR
#    (KEY=valor y los comentarios en su propia línea: systemd lee el mismo fichero y no los quita)
docker volume inspect datamaps-ingest_ingest_cache --format '{{.Mountpoint}}'      # → RAW_LAKE_DIR=<eso>/raw
# 4. timers (las unidades systemd esperan el checkout en ~/datamaps-ingest)
~/datamaps-ingest/ops/backup/instalar-vps.sh
# 5. primera copia a mano
systemctl --user start datamaps-backup.service && journalctl --user -u datamaps-backup -f
rclone lsl copias:diarias
```

### Ver que va bien

```bash
systemctl --user list-timers 'datamaps-*'        # próxima ejecución
journalctl --user -u datamaps-backup -n 50        # último log
tail ~/backups/datamaps/backup.log                # histórico corto
rclone lsl copias:diarias; rclone lsl copias:editoriales; rclone size copias:raw-lake
```

healthchecks.io (plan gratuito) avisa por correo si el ping diario no llega en 3 h: cubre
el script que falla **y** el timer que no se dispara (linger perdido, por ejemplo).
`datamaps-backup-fallo.service` le manda además las últimas 40 líneas del journal.

## 4. Restaurar

### Completa (lo normal)

```bash
# en otra BD del mismo Postgres, bajando del remoto (prueba el camino entero)
ops/backup/restore.sh --desde-remoto ultimo datamaps_restaurada
# desde un fichero local
ops/backup/restore.sh ~/backups/datamaps/datamaps-AAAA-MM-DD.dump datamaps_restaurada
# promocionarla a producción: parar lo que escribe (los que existan en esa máquina), cortar
# las conexiones que queden (adminer, un ingest a mano…) y renombrar
docker stop datamaps-web datamaps-web-prod datamaps-worker
docker exec datamaps-db psql -U datamaps -d postgres -v ON_ERROR_STOP=1 \
  -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('datamaps', 'datamaps_restaurada') AND pid <> pg_backend_pid()" \
  -c "ALTER DATABASE datamaps RENAME TO datamaps_rota" \
  -c "ALTER DATABASE datamaps_restaurada RENAME TO datamaps"
docker start datamaps-web datamaps-web-prod datamaps-worker
# datamaps_rota se borra a mano cuando la restaurada esté comprobada
# o, directamente sobre producción (con lo de arriba parado): restaura en datamaps_nueva,
# comprueba y, si cuadra, intercambia; la vieja queda en datamaps_anterior
ops/backup/restore.sh --desde-remoto ultimo datamaps --forzar-produccion
```

Con `--forzar-produccion` sobre una BD que ya existe, `restore.sh` no la toca hasta el final:
restaura en `<bd>_nueva` (si quedó una de un intento fallido, la rehace), comprueba versión y
recuentos y, solo si cuadran, cierra las conexiones a `<bd>` (`ALLOW_CONNECTIONS false` y
`pg_terminate_backend`) e intercambia las dos con dos `ALTER DATABASE … RENAME` en una
transacción. La vieja queda como `<bd>_anterior` y **se borra a mano** cuando la nueva esté
comprobada (`DROP DATABASE datamaps_anterior`); mientras exista, otro `restore.sh` sobre esa BD
no empieza. Si el `pg_restore` o la comprobación fallan, `<bd>` sigue como estaba y
`<bd>_nueva` queda para mirarla. Disco: durante la restauración conviven las dos (~2 × 12 GB).

`restore.sh` lee todos los argumentos antes de nada y, si el destino es `datamaps` (`DB_NAME`),
exige `--forzar-produccion` **y** `datamaps-web`, `datamaps-web-prod` y `datamaps-worker`
parados, en los dos modos (fichero y `--desde-remoto`) y con las opciones en cualquier orden;
si `docker ps` falla, no sigue. Prueba las guardas con `--simular`. Si el `.json` del día está
al lado del dump, compara los recuentos y la versión de `schema_migrations` y sale 1 si no
cuadran. En un Postgres nuevo crea `app_web` NOLOGIN para que entren sus GRANT: el LOGIN y la
contraseña se dan a mano (`docs/rol-app-web.md`).

Disco: dump (~5 GB) + BD restaurada (~12 GB). `drill.sh` no arranca si en `BACKUP_DIR` no
queda libre el tamaño de la BD de producción más el del último dump. CPU: `-j 2`
(`RESTORE_JOBS`), pensado para un servidor de 2 vCPU. Como referencia, un dump de 5 GB
(7 M de observaciones, BD restaurada de 12 GB) son unos 63 min de `pg_restore` más 7 de
VACUUM ANALYZE.

### Solo el trabajo humano, sobre una BD reconstruida

Cuando no hay copia completa utilizable pero sí la editorial, o cuando se quiere una BD
limpia reingiriendo desde fuentes:

1. `db/bootstrap.sh` y los pasos opcionales de § 2 que hagan falta.
2. Con `datamaps-web`, `datamaps-web-prod` y `datamaps-worker` parados:
   `ops/backup/restore-editorial.sh datamaps-editorial-FECHA.dump datamaps --forzar-produccion`.

Todo lo que escribe en las tablas de `datamaps` va en **una transacción**: si algo falla, la
BD queda como estaba. Las tablas de la app (`analysis.*`, `geo.entidad_cambio`, `audit_log`)
se vacían con `TRUNCATE` **sin** `CASCADE`: si una migración nueva añade una FK hacia ellas
desde otra tabla, el script aborta en vez de vaciarla también (hay que decidir qué hacer con
ella y añadirla a la lista). `ops.job` y `ops.job_log` no se vacían nunca: de los jobs de la
reingesta cuelgan `staging.normalization_runs` y de estos las observaciones, y un `CASCADE`
se las llevaría. Entran los jobs del dump cuyo id no esté ya (los de la reingesta ganan) y con
su comando en `ops.comando`, y las líneas de log de esos jobs con id nuevo.

Orden de prioridad si hay que elegir qué recuperar: primero `analysis.*`,
`geo.entidad_cambio`, `raw.raw_license_evidence` y `audit_log` (trabajo humano sin otra copia);
después los catálogos editados (`partido`, `bloque`, `espectro`, `indicador`, `raw_sources`);
por último `ops` y `meta`. Lo que `restore-editorial.sh` no cubre: las proyecciones de
`/admin/territorios` sobre `geo.*`/`world.*` (están en `geo.entidad_cambio` como historial,
pero rehacerlas es manual).

## 5. Mantenimiento: autovacuum y VACUUM por visibilidad

Una tabla cargada de una vez (inserciones sin filas muertas) o restaurada solo con `ANALYZE`
se queda con el mapa de visibilidad vacío (`relallvisible = 0`): cada index-only scan vuelve a
leer el heap. El autovacuum tarda en repasarla, o no la repasa nunca.

- **184** pone `indicadores.observacion` (la tabla grande que más se inserta) con
  `autovacuum_vacuum_insert_scale_factor` y `autovacuum_analyze_scale_factor` a 0,02 (el
  defecto es 0,2 y 0,1: con 7 M de filas, esperaba a 1,4 M inserciones). `RESET` en el down.
- `restore.sh` hace `vacuumdb --analyze` (VACUUM ANALYZE), no `--analyze-only`.
- Para lo que ya está así, `ops/mantenimiento/vacuum-visibilidad.sh` (psql dentro de
  `datamaps-db` por el socket, como `ops/backup/`; `DB_CONTAINER`, `DB_USER`, `DB_NAME`):

```bash
# 1. lista (no toca nada): tablas de más de 20 MB (UMBRAL_MB) con relallvisible < 50 % de
#    relpages, de la más pequeña a la más grande, con su tamaño total
ops/mantenimiento/vacuum-visibilidad.sh
# 2. una tabla cada vez, empezando por la más pequeña, y la lista otra vez entre una y otra
ops/mantenimiento/vacuum-visibilidad.sh --aplicar geo.entidad_poblacion
```

`--aplicar` hace `VACUUM (ANALYZE)` (**nunca `FULL`**: no reescribe la tabla ni bloquea
lecturas ni escrituras) con `lock_timeout` 10 s, `vacuum_cost_delay` 2 ms y
`vacuum_cost_limit` 2000. No arranca si hay sesiones esperando un bloqueo o si ya hay otro en
marcha, y se cancela solo (`pg_cancel_backend` de su propia sesión) si una sesión se pone a
esperar detrás de él: una migración nunca queda en cola tras un VACUUM. Repetirlo es seguro. El
nombre se valida contra el catálogo; al VACUUM llega el identificador del catálogo, no el texto
del argumento. Test con un Postgres efímero: `ops/mantenimiento/tests/vacuum_visibilidad_test.sh`
(corre en CI).

## 6. Restauraciones verificadas

Cada drill (automático, primer domingo de mes) o restauración a mano deja una línea `OK` o
`FALLO` en `BACKUP_DIR/drills.log` con la fecha, la copia, la duración y lo comprobado
(versión de `schema_migrations`, recuentos de las 26 tablas del `.json` del día, extensiones,
vistas materializadas y una consulta espacial de humo). Ese fichero es el registro de cada
instalación: una copia que nunca se ha restaurado no cuenta como copia.

## 7. Qué no cubre

- Alta disponibilidad ni PITR/WAL: con un dump diario se asume perder hasta 24 h; si deja de
  ser asumible, `wal-g` o `pgBackRest` sobre el mismo bucket.
- Las BD de desarrollo: se rehacen desde una copia o con `db/bootstrap.sh`.
- `worldgeo` (proyecto aparte que alimenta `world.*`) y su BD: tiene que llevar su propia copia.
- El servidor entero (sistema, otros contenedores): fuera de alcance aquí.
