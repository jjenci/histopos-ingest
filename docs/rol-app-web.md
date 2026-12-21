# Rol `app_web`: la barrera de escritura de la web, en la BD

Desde la migración **148** la web ([`jjenci/histopos`](https://github.com/jjenci/histopos)) puede conectarse con su propio rol
de Postgres, `app_web`, en vez de con el de la ingesta. Lo que la app puede escribir
deja de depender solo de `web/lib/ingesta/sqlBuilder.ts`: un `INSERT` en
`indicadores.observacion` desde la conexión de la app falla en Postgres con **42501**
(`insufficient_privilege`). La barrera de código se queda como defensa en profundidad.

- La ingesta y el worker siguen con su rol; esto solo recorta a la web.
- Nada de `SUPERUSER` ni `BYPASSRLS`. Sin Row Level Security (no hay usuarios todavía).
- La migración crea el rol **sin LOGIN y sin contraseña**: eso se da a mano (abajo).
- **147: número saltado a propósito, no usar.** Estuvo reservado y no se usó.
  Reutilizarlo desordenaría las BD que ya estén en la 148.

## Matriz de permisos

Lectura: `USAGE` y `SELECT` en todas las tablas, vistas y vistas materializadas de
`analysis`, `elections`, `geo`, `hist`, `indicadores`, `meta`, `ops`, `raw`, `staging`,
`world` y `public`, también para las tablas que se creen después (`ALTER DEFAULT
PRIVILEGES` del rol que migra). Ningún `CREATE` en ningún esquema; ningún `TRUNCATE`,
`REFERENCES` ni `TRIGGER`; ningún `setval`.

Escritura (inventario hecho con `grep` de `INSERT`, `UPDATE`, `DELETE`, `REFRESH`,
`FOR UPDATE`, `nextval` y llamadas a funciones sobre el código de la web cuando se
escribió la 148; las líneas son de ese momento):

| Objeto | Permiso de `app_web` | Origen en la app |
|---|---|---|
| `analysis.saved_view`, `escenario`, `escenario_version` (y futuras de `analysis`) | INSERT, UPDATE, DELETE; USAGE en sus secuencias | `lib/queries.ts:2279-2406` |
| `meta.registro` | INSERT, UPDATE, DELETE | `lib/ingesta/queries/meta.ts:236`, `lib/ingesta/sqlBuilder.ts:334,369,373` |
| `meta.campo` | INSERT, UPDATE, DELETE | `meta.ts:335,354,362` |
| `meta.objeto`, `meta.tipo_relacion` | INSERT, UPDATE | `meta.ts:281,297`, `lib/ingesta/queries/relaciones.ts:265,281` |
| `ops.job` | INSERT (`comando, args, origen, solicitado_por, dedupe_key`), UPDATE (`cancel_solicitado`) | `lib/ingesta/queries/jobs.ts:96,133` |
| `raw.raw_sources` | UPDATE (`ingestion_status, license, updated_at`) | `lib/ingesta/queries/fuentes.ts:231` |
| `raw.raw_license_evidence` | INSERT (`source_id, evidence_url, observed_at, license_name, license_text, attribution_text, captured_by`) | `fuentes.ts:265` |
| `staging.unmapped_raw_records` | UPDATE (`reviewed`) | `lib/ingesta/queries/revision.ts:78,92` |
| `public.relationships` | INSERT (`from_entity_id, to_entity_id, rel_type, valid_from, metadata`), UPDATE (`valid_to`), DELETE | `relaciones.ts:219,241,254`, `queries.ts:4777-4786` |
| `public.entities` | INSERT (`entity_type`) | triggers `entities_auto_register` y `meta.registro_auto_register` |
| `public.audit_log` | INSERT (`table_name, operation, entity_id, changed_by, old_data, new_data`) | trigger `audit_log_trigger` |
| `elections.partido` | INSERT (`id, sigla, nombre, color_hex, canonico_id`), UPDATE (`sigla, nombre, color_hex, canonico_id, deleted_at`) | `queries.ts:4415-4451` (con `nextval('elections.partido_id_seq')`) |
| `elections.partido_historia` | INSERT (`partido_id, nombre, color_hex`), UPDATE (`valid_to`) | trigger `partido_historia_track` |
| `elections.bloque` | INSERT (`id, label, color_hex, orden`), UPDATE (`label, color_hex, orden`), DELETE | `queries.ts:4472-4503` |
| `elections.espectro` | INSERT (`familia, bloque_id, valid_from`), UPDATE (`bloque_id, valid_to`), DELETE; el `UPDATE` cubre el `SELECT … FOR UPDATE` | `queries.ts:4529-4562` |
| `elections.eleccion` | UPDATE (`denominacion, fecha, tipo, source_id, deleted_at`) | CRUD genérico de `/ingesta/datos` |
| `indicadores.indicador` | INSERT (`codigo, nombre, unidad_defecto, descripcion` y, desde la 161, `magnitud, agregacion, peso_indicador, peso_dimensiones, peso_hereda`), UPDATE (`nombre, unidad_defecto, descripcion` + las cinco de la 161), DELETE | `queries.ts:4590-4617` y CRUD genérico; la regla de agregación la escribirá `/admin` (fase 1, paso A5). `regla_agregacion_expresion` (161), las columnas de regla de `dimension_valor`, `expresion_destacada` y `orden_destacado` (163) solo se leen |
| `geo.nacion` | UPDATE (`nombre`) | `queries.ts:4681` |
| `geo.comunidad_autonoma` | UPDATE (`nombre, codigo, deleted_at`) | `queries.ts:4684` y CRUD genérico |
| `geo.provincia` | UPDATE (`nombre, escanos_congreso, ca_id, codigo_ine, deleted_at`) | `queries.ts:4689-4690,4769` y CRUD genérico |
| `geo.municipio` | UPDATE (`nombre, poblacion, provincia_id, deleted_at`) | `queries.ts:4694-4695,4771` y CRUD genérico |
| 14 funciones `geo.gestion_*` | EXECUTE (solo `app_web` y el dueño; revocado a PUBLIC) | `lib/territorios/gestion.ts`, `queries.ts:4761` |
| `world.refrescar_subregiones()` | EXECUTE | sustituye al `REFRESH` de `lib/territorios/gestion.ts:40` |

Secuencias con `USAGE`: `meta.objeto_id_seq`, `meta.campo_id_seq`,
`meta.tipo_relacion_id_seq`, `ops.job_id_seq`, `raw.raw_license_evidence_id_seq`,
`public.audit_log_id_seq`, `elections.partido_id_seq`, `elections.partido_historia_id_seq`
y las de `analysis` (hoy ninguna: sus claves son uuid).

Nunca: `indicadores.observacion` ni ninguna tabla de hechos, `geo.entidad*`, `world.*`,
`hist.*`, columnas `id`, `entity_id` o `geom` de `geo.*`, ni `ops.job.estado` y demás
columnas del worker.

### Fronteras históricas de otras fuentes (160): la web lee, no escribe

La capa de fuentes con interpretación propia (Cliopatria, Historical Basemaps, CShapes 2.0,
ChronoAtlas) no añade **ninguna** fila a la matriz de escritura. Los escribe solo la ingesta
(`hist-*-sync`, `ingest/datamaps_ingest/hist_fuentes.py`); una decisión de identidad la toma una
persona por SQL, no la web. Con `app_web`, cualquier `INSERT`/`UPDATE` sobre ellos da 42501.

| Objeto | Qué es | `app_web` |
|---|---|---|
| `hist.v_interpretacion_licencia` | licencia, permisos, atribución, aviso, versión, `no_comercial`, `share_alike`, `modo_temporal` de cada interpretación con fuente propia. Lo primero que hay que leer: sin ella no se puede enseñar una capa | SELECT |
| `hist.shape_de(interpretacion, fecha)`, `hist.instantanea_en(interpretacion, fecha)` | lo que se pinta de UNA interpretación (función de lectura, invoker) | EXECUTE (el de `PUBLIC`) |
| `hist.v_shape_interp`, `hist.v_tie_interp`, `hist.v_name_interp`, `hist.v_entity_code_interp`, `hist.v_polity_interp` | las tablas de `hist.*` con su interpretación en `interpretacion`. Hay que filtrar SIEMPRE por una: leer varias a la vez es mezclar licencias | SELECT |
| `hist.v_polity`, `hist.v_shape_base` | solo la interpretación por defecto. `hist.polity` tiene también las unidades de cada fuente: para recorrer «todas las entidades» se lee `hist.v_polity` | SELECT |
| `hist.interpretacion_fuente`, `hist.equivalencia`, `hist.fuente_informe` | la política de licencia, la identidad entre una unidad y una polity por defecto, y qué pasó con cada fila de cada fuente | SELECT |
| `staging.hist_identidad_propuesta`, `staging.hist_cruce` | dudas de identidad para revisión humana y cruces de terceros con su licencia | SELECT |

Como lo demás, entran por `ALTER DEFAULT PRIVILEGES` de la 148; la 160 repite el `GRANT SELECT`
para las BD cuyo rol que migra sea otro. `hist.cobertura_anual` se recrea en la 160 y conserva
su `SELECT`; refrescarla sigue siendo cosa de la ingesta.

### Las funciones de gestión de territorios (132) como SECURITY DEFINER

Las 14 entradas que llama la app (`gestion_crear`, `editar`, `codigo_poner`,
`codigo_cerrar`, `mover`, `cerrar`, `eliminar`, `reespejar`, `frontera_poner`,
`frontera_editar`, `frontera_borrar`, `frontera_copiar`, `frontera_derivar`,
`frontera_transferir`) corren como su dueño, con `search_path = geo, world, public,
pg_temp`. Así `app_web` no necesita escribir `geo.entidad*` ni `world.*`. Las auxiliares
(`gestion_espejar`, `gestion_registrar`…) siguen siendo invoker: llamadas desde una
definer heredan su identidad, y llamadas sueltas por `app_web` fallan al escribir.
`gestion_contrapartes` (la usa `lib/territorios/consulta.ts`) solo lee y sigue invoker.

**Invariante:** `app_web` nunca escribe en `geo.entidad*`. El SQL dinámico de esas
funciones (`EXECUTE format('UPDATE %s …', c.tabla)`) toma la tabla de
`geo.gestion_contrapartes`, que sale de `geo.entidad`, y además la filtra contra una
lista cerrada. Si algún día se le da escritura en `geo.entidad*`, hay que revisar esto
antes. Una migración que haga `CREATE OR REPLACE FUNCTION` sobre cualquiera de las 14
debe repetir `SECURITY DEFINER SET search_path = …` (lo vigila `test_rol_app_web.py`).

Dentro de una definer `current_user` es el dueño, así que:

- `geo.entidad_cambio.usuario` pasa a `DEFAULT session_user`: guarda `app_web` (o quien
  conecte), no el dueño.
- `public.audit_log.changed_by`, que escribe `audit_log_trigger` con `current_user`,
  guarda el dueño en los cambios hechos a través de `geo.gestion_*` y `app_web` en los
  directos. Para saber quién hizo una gestión, la fuente es `geo.entidad_cambio`.

### Triggers

`entities_auto_register`, `meta.registro_auto_register`, `audit_log_trigger` y
`partido_historia_track` no son definer y usan nombres sin esquema (resueltos por el
`search_path` por defecto, que acaba en `public`). Corren como `app_web` cuando la app
toca la tabla, y por eso `app_web` tiene `INSERT` en `entities`, `audit_log` y
`partido_historia`. Las acciones de las claves foráneas (`ON DELETE …`) corren como el
dueño de la tabla y no necesitan nada.

## Alta del LOGIN (fuera de las migraciones)

Un rol con contraseña no se puede versionar. Tras `migrate up`, una vez por BD (el rol
es global del clúster: en un clúster con varias BD basta una vez):

```sh
APP_WEB_PASSWORD=$(openssl rand -hex 24)   # guárdala en el gestor de secretos
printf "ALTER ROLE app_web LOGIN PASSWORD :'pw';\n" \
  | docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -v pw="$APP_WEB_PASSWORD"
```

La contraseña va por stdin y por variable de psql: no aparece en `ps` ni en el
historial del servidor. El DSN de la web queda
`postgres://app_web:<pw>@datamaps-db:5432/datamaps`, en la variable `DATABASE_URL_WEB`
del compose de la app (si no está, la web sigue con `DATABASE_URL`).

En una BD levantada con `db/bootstrap.sh` (BD desde cero) hay que repetir este paso.

Un `migrate up` repetido no quita el LOGIN (la 148 solo fuerza `NOSUPERUSER
NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS`).

## Cómo se comprueba

- `scripts/verify_app_web.sql`, como el rol que migra, dentro de `BEGIN … ROLLBACK`:

  ```sh
  docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q \
    < scripts/verify_app_web.sql
  ```

  Comprueba la matriz en los dos sentidos (todo lo de arriba está concedido y nada más,
  tabla a tabla, columna a columna, secuencia a secuencia y esquema a esquema), las
  definer y su `search_path`, que no haya otra definer ejecutable por `app_web`, y bajo
  `SET LOCAL ROLE app_web` que las escrituras prohibidas dan 42501 y las permitidas
  funcionan con sus triggers. Avisa (WARNING, no falla) por cada `meta.objeto` editable
  en el que `app_web` no puede actualizar ninguna columna. En verde imprime `OK`.
- `ingest/tests/test_rol_app_web.py`: guardas estáticas sobre las migraciones (corren
  en el CI) y, con `DATAMAPS_APP_WEB_TEST_DSN=postgres://app_web:…@host:5432/bd`,
  la matriz, el 42501 y el verify entero ejecutado desde una conexión `app_web`.
- En la app, `web/lib/__tests__/rolAppWeb.test.ts` (se salta sin
  `DATABASE_URL_APP_WEB_TEST`) llama a las funciones reales de cada ruta de escritura.

## Qué se rompe con `app_web` (y es a propósito)

- Cualquier escritura no inventariada da **42501**. La app la traduce a un 403 que
  nombra a `app_web`. Si aparece una legítima, se añade su `GRANT` en una migración
  nueva y a la matriz de esta página y del verify.
- `REFRESH MATERIALIZED VIEW` directo: solo lo puede hacer el dueño. La app usa
  `world.refrescar_subregiones()` (con reserva al `REFRESH` directo mientras la 148 no
  esté aplicada). Los catálogos de indicadores, `geo.asentamiento_mapa` y
  `hist.cobertura_anual` los refresca la ingesta, nunca la web.

### Decisión pendiente: el CRUD genérico sobre objetos mapeados

`/ingesta/datos` escribe en cualquier `meta.objeto` editable, y hoy hay seis (`ccaa`,
`provincia`, `municipio`, `eleccion`, `partido`, `indicador`). Con `app_web` darán 42501:

- el **alta** de cualquiera de ellos salvo `indicador` (no hay `INSERT` en esas tablas);
- el **cambio** de `id` (`ccaa`, `provincia`) y de `entity_id` (`ccaa`, `provincia`,
  `municipio`, `eleccion`, `partido`): `meta.campo` no los marca como solo lectura.

Opciones: (a) marcar esas columnas `solo_lectura` en `meta.campo` (y `editable = false`
donde no haya alta), para que la UI ni las ofrezca; (b) ampliar los permisos con otra
migración. Por defecto se queda el mínimo privilegio: elegir es del usuario.

## Despliegue sin corte

1. **Ingesta:** `migrate up` (crea el rol `NOLOGIN`; nada cambia para la web).
2. **App:** desplegar la versión que lee `DATABASE_URL_WEB`, sin definirla todavía: sigue
   con `DATABASE_URL`.
3. **BD real:** `ALTER ROLE app_web LOGIN PASSWORD …` (arriba) y `verify_app_web.sql`.
   Lo hace el usuario.
4. **Prueba:** un contenedor temporal de la web en `:3012` con
   `DATABASE_URL_WEB=postgres://app_web:…`, prueba de humo (mapa, explorador,
   `/admin` y `/ingesta`: guardar una vista, editar un partido, encolar y cancelar un job,
   marcar revisadas, una gestión de territorio en simulación).
5. **Cambio:** definir `DATABASE_URL_WEB` en el `.env` de la web y recrear el contenedor.
6. **Rollback:** quitar `DATABASE_URL_WEB` y recrear la web (vuelve al rol de la
   ingesta, sin tocar la BD). Solo después, si hace falta, `migrate down 1`: devuelve las
   funciones a invoker, borra `world.refrescar_subregiones()` y retira los permisos; el
   rol solo se borra si ninguna otra BD del clúster se los tiene.

## Fase 4 (después, con la web ya en `app_web`)

- `DATABASE_URL: ${DATABASE_URL_WEB:?}` en el compose: sin reserva al rol de la ingesta.
- Quitar de `lib/territorios/gestion.ts` la reserva al `REFRESH` directo.
- Revisar con `pg_stat_statements` (filtrando por `userid = 'app_web'::regrole`) que no
  quedan escrituras sin inventariar y recortar lo que sobre.
- `REVOKE TEMP ON DATABASE … FROM PUBLIC` (y dárselo solo a quien lo use).
- `ALTER ROLE app_web SET statement_timeout = '30s'` (o lo que pida la ruta más lenta).
- Un dueño no superusuario para las funciones definer (hoy son del rol que migra, que es
  superusuario: una definer mal escrita hereda todo).
- Si las migraciones pasan a ejecutarse con otro rol, repetir las `ALTER DEFAULT
  PRIVILEGES … FOR ROLE <ese rol>`: las de la 148 solo valen para lo que cree el rol
  que la aplicó.
