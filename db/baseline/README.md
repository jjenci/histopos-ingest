# Baseline del esquema

Punto de partida para levantar una BD de Histopos **desde cero**. Lo usa `db/bootstrap.sh`
(paso 2) y el job `bd-desde-cero` de CI.

## Por qué existe

`migrate up` sobre una BD vacía no llega al final: unas 20 migraciones (042, 045, 046, 081,
085-090, 092, 095-099, 117, 136, 137, 139) leen o asertan sobre **datos que solo carga la
ingesta** (series del INE y del FMI, >350.000 observaciones del WDI, países de worldgeo…).
La 081 además lee `geo.entidad_poblacion`, que no crea nadie hasta la 109. Y la regla del
proyecto es que **una migración aplicada no se reescribe**. Así que se congela el estado que
producen hasta una versión y, de ahí en adelante, `migrate up` aplica las nuevas.

## Qué contiene

| Fichero | Qué es | Quién lo escribe |
|---|---|---|
| `VERSION` | la migración a la que corresponde el baseline | a mano, al regenerar |
| `esquema.sql` | `pg_dump --schema-only` de una BD en esa versión: esquemas, tablas, funciones, triggers, vistas (las materializadas `WITH NO DATA`), solo las 5 extensiones del proyecto | `generar.sh` |
| `privilegios.sql` | solo en un baseline generado por encima de la 148 (hoy no existe): los `GRANT`/`REVOKE`/`ALTER DEFAULT PRIVILEGES` (rol `app_web`), con un bloque inicial que crea NOLOGIN los roles que falten. `esquema.sql` va con `--no-privileges` para cargar en cualquier Postgres | `generar.sh` |
| `semillas.sql` | `COPY` de las tablas de catálogo de `tablas_semilla.txt` (fuentes, licencias, niveles, taxonomía de indicadores, comandos de la cola, partidos, bloques, metamodelo…), más el reajuste de secuencias | `generar.sh` |
| `refrescar_matviews.sql` | primer `REFRESH` de las vistas materializadas, sin `CONCURRENTLY` (sobre una vista sin poblar fallaría) | `generar.sh` |
| `tablas_semilla.txt` | qué tablas viajan y qué columnas se anulan (`tabla:col`): claves hacia datos que no viajan (`document_id`) o ids que crea un trigger (`entity_id`) | a mano |
| `excluir.txt` | objetos de la BD de dev que ninguna migración crea (ParlGov) y que no deben viajar | a mano |
| `generar.sh` | genera los `.sql`; solo lee la BD | — |
| `comprobar_drift.sh` | compara `esquema.sql` con las migraciones (no mira ninguna BD): tablas del baseline que no crea ninguna migración, y al revés; aviso en CI | — |

**No** viajan: datos masivos (`geo.municipio`, `indicadores.observacion`, `world.*`,
`hist.*`…), las particiones que crean `add_*_partition` al ingerir cada elección,
`elections.jurisdiccion` (FK NOT NULL a países que vienen del mundo; `scripts/sembrar_jurisdicciones.sql`
la siembra después), `indicadores.fuente_serie` (la crea `series-ingest` del CSV),
`hist.relation` (`hist-relaciones-load`) ni `schema_migrations` (la crea `migrate force`).

Las tablas «mixtas» (`elections.partido`, `indicadores.indicador`) van tal cual estaban en la
BD de dev al generar, con las ediciones de `/admin`: son irreproducibles y conviene
conservarlas en un arranque nuevo. La fuente de verdad de esas ediciones sigue siendo la
copia de seguridad (`ops/backup/`).

## Regla para migraciones nuevas

Desde el baseline, toda migración tiene que pasar **sobre el baseline sin datos**. CI lo
comprueba en cada PR (job `bd-desde-cero`: baseline → `migrate force` → `migrate up`).

- Sí: DDL, funciones, semillas de catálogo (`INSERT … ON CONFLICT DO NOTHING`), backfills
  que en vacío no hacen nada (como la 081 quiso ser).
- No: `RAISE EXCEPTION` o recuentos sobre datos que carga la ingesta. Eso va a un comando
  del CLI, a `scripts/verify_*.sql` o a un test con BD.

## Regenerar

Desde una máquina de desarrollo, con la BD de dev **exactamente** en `VERSION` y limpia (`migrate version`):

```bash
# 1. pon en VERSION la versión a la que está la BD (p. ej. 160)
# 2. genera (solo lee la BD; ~3 s)
db/baseline/generar.sh
# 3. revisa el drift y decide cada tabla nueva: excluir.txt o migración tipo 109
db/baseline/comprobar_drift.sh
# 4. prueba en una BD vacía
DATABASE_URL=postgres://… db/bootstrap.sh --solo-esquema
```

Cuándo: cuando se acumulen ~20 migraciones por encima (para que CI siga rápido), cuando una
reconciliación cambie el esquema base, o cuando se quieran congelar semillas editoriales
nuevas. Nunca desde la BD de producción. Anota la fecha y la BD de origen en el commit.

Historial:

| VERSION | Fecha | Origen |
|---|---|---|
| 143 | 2026-10-25 | BD de desarrollo, PostgreSQL 16.4 |
