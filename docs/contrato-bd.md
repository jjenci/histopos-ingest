# Contrato de la base de datos con la web

Histopos son dos repositorios sobre **una sola base de datos** (PostgreSQL 16 + PostGIS):

- [`jjenci/histopos-ingest`](https://github.com/jjenci/histopos-ingest) (este): dueño del
  esquema (migraciones) y de la ingesta.
- [`jjenci/histopos`](https://github.com/jjenci/histopos): la web, que lee el esquema ya
  migrado y documenta la versión mínima que necesita.

Este documento es la referencia de lo que cada lado puede dar por hecho. Cada punto lleva el
número de la migración que lo introdujo («desde la **N**»): sirve de marca de versión del
contrato. Los pasos que hay que dar a mano tras ciertas migraciones en una BD con datos están
en [`operacion-bd.md`](operacion-bd.md) («Pasos tras ciertas migraciones»); los permisos de la
web, en [`rol-app-web.md`](rol-app-web.md).

Los identificadores técnicos (`datamaps`, `datamaps_net`, `datamaps_ingest`, `DATAMAPS_*`)
son el nombre interno del proyecto y se conservan.

## Reparto y reglas

- **La BD es compartida** (PostgreSQL 16 + PostGIS del stack `datamaps`, red
  Docker `datamaps_net`). Este repo **versiona y aplica las migraciones**
  (`db/migrations/`); la app asume el esquema ya migrado y documenta la versión
  mínima que necesita.
- La ingesta escribe en `raw`, `staging`, `elections`, `indicadores`, `geo`,
  `world`. La app escribe en `analysis.*` y, como **excepción documentada**, su
  `/admin` edita `elections.*`, `indicadores.indicador` y atributos de `geo.*`
  (desde la **132**, también `geo.entidad*` con espejo, siempre a través de las
  funciones `geo.gestion_*`). Desde la **148** ese reparto lo impone la BD con el rol
  `app_web`: matriz completa en [`docs/rol-app-web.md`](rol-app-web.md).
- **El catálogo de indicadores es un derivado que mantiene la ingesta.** Desde la
  migración **050**, el selector de la app se sirve de las vistas materializadas
  `indicadores.catalogo_variante` y `indicadores.catalogo_serie_nivel` en vez de
  recalcularse desde `indicadores.observacion` en cada petición (eran ~16 s de SQL
  por llamada, creciendo con cada fuente ingerida). La app solo las **lee**;
  refrescarlas es obligación de este repo, y `series-ingest` lo hace al terminar.
  Si se publican observaciones por fuera de ese camino, hay que ejecutar
  `catalogo-refrescar` o el selector no verá los datos nuevos.
- **Los textos de las expresiones salen del vocabulario de dimensiones.** Desde la
  migración **145** la app no guarda copia: rotula cada expresión («Per cápita · PPA ·
  precios corrientes · int$») y monta el selector por ejes leyendo
  `indicadores.dimension` (`nombre`, `ausencia_abrev`, `orden`) y
  `indicadores.dimension_valor` (`nombre` = opción del selector, `abrev` = fragmento
  del rótulo, `orden`). Dar de alta un eje o un valor exige rellenar esas columnas;
  si falta, la app imprime la clave o el valor crudos, nunca lo omite.
- **Los textos del catálogo en otro idioma salen de `meta.traduccion`.** Desde la migración
  **159**, una fila por texto (`ambito`, `clave`, `campo`, `idioma`, `texto`, `hash_origen`); sin
  fila, la app cae al español de la tabla de origen. El dueño es
  `ingest/catalogs/traducciones_en.csv`. Ver [Traducciones del catálogo](#traducciones-del-catálogo-159).
- **Cómo se agrega un indicador entre ubicaciones es dato.** Desde la migración **161**,
  `indicadores.indicador` lleva `magnitud` (`extensiva` | `intensiva` | `indice`) y la regla
  `agregacion` (`suma` | `media_ponderada` | `no_agregable`) con su peso (`peso_indicador`,
  `peso_dimensiones`, `peso_hereda`: ejes de la expresión pedida que se copian al peso). Las mismas
  columnas en `indicadores.dimension_valor` (regla que implica un valor de eje, p. ej.
  `moneda=LCU` ⇒ no agregable; NULL = ninguna) y la tabla `indicadores.regla_agregacion_expresion`
  (excepciones por expresión, por `orden`). Precedencia en la app: expresión > veto de eje > eje >
  indicador; sin regla no se agrega. CHECK y triggers validan la coherencia y el vocabulario
  (`indicadores.validar_expresion`). Los valores llegan en la 162 y el NOT NULL en la 164.
- **Los atajos del selector son dato, para cualquier indicador.** Desde la migración **163**,
  `indicadores.expresion_destacada` (`id` global y estable, `indicador`, `dimensiones`, `rotulo`,
  `ayuda`, `orden`): un punto con nombre del espacio de expresiones («PIB PPA per cápita», «RNB per
  cápita (Atlas)», «% migrantes»). El dueño es `ingest/catalogs/expresiones_destacadas.csv`, que
  carga `destacadas-load` (upsert por `id` y borrado de lo que falte; `bootstrap.sh` paso 5); el
  inglés va en `traducciones_en.csv`, ámbito `expresion_destacada`. `indicador.orden_destacado`
  (163) ordena los indicadores que una ficha pública enseña primero (NULL = por recencia).
- **Escenarios y vistas guardadas se distinguen por una columna.** Desde la migración **165**,
  `analysis.escenario.tipo` (`escenario` | `vista`, defecto `escenario`, índice parcial sobre las
  filas vivas) sustituye a la marca `descripcion = 'datamaps:vista'`: la app filtra y escribe por
  `tipo`. La 165 pasa a `vista` las filas con la marca y no la borra (la app de antes sigue
  leyéndola hasta que se despliegue la nueva); el down se la devuelve a toda vista.
- **Las cartografías son catálogo.** Desde la migración **167**, `geo.cartografia` (`id`, `nombre`,
  `proveedor`, `licencia_fuente`, `defecto` —a lo sumo una: `geoboundaries_cgaz`—, `con_fecha`,
  `reserva_id`, `orden`), sus fuentes con las profundidades que aporta cada una
  (`geo.cartografia_fuente`; país = 0, primer nivel bajo el país = 1) y las que admite un ámbito
  (`geo.ambito_cartografia`: España solo `ign_es`). `geo.etiqueta_nivel` sube por la reserva del
  catálogo (`geo.fuentes_de_reserva`) en vez de por el literal CGAZ de la 142. En una BD levantada
  desde el baseline, la fila de España la pone `scripts/sembrar_ambito_cartografia.sql` tras el mundo.
- **Cada entidad dice qué clase de unidad es.** Desde la migración **168**, `geo.entidad.clase`
  (FK a `geo.clase_entidad`: `mundo`, `region_estadistica`, `pais`, `division`,
  `unidad_estadistica`, `circunscripcion`, `mesa`, `asentamiento`, `polity`) sustituye a deducirla
  de `origen_modelo`. La pone el trigger `trg_entidad_clase` en toda alta (los `sincronizar_*`, la
  gestión, los cargadores) con `geo.clase_por_origen(origen_modelo, tipo)`. En una tabla grande la
  168 deja la FK y el `CHECK (clase IS NOT NULL)` sin validar y el relleno lo hace aparte, por
  lotes y sin bloquear lecturas, `entidad-clase` (seguido de `VACUUM ANALYZE geo.entidad`); con
  menos de 100.000 filas (el baseline) lo hace la propia migración.
- **Los niveles son dato, por ámbito y cartografía.** Desde la migración **169**,
  `geo.ubicacion_nivel` materializa la jerarquía de cada cartografía: por entidad, su padre, su
  país, su profundidad declarada (país 0, subregión -1, región -2; un ADM4 sin padre cuelga del
  país en la 4) y su camino desde la raíz; el esqueleto de la ONU (`un_m49`) entra en todas y sus
  regiones son las raíces del mundo. La rehace `geo.refrescar_niveles(cartografía)` por
  diferencia (comando `niveles-refrescar`, una transacción por cartografía; en una BD grande la
  migración no la llena). `geo.nivel_local` pasa a ser por (ámbito, cartografía, profundidad),
  con recuentos (`n_unidades`, `con_frontera`, `area_km2`) y lo curado en
  `ingest/catalogs/niveles_locales.csv` (etiqueta en español, `zoom_min`, `nivel_dato`; comando
  `niveles-load`; el inglés, en `traducciones_en.csv`, ámbito `nivel_local`). Lecturas para la
  web: `geo.niveles_de`, `geo.hijas_de`, `geo.cartografia_de`, `geo.ubicacion_de` (tokens
  `id:N`, `esquema:código`, `nivel:código`) y la vista `geo.v_cartografia_cobertura`.
- **La geometría, a varias resoluciones.** Desde la migración **170**, `geo.frontera_resolucion`
  guarda cada frontera poligonal de `geo.entidad_frontera` simplificada a las tolerancias de
  `geo.resolucion` (0,05 … 0,0002°: todas las que pide la app), con
  `ST_Multi(ST_SimplifyPreserveTopology(geom, t))` desde la cruda, de la más gruesa hasta su
  nativa (la primera que ya no quita puntos, marcada `nativa`, vale para las más finas), ordenada
  por (fuente, resolución, entidad) y con GiST por (fuente, resolución, geom). Es lo que leerá
  `/api/geom` general; `geo.entidad_frontera` sigue sin índice espacial a propósito. La llena por
  lotes `resoluciones-refrescar` (por diferencia: solo las fronteras nuevas; `--rehacer` tras
  cambiar `geo.resolucion`) con las fuentes de las cartografías sin fecha. Si cambia la
  geometría de un polígono, va a `geo.frontera_resolucion_cola` (pendiente; hasta el refresco se
  sirve la anterior), esté calculada o no: así no se pierde el cambio que llega mientras un
  refresco la calcula con la geometría vieja (lo mismo con entidad, fuente o vigencia, que se
  copian a sus filas). Una sentencia que toca 50 fronteras o menos (la gestión de contornos, un
  cargador fila a fila, un upsert de subregiones) las recalcula en el acto, una mayor
  (`sincronizar_admin_area`, una recarga del mundo) no simplifica nada y lo recoge
  `resoluciones-refrescar`.
  La web lee con `geo.geometria_resolucion(fuente, tolerancia, entidades | bbox, fecha)` (la fila
  de esa tolerancia o, si falta, la nativa, en dos pasos; por bbox, las fronteras cuya cruda lo
  toca, como hoy) y pesa con `geo.puntos_resolucion`
  (unidades y vértices por tolerancia, solo índices). Las 23 subregiones M49 de
  `world.subregion_boundary` entran en `geo.entidad_frontera` (origen `world.subregion_boundary`,
  por fuente) y las rehace `world.refrescar_subregiones()`. **Ojo con la GEOS:** la 3.12.0-3.12.2
  (la de `postgis/postgis:16-3.4-alpine`) tumba backends en
  `ST_SimplifyPreserveTopology` (quita de extremos de anillo, GH-1107; arreglado en la 3.12.3), y
  en la BD de la web cada caída reinicia Postgres. Con esa GEOS (`geo.geos_con_fallo()`) el
  comando no arranca salvo con `--geos-con-fallo`, que es para una copia desechable, el trigger
  deja pendiente la frontera que cambia en vez de simplificarla y la migración no rellena nada.
- **Una entidad por territorio.** Desde la migración **171**, `geo.entidad.canonica_id` dice
  qué entidad representa un territorio que está dos veces, una por cartografía (los estados de
  EE. UU. en CGAZ y en Natural Earth; NULL = es la suya), y `geo.canonica(id)` la devuelve. Las
  candidatas viven en `geo.entidad_equivalencia` (`criterio` `iso_3166_2`: mismo código y el punto
  de cada contorno dentro del otro; `iou`: misma profundidad y país, intersección / unión ≥ 0,95;
  `medida` = IoU) y se revisan en `geo.v_entidad_equivalencia`. La canónica de un par es la que
  tiene observaciones, si no la de la cartografía de defecto de su país, si no la de id menor.
  Solo cuentan las aceptadas (`equivalencias-aceptar --pais <token> --criterio <c>`, o un `UPDATE`
  de `aceptada`: un trigger pone `canonica_id` y rechaza cadenas y dos unidades de una clase en una
  cartografía; otro, en `geo.entidad`, rechaza cadenas y ciclos a quien escriba `canonica_id`
  directamente). La migración no acepta nada; lo decidido son las de EE. UU. por ISO 3166-2, que
  se aceptan con el comando. `geo.ubicacion_de` devuelve la canónica, y `geo.niveles_de`,
  `geo.hijas_de`, `geo.profundidad_de` y `geo.cartografia_de` aceptan una entidad cuyas filas de
  `geo.ubicacion_nivel` (que sigue por entidad cruda) son de una equivalente
  (`geo.entidad_en_cartografia`); `hijas_de` devuelve ids canónicas con el nombre de la unidad
  de esa cartografía. `indicadores.observacion` no cambia. Las candidatas las calcula
  `equivalencias-calcular` (un país por transacción; nunca acepta), que valida también la FK y el
  CHECK de `canonica_id`.
- **Cada observación, con su entidad; el nivel, un dato.** Desde la migración **172**,
  `indicadores.observacion.entidad_id` es obligatoria: el trigger `trg_observacion_entidad` la
  resuelve desde (nivel, código) con `indicadores.resolver_entidad` y, si no resuelve, la carga
  falla con `not_null_violation` y un mensaje que nombra el nivel y el código (antes la dejaba en
  NULL); si una sentencia cambia el nivel o el código sin fijar la entidad, la vuelve a resolver.
  El nivel de `observacion` y el de `fuente_serie` son FK a `indicadores.nivel_esquema` en vez de
  los CHECK literales de la 136: un nivel nuevo es una fila (`seccion` o `mesa`
  ya valen). `nivel_esquema.alias_de` dice qué nivel es otro nombre de cuál (`nacional` → `pais`:
  los dos son el dato de un país; cada uno resuelve con su esquema, ES y ESP). La fila
  `desconocido` (sin esquema ni entidad fija) es el nivel por defecto de una serie: ninguna
  observación cabe en ella. En una BD con datos la 172 deja las tres restricciones `NOT VALID` y
  `observacion-validar` las valida sin bloquear y pone el NOT NULL (ver `docs/operacion-bd.md`, «Pasos tras ciertas migraciones»); con menos de
  100.000 observaciones (el baseline) lo hace la propia migración.
- **El catálogo dice en qué ámbitos hay dato.** Desde la migración **173**, la vista
  materializada `indicadores.catalogo_serie_ambito` cuenta, por serie del catálogo (la clave de
  `catalogo_cobertura`: indicador, `metadata`, `dimensiones`, `nivel_dato`, `source_id`),
  cartografía, ámbito y profundidad declarada, cuántas unidades tienen dato (`n_unidades`), sus
  observaciones (`n_obs`) y entre qué años (`anyo_desde`, `anyo_hasta`). El ámbito es la
  entidad canónica que contiene las unidades: cada antepasado en esa cartografía y el mundo
  (la propia unidad no; eso es `catalogo_entidad_serie`). Sale de `catalogo_entidad_serie` ×
  `geo.ubicacion_nivel` por `geo.canonica`, sin recorrer `observacion` (~2 s), y la refresca
  `refrescar_catalogo()` detrás de las demás (`catalogo_refresco.n_serie_ambito`). Se queda
  vieja si cambian la jerarquía o las equivalencias sin una ingesta detrás: tras
  `niveles-refrescar` o `equivalencias-aceptar`, `catalogo-refrescar`. En una BD con datos la
  173 la deja sin poblar (leerla da error hasta el primer refresco); con menos de 100.000
  filas en `catalogo_entidad_serie` (el baseline) la llena la propia migración.
- **Una cartografía puede dejar fuera una unidad, como dato.** Desde la migración **174**,
  `geo.ubicacion_excluida` (cartografía, esquema, código, motivo) dice qué unidades no entran en
  los niveles de una cartografía: `geo.refrescar_niveles` no las mete en `geo.ubicacion_nivel`
  (las que llevan ese código en cualquier tramo, y las de su clase de la 171), ni lo que cuelga
  de ellas, y `geo.nivel_local` cuenta sin ellas. Por código y no por id, que cambia de una
  instalación a otra. La entidad no se borra (códigos, arista y frontera siguen; `geo.ubicacion_de` la
  resuelve), pero ni las lecturas de niveles ni la búsqueda de `/api/ubicaciones?q=` la ven. La
  semilla es la 20 del INE en `ign_es`, «Territorios no asociados a ninguna autonomía» (Gibraltar,
  Alhucemas, Perejil, Chafarinas, Faisanes): España sirve 19 comunidades, como las tablas por
  nivel. Para servirla, se borra la fila y `niveles-refrescar --cartografia ign_es`.
- **Frecuencia y fecha, como dato.** Desde la migración **176**, `indicadores.frecuencia` es el
  vocabulario cerrado de frecuencias (anual, semestral, trimestral, mensual, semanal, diaria) y
  `fuente_serie.frecuencia` (FK, NOT NULL) la de cada serie; `periodicidad` se queda igual a
  ella (el trigger `trg_fuente_serie_frecuencia` copia la que falte y falla si difieren o no es
  una de las seis). `indicadores.fecha_de_periodo(etiqueta)` da el primer día del periodo
  (`AAAA` con signo y sin año 0, `AAAA-S1`, `AAAA-T2` por su primer mes, `AAAA-M06`,
  `AAAA-MM-DD`; NULL si no la entiende), igual que `intervaloDePeriodo(...).inicio` de la app
  (casos en `ingest/tests/fixtures/fecha_de_periodo.tsv`). Una observación sin `fecha` la recibe
  de ahí (`trg_observacion_fecha`); si no hay manera, la carga falla con la serie y la etiqueta.
  Las filas de antes sin fecha las rellena `fechas-completar` (ver `docs/operacion-bd.md`, «Pasos tras ciertas migraciones»); la 177 hace la
  columna NOT NULL. El pipeline escribe `frecuencia`, comprueba las periodicidades del catálogo
  antes de descargar nada y resuelve la entidad de cada (nivel, código) por lotes antes de
  escribir (ING-66): un código sin entidad para la carga entera con la lista por nivel, en vez
  del error del trigger a mitad.
- **Fecha obligatoria y catálogo con periodos tipados.** Desde la migración **177**,
  `observacion.fecha` es NOT NULL (la migración falla al principio, sin tocar nada, si queda
  alguna sin fecha: `fechas-completar` antes) e `indicadores.catalogo_cobertura` es una vista
  nueva con las nueve columnas de la 106 igual (mismos valores, orden y tipos) y, detrás,
  `frecuencia` (la de las series de la celda; una celda no se parte: si mezclara dos, la de más
  observaciones y, a igualdad, la más larga), `fechas` (`date[]`, `fechas[i] =
  fecha_de_periodo(periodos[i])`) y `n_obs` (observaciones con valor). La de la 106 no se borró:
  es `catalogo_cobertura_anterior_177`, con los datos de antes de la 177 y sin refrescar;
  borrarla es decisión del dueño. `refrescar_catalogo()` no cambió: refresca la nueva por su
  nombre. El orden de despliegue, en `docs/operacion-bd.md` («Desplegar la 177»).

### Traducciones del catálogo (159)

El español no se toca: vive en cada tabla. `hash_origen` es el md5 de ese español al traducirlo.

| `ambito` | `clave` | `campo` | Origen |
|---|---|---|---|
| `indicador` | `codigo` | `nombre`, `descripcion` | `indicadores.indicador` |
| `expresion_destacada` | `id` | `rotulo`, `ayuda` | `indicadores.expresion_destacada` (163; su español, de `expresiones_destacadas.csv`) |
| `unidad` | la cadena exacta | `etiqueta` | `indicador.unidad_defecto` y `fuente_serie.unidad` |
| `dimension` | `clave` | `nombre`, `ausencia_abrev`, `descripcion`, `ausencia` | `indicadores.dimension` |
| `dimension_valor` | `dimension/valor` | `nombre`, `abrev`, `descripcion` | `indicadores.dimension_valor` |
| `metadato` | la cadena exacta (clave o valor) | `etiqueta` | `indicadores.catalogo_variante.metadata` |
| `nivel` | `key` | `label_sing`, `label_plur` | `geo.nivel` |
| `nivel_local` | el texto exacto | `etiqueta` | `geo.nivel_local`, solo lo del catálogo (`fuente_id = ''`, `niveles_locales.csv`); lo que viene de una fuente («Region», «Länder») no se traduce |
| `region` | el texto exacto | `nombre` | `geo.entidad` con código `un_m49` (el Mundo, regiones, subregiones) cuyo nombre no traduce ya `world.subregion` (`name_en`, `region_en`, que la web pone en el mismo ámbito); hoy solo «Mundo» |
| `cartografia` | `id` | `nombre` | `geo.cartografia` (167); los nombres propios llevan fila con el mismo texto |
| `hist_vocab` | `kind/key` | `label`, `label_inversa`, `descripcion` | `hist.vocab` |
| `meta_objeto` | `clave` | `label_sing`, `label_plur`, `descripcion` | `meta.objeto` |
| `meta_faceta` | `objeto.clave/faceta.clave` | `label`, `descripcion` | `meta.faceta` |
| `meta_tipo_relacion` | `clave` | `label`, `label_inversa`, `descripcion` | `meta.tipo_relacion` |
| `eleccion` | `id` | `denominacion` | `elections.eleccion` |
| `bloque` | `id` | `label` | `elections.bloque` |
| `dataset` | `codigo` | `nombre` (solo si no es nombre propio), `descripcion` | `indicadores.dataset` |
| `licencia` | `source_id` | `license` | `raw.raw_sources` |
| `comando` | `clave` | `label`, `descripcion` | `ops.comando`, solo con `activo` (`categoria` no se pinta) |
| `comando_param` | `clave_comando/nombre_param` | `ayuda` | `ops.comando.params`, solo comandos con `activo` |
| `meta_campo` | `objeto.clave/campo.clave` | `label`, `ayuda` | `meta.campo`, también los inactivos (`/ingesta/modelo` los lista) |
| `meta_campo_opcion` | `objeto.clave/campo.clave/valor` | `label` | `meta.campo.opciones.valores[]`, solo campos con `activo` |

Una ingesta puede traer unidades nuevas y `/admin` puede renombrar cualquier cosa sin que nada
falle, así que hay que mirar la cobertura:

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli traduccion-cobertura
docker compose run --rm ingest python -m datamaps_ingest.cli traduccion-cobertura --ambito unidad --detalle
docker compose run --rm ingest python -m datamaps_ingest.cli traduccion-cobertura --estricto   # sale 1 si hay pendientes
# Tras añadir o corregir filas en el CSV (la fila lleva el md5 que da --detalle):
docker compose run --rm ingest python -m datamaps_ingest.cli traduccion-load
```

Para añadir o cambiar un atajo, se edita `ingest/catalogs/expresiones_destacadas.csv` (y su inglés
en `traducciones_en.csv`) y se carga:

```bash
docker compose run --rm ingest python -m datamaps_ingest.cli destacadas-load --dry-run   # simulacro
docker compose run --rm ingest python -m datamaps_ingest.cli destacadas-load
docker compose run --rm ingest python -m datamaps_ingest.cli traduccion-load
```

### Ampliación del contrato: la sección `/ingesta` de la app

Desde la migración **037** la app gana una sección `/ingesta` que opera esta
tubería desde el navegador. Eso amplía el reparto anterior así:

| Esquema | Ingesta | App |
|---|---|---|
| `raw.*`, `staging.*` | escribe | **lee**; únicas escrituras permitidas: `raw.raw_sources` (`ingestion_status`, `license` y `updated_at`), `raw.raw_license_evidence` y `staging.unmapped_raw_records.reviewed` |
| `ops.*` (nuevo) | consume la cola, escribe estado y log; `ops.calendario` (dueño: el CSV), `ops.vigilancia` y `ops.vigilancia_evento` (dueño: el watcher) | **encola jobs** y pide cancelación; **lee** `ops.v_calendario` |
| `meta.*` (nuevo) | `meta-sync` mantiene `meta.campo` por introspección; cada columna nueva nace **privada** (`publico = false`, 185) | escribe el metamodelo y los registros nativos; marca qué campos son públicos (la ficha pública lee solo esos) |
| `public.entities`, `public.relationships` | escribe por trigger | escribe (relaciones del metamodelo) |

Tres invariantes que la sostienen:

1. **La app nunca ejecuta procesos.** Inserta una fila en `ops.job`; la
   capacidad de ejecución vive solo en `ops-worker`, con lista blanca cerrada en
   `datamaps_ingest/worker.py`. El jsonb de `args` nunca se convierte en cadena
   de shell.
2. **`raw.*` y `staging.*` siguen siendo inmutables para la app** salvo esas
   columnas y la tabla de evidencias, que son estado operativo humano, no evidencia. `ingestion_status`
   pasa a ser propiedad de `/ingesta`: `catalog-load` deliberadamente no lo toca,
   con la única excepción de `descartada` (migración **059**), que sí es del
   catálogo porque describe a la fuente y no al calendario.
3. **La barrera es de BD desde la 148**: la web se conecta con el rol `app_web`
   (`DATABASE_URL_WEB` en el compose de la app), que solo puede escribir lo
   inventariado; cualquier otra escritura falla en Postgres con 42501. La barrera de
   código (`web/lib/ingesta/sqlBuilder.ts` y su test) se mantiene como defensa en
   profundidad. El LOGIN y la contraseña del rol se dan a mano, fuera de las
   migraciones: ver [`docs/rol-app-web.md`](rol-app-web.md), que tiene también la
   matriz, el verify, el despliegue sin corte y la fase 4. Mientras `DATABASE_URL_WEB`
   no esté definida, la web sigue con el rol de la ingesta.

### Vigilancia de fuentes (watcher S1, migración 146)

El comando `watch` comprueba, según `ops.calendario`, qué fuentes han publicado algo
nuevo **sin descargarlas enteras**, y encola su `series-ingest` con `origen='cron'`.
Un cambio estructural nunca se ingiere solo: marca la fuente para revisión. El
contrato con la app es la vista **`ops.v_calendario`** (una fila por fuente catalogada:
`proxima_comprobacion`, `vencida`, `retraso_dias`, `estado_vigilancia`…); su
descripción completa está en [`docs/vigilancia-watcher.md`](vigilancia-watcher.md).
El calendario vive en `ingest/catalogs/calendario_fuentes.csv` y lo carga `catalog-load`.
El worker encola un `watch` cada `DATAMAPS_WATCH_EVERY_MIN` minutos (sin definir, apagado).

**Salud del worker.** El worker reescribe un fichero de latido (`/tmp/worker-latido`, o
`DATAMAPS_WORKER_LATIDO`) tras cada reclamo de la cola (cada 2 s en reposo) y tras cada
heartbeat de un job en marcha; el `healthcheck` del compose lo da por sano si tiene menos de
180 s (`docker ps` muestra `healthy`/`unhealthy`). `worker`, `ingest` y `migrate` rotan sus
logs (`json-file`, 3 × 10 MB). Ambas cosas solo cuentan tras recrear el contenedor
(`docker compose up -d worker`).

### Gobiernos: partido, ideología y gobiernos subnacionales (151-153)

Quién gobierna cada entidad en cada fecha, con su partido: `hist.party`, `hist.affiliation`,
posición e ideología (151), mandatos subnacionales de CCAA y estados de EE. UU. (152) y el
contrato de la lente «Gobierno», `hist.gobierno_en(entidad, fecha)` (153). Wikidata con
`scripts/load_wikidata_gobiernos.py` (manual), catálogos editoriales con `hist-gobiernos-load`,
comprobación con `scripts/verify_gobiernos.sql`. Ver [`docs/ingesta-gobiernos.md`](ingesta-gobiernos.md).

### Fuentes de fronteras con interpretación propia (160)

Cliopatria, Historical Basemaps, CShapes 2.0 y ChronoAtlas entran por `hist-*-sync`
(`ingest/datamaps_ingest/hist_fuentes.py`), cada una en SU `hist.interpretation`, con sus propias
unidades y territorios. Nada de eso llega a `hist.v_shape`, a `hist.lindes_en` ni al espejo
`geo.*`, y lo impone la BD: el mapa por defecto no cambia. **La app necesita la versión 160** para
leerlas, y solo lee (`docs/rol-app-web.md`):

- `hist.v_interpretacion_licencia`: licencia, atribución, aviso, `no_comercial`, `modo_temporal`.
  Una capa no se enseña sin su atribución, y una `no_comercial` queda apagada mientras
  `DATAMAPS_PERMITIR_NO_COMERCIAL` no esté activa.
- `hist.shape_de(interpretacion, fecha)`: lo que se pinta, una linde por territorio. Con una fuente
  de instantáneas, `fecha_efectiva` dice cuál se eligió.
- `hist.v_*_interp`: filtrar SIEMPRE por una interpretación. `hist.v_polity` y `hist.v_shape_base`,
  solo la de defecto; `hist.polity` a secas también trae las unidades de las fuentes.
- `hist.equivalencia`: a qué polity por defecto equivale una unidad, con su evidencia y el tramo en
  que vale (unidad, destino y evidencia intersecados). Es un hecho aparte: las dudas van a
  `staging.hist_identidad_propuesta`, para una persona, y nunca se funde nada solo. Lo que esa persona
  decide se hace firme en `ingest/catalogs/hist_identidad_revisada.csv`, por `wikidata:Q…` u
  `ohm_relation:N`: sobrevive a una reingesta, y lo aplica la carga como `revision_humana`.

Una versión que no coincide con `ingest/catalogs/hist_fuentes_versiones.csv` no se ingiere, y el
watcher solo avisa: una versión nueva marca la fuente para revisión, nunca encola nada. Una carga con
el lote vacío, o que borraría o vería rechazado demasiado, se deshace y el comando acaba con error;
`--permitir-borrado` lo salta, solo desde la terminal, y también acaba con error si la BD rechaza
alguna linde. Comprobación del aislamiento: `scripts/verify_fronteras_hist.sql`.
