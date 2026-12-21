# OpenHistoricalMap: fronteras históricas (`hist-ohm-sync`)

Las fronteras de país del mapa histórico salen de las relaciones
`boundary=administrative` + `admin_level=2` de [OpenHistoricalMap](https://www.openhistoricalmap.org)
(CC0). Cada relación es **una versión** de la frontera de una entidad, con
`start_date`/`end_date`; varias relaciones son la misma entidad (la URSS tiene 18).

## Comando

```bash
datamaps-ingest hist-ohm-sync [--archivo F.ndjson.gz] [--guardar F.ndjson.gz] \
                              [--dry-run] [--sin-cobertura] [--sin-wikidata]
```

- Sin `--archivo`, descarga de Overpass (≈1 min, ≈43 MB comprimidos) y registra la
  instantánea en el raw lake (`raw_sources = ohm_openhistoricalmap`).
- `--dry-run` hace TODA la sincronización en una transacción y la deshace; imprime lo
  que habría cambiado. No registra la descarga.
- `--sin-cobertura` no recalcula `hist.cobertura_anual` (≈30 min, por lotes).
- `--sin-wikidata` no consulta Wikidata (ISO 3166, clase P31); para pruebas sin red.
- Desde la cola (`ops.comando`): `hist-ohm-sync` con `dry_run` y `sin_cobertura`.

Es idempotente: la segunda ejecución sobre la misma instantánea no cambia nada.

Las correcciones propias van aparte, como **lindes editoriales** (154), y el sync no las
toca: ver [Lindes editoriales](#lindes-editoriales-corregir-sin-que-el-sync-lo-pise).

El sync exige la migración **160**, y sin ella se niega a correr. Solo lee y escribe la
interpretación por defecto (`hist.v_polity`, `hist.v_shape_base`, `hist.v_tie`, `hist.v_name`,
`hist.v_entity_code`): lo que Cliopatria, CShapes y las demás fuentes tienen en `hist.*` no
existe para él, aunque lleve el mismo QID o el mismo nombre.

```bash
datamaps-ingest hist-lindes-load [--path catalogs/hist_lindes_editoriales.csv] [--dry-run]
```

Desde la cola: `hist-lindes-load` con `dry_run`.

## Flujo

1. **Descarga** (`sources/ohm_fronteras.py`). Tres consultas y no `out geom` por
   relación (cada way es frontera de ≈20 versiones: serían ≈5 GB):
   relaciones con miembros (`out body`), ways distintos por lotes de 2.000
   (`way(id:…); out skel geom`) y las cronologías (`type=chronology`, solo para el
   informe). Además, las relaciones miembro de las fronteras sin ways propios (Sacro
   Imperio de 1512 = 19 `subarea`). Si falta un way, la descarga falla.
2. **Fechas** (`ohm.puntos`). Año **astronómico**, como documenta OHM: `0000` = 1 a. C.,
   `-0001` = 2 a. C.; se guarda como `date` de Postgres (`'0028-01-01 BC'`). Antes del
   4700 a. C. se acota (Postgres no llega más lejos) y se avisa. `start_date:edtf` y
   `end_date:edtf` mandan cuando se leen (`~`, `?`, `a/b`, `[a..b]`, `XX`…). **El final
   es exclusivo**: un final de día es el día en que empieza la versión siguiente (convenio
   de OHM); un final de mes o año guarda el día siguiente a su último día posible (antes
   quedaba un hueco de un día entre versiones). Un hueco de exactamente un día entre dos
   versiones de la misma entidad se cose.
3. **Ensamblado** (`ohm.ensambla`). Todos los ways (rol `outer`, `inner` o vacío),
   ajustados a una rejilla de 1e-7°, unidos, y los huecos de hasta 0,01° (≈1 km) cosidos
   con un segmento. Los anillos se colocan por anidamiento (par = contorno, impar =
   hueco). Si un tramo del contorno sigue abierto, la versión **no se carga** (media
   frontera es peor que ninguna). Las fronteras sin ways son la unión de sus relaciones
   miembro, si todas se ensamblan. Cada rechazo, con su motivo y su hueco mayor, queda en
   `hist.ohm_relacion_informe`.
4. **Agrupación** (`ohm.agrupa`). Con QID válido, el QID. Sin QID, una versión se une a
   otra si comparten el `name` normalizado, sus vigencias distan ≤ 1 año y sus
   geometrías se solapan (IoU > 0,3). Nunca se funden dos QID distintos, y un componente
   sin QID que toca dos QID no se une a ninguno. Las cronologías de OHM se cuentan
   (cuántas fusiones más sugerirían) pero no se aplican.
5. **Carga** (`hist_ohm.sincroniza`). Cada grupo se casa con su polity por identidad
   (`hist.entity_code` wikidata / ohm_relation, o el `src_ref` de sus lindes), nunca por
   la nota. Si dos polities resultan ser la misma entidad se **funden**: lindes, nombres,
   códigos, vínculos, relaciones, sucesiones y mandatos pasan a la superviviente, y la
   absorbida queda como redirección (`hist.entity_code` scheme `superseded_by`, code =
   uuid de la superviviente; su `hist_polity` sigue resolviendo en `geo.entidad_codigo`).
   Las entidades nuevas se crean. Lindes por `src_ref` canónico `ohm_relation:N`.
   Solo se casa y se funde dentro de la interpretación por defecto. Si una polity de otra es
   candidata (un código de defecto colgado de ella), o la que se va a absorber lleva lindes,
   vínculos, códigos o nombres de otra, el sync **aborta sin confirmar nada**
   (`InterpretacionAjenaError`). Lo único de otra fuente que sigue a una fusión es
   `hist.equivalencia.destino_id`, que pasa a la superviviente; las relaciones, sucesiones,
   mandatos y eventos se reapuntan como siempre, porque son referencias a la entidad (los
   indicios de `ohm_indicios` cuelgan de estas polities).
6. **Wikidata**: P298/P297/P773 (ISO 3166-1/3) y P31 (clase), con reintentos. Un lote que
   falla no se salta: el comando acaba con código 1.
7. **Tipo de entidad**: las polities aún en `state` que son culturas arqueológicas,
   ocupaciones, reservas, condominios o territorios en disputa reciben ese
   `polity_kind` (P31 > `border_type` > `place` > nombre). Se dibujan igual.
8. **País actual**: las entidades vigentes sin alpha-3 se enlazan por solape con
   `world.country_boundary` de natural_earth (IoU ≥ 0,7 entre el país y la parte EN
   TIERRA de la linde: las lindes de OHM incluyen aguas territoriales, y Japón no pasaba
   de 0,5 contra la tierra; el segundo país por debajo de 0,7), bajo su propia
   afirmación (`evidence_kind='reconstructed'`), y se rellena
   `hist.territory.modern_country_id`.
9. **Modelo de entidades**: `geo.sincronizar_hist_polity()` (134) — la lógica de la 081
   re-ejecutable: la polity más reciente con el alpha-3 de un país comparte la
   `geo.entidad` de ese país, las demás tienen la suya; códigos y una
   `geo.entidad_frontera` por linde.
10. **Cobertura**: `hist.shape_tierra` y `hist.cobertura_anual` (eje desde el 3000 a. C.),
    solo con lindes de la interpretación por defecto. Los triggers de la 160 rechazan las
    demás en `hist.shape_tierra` y en `hist.reparto_*`.

## Verificación

```bash
docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q < scripts/verify_ohm_ids.sql
docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q < scripts/verify_modelo_entidad.sql
docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q < scripts/verify_hist_relation.sql
docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q < scripts/verify_hist_editorial.sql
docker exec -i datamaps-db psql -U datamaps -d datamaps < scripts/metricas_ohm.sql
```

`verify_hist_editorial.sql` se siembra solo (tres polities de juguete) dentro de una
transacción con `ROLLBACK`: comprueba la precedencia en `hist.v_shape`, `hist.lindes_en`,
`hist.huecos_ohm()` y las restricciones del registro sin depender de los datos cargados.
`scripts/metricas_ohm.sql` se genera con `hist_ohm.sql_metricas()` (un test lo compara).
Las métricas, las comprobaciones y los `verify_*` que recorren polities, códigos o lindes
cuentan solo la interpretación por defecto, así que dan lo mismo con otras fuentes cargadas.
Siguen siendo globales las formas (notas y `src_ref` en grafía vieja, `ohm_relation`
numérico, `superseded_by`): esas también las debe cumplir una fuente.

## Contrato con la web

- Identidad canónica de una polity: su código primario en `hist.entity_code`,
  `wikidata:Q…` o, sin QID, `ohm_relation:N`. Toda relación N de OHM resuelve con
  `ohm_relation:N`. Una polity fundida: `('superseded_by', '<uuid de la superviviente>')`.
- `polity_kind` ∈ claves de `hist.vocab` (kind `polity_kind`); nuevas: `culture`,
  `occupation`, `reservation`, `condominium`, `disputed_territory`.
- Fechas: `possible = [start_earliest, end_latest)` con final exclusivo en todas las
  precisiones. Año web −N = N a. C.
- `hist.cobertura_anual.n_lindes` = territorios con linde ese día (lo que pinta el mapa).

## Medidas (dev, instantánea del 2026-10-11, simulacro con ROLLBACK)

| Medida | Antes | Después |
|---|---|---|
| Relaciones de OHM / con linde | 3.965 cargadas una vez / 3.745 | 4.191 / 4.138 (53 rechazadas) |
| Entidades sin ninguna linde | 46 | 39 |
| Lindes `unknown` | 110 | 0 |
| Polities con huecos en su cronología | 167 | 121 |
| Nombres primarios repetidos | 147 | 84 |
| Lindes vigentes sin alpha-3 | 26 | 5 |
| `territory.modern_country_id` | 0 | 209 |

Lo que sigue sin linde es dato de OHM: el Reino de Francia de 1050-1648, Hungría y el
Sacro Imperio de 1201 son relaciones con solo un nodo `label`, sin ningún way.

## Lindes editoriales: corregir sin que el sync lo pise

Lo que falla del mapa histórico es dato de OHM (contornos que no cierran, versiones sin
ways, saltos de cronología). No se construye un mapa propio ni se bifurca OHM: **OHM sigue
siendo la fuente y lo editorial es la excepción documentada**, con nota, fuente, licencia
y confianza obligatorias (como `hist_relaciones.csv`), y con el camino para devolverlo a OHM.

### La regla de convivencia (154)

Una corrección es **una linde más** en `hist.territory_shape`, con
`src_ref = 'editorial:<clave>'` y una afirmación editorial (`source_id` NULL,
`evidence_kind = 'reconstructed'`, la confianza de la fila), más su fila en el registro
`hist.linde_editorial`. Y `hist.v_shape` —lo que leen el mapa (`getGeomPaisesHist`) y el
reparto (`hist.lindes_en`)— **oculta cualquier linde no editorial de un territorio cuando
una editorial de la interpretación por defecto se le solapa en vigencia**. Es la misma
regla que la 108 aplica a las relaciones. La linde de OHM no se borra: sigue en la tabla y
vuelve a verse cuando se retira la editorial.

Por qué funciona sin tocar lo que el sync escribe:

- `hist-ohm-sync` solo lee y escribe lindes `ohm_relation:N` (`_estado`): las editoriales
  no existen para él, y sus borrados (rechazos, duplicadas, desaparecidas) son por id de
  linde de OHM.
- Si el sync funde dos polities, las lindes del territorio absorbido (editoriales
  incluidas) pasan al superviviente: lo editorial sigue a su entidad.
- `hist-lindes-load` rechaza una editorial que tape **solo parte** de la vigencia de una
  linde de OHM (la vista la ocultaría entera) o que se solape con otra editorial del mismo
  territorio (se pintarían las dos).

La alternativa descartada eran **parches** sobre las filas de OHM (cerrar o sustituir la
versión N al sincronizar). Se rompe cuando OHM borra o renumera N (pasa a menudo: los
editores recrean relaciones), pisa en silencio un arreglo de OHM salvo que se guarde una
huella de la geometría de partida, y deja filas `ohm_relation:N` con una geometría que OHM
no tiene (procedencia falsa).

Coste: un anti-join por índice parcial (`ix_shape_editorial`) en `hist.v_shape`, medido
abajo. Deuda conocida:

- En el espejo `geo.*` la linde editorial sale con `fuente_id = 'openhistoricalmap'` (la
  capa histórica): `geo.sincronizar_hist_polity()` sigue rotulándola así (la 160 solo la
  limita a la interpretación por defecto). La atribución real se lee de `hist.v_shape`
  (`fuente = 'Editorial'`) y de `hist.linde_editorial`.
- `hist.cobertura_anual` y las métricas se calculan sobre `hist.v_shape_base`, no sobre
  `hist.v_shape`: una linde de OHM tapada por una editorial cuenta. Para medir huecos da
  igual. Otras interpretaciones no cuentan (160).
- Una polity solo editorial (que OHM no tiene) aún no se puede crear: `polity_ref` debe
  existir.
- `/admin/territorios` escribe en `geo.entidad_frontera`, no en `hist.territory_shape`: si
  se edita allí una frontera espejada de OHM (`origen_modelo = 'hist.territory_shape'`), el
  siguiente `geo.sincronizar_hist_polity()` la pisa y nunca llega al mapa histórico. **El
  panel no es el sitio de lo editorial**; queda recomendado (web, aparte) dejar esas
  fronteras en solo lectura con un enlace a este procedimiento, enseñar «linde editorial ·
  confianza · nota» en la ficha del mapa y una página admin con el backlog.

### Cuando OHM arregla el mismo hueco

1. El sync siguiente carga la linde de OHM (`ohm_relation:N`). Se solapa con la editorial y
   `hist.v_shape` la oculta: el mapa no pinta dos veces ni parpadea.
2. El sync avisa (`AVISO linde editorial <clave> redundante: ohm_relation:N ya carga`) y
   sube `editoriales_redundantes`.
3. El editor compara las dos y pone `ohm_estado=en_ohm` (y `ohm_relacion`) en el CSV, en
   una PR revisada.
4. `hist-lindes-load` borra la linde editorial y deja la fila del registro (`shape_id`
   NULL) como constancia. Desde ese momento se ve la de OHM, aunque la haya dibujado de
   otra forma: OHM es la fuente.

La retirada no es automática a propósito: cambiaría lo que se pinta sin que nadie lo revise.
Si OHM cambia las fechas de una linde y la editorial pasa a taparla solo en parte, el sync
avisa (`tapa solo en parte`) y `editoriales_tapan_parcial` lo cuenta.

### Ciclo de contribución (`ohm_estado`)

`pendiente` → `enviado` (con `ohm_changeset`, y `ohm_relacion` si es una relación nueva) →
el sync la carga y avisa → `en_ohm`. Lo que no se puede subir a OHM queda
`no_contribuible` con su `ohm_motivo`; lo que ya no se usa, `retirada`. La BD lo impone:
una linde viva sin `shape_id`, `enviado` sin changeset, `no_contribuible` sin motivo o una
licencia que no sea `CC0-1.0`/`PD` fuera de `no_contribuible` no pasan los CHECK.

## Backlog de huecos

`hist.huecos_ohm()` (154) lista los huecos sobre `hist.v_shape` (lo que pinta el mapa,
editoriales incluidas: lo ya corregido no sale). `scripts/backlog_huecos_ohm.sql` lo saca
en CSV ordenado por puntos.

| `tipo` | Qué es | Vigencia |
|---|---|---|
| `rechazo` | Relación del informe no cargada (`rechazada`, `inverosimil`) cuya vigencia no tapa del todo ninguna linde del territorio | La parte que sigue sin linde |
| `cronologia` | Salto entre dos lindes consecutivas de un territorio (la ventana de `polities_con_huecos`), salvo los que ya explica un rechazo | El salto |
| `sin_linde` | Polity de OHM sin ninguna linde ni rechazo que la cuente | La de la polity |
| `nombre_repetido` | Un nombre primario de varias entidades con vigencias solapadas. `accion = identidad`: se arregla en el catálogo de alias, no con lindes | La unión de los solapes |

Puntuación (comentario de la función):

- `anios` = años sin linde; `km2` = área de la linde más cercana en el tiempo del mismo
  territorio, si no la de la caja de sus ways (`extension`), si no la del país actual, si
  no la mediana (`km2_fuente` dice cuál).
- `zoom_min` = `greatest(0, ceil(log2(78271,5·4·cos(lat) / (√km2·1000))))`: el zoom al que
  la mancha mide al menos 4 px en teselas de 512 px.
- `vecinas` = territorios con linde coetánea a menos de 1°: el «hay otras lindes alrededor».
- `impacto = ln(1+km2) · ln(1+min(años, 500)) · (1 si zoom ≤ 2; 0,6 si ≤ 4; 0,3) · (1 + 0,1·min(vecinas, 10))`.
- `facilidad`: contorno abierto por menos de 0,1° → 1,5; por menos de 1° → 1,0; más → 0,5;
  sin ways o compuesta → 0,7; inverosímil → 0,5; `fixme` de «treaty line» (Canadá 1871,
  EE. UU. 1805: una sola línea de tratado, no un contorno) → 0,3.
- `puntos = impacto · facilidad · peso` (peso 0,3 para `nombre_repetido`).

El informe (`hist.ohm_relacion_informe`) guarda ahora, de cada relación, su vigencia
(`start_earliest`, `end_latest`), su `fixme` (`fixme`, `fixme:*`, `FIXME`) y, de las no
cargadas, la caja de sus ways (`extension`) y los extremos de los tramos abiertos
(`extremos_abiertos`): por dónde hay que cerrarla.

## Corregir una frontera: procedimiento (caso Chile 1898-1899)

Chile entre las trazas definitivas de la Puna de Atacama (1898-11-02) y el Laudo de
Buchanan (1899-03-24), `ohm_relation:2936894`: rechazada por «1 de 20 tramos outer no
cierran», hueco de 0,076°. Era un hueco de cronología de Chile (`polities_con_huecos`)
entre `r2943070` y `r2860799`: Chile no se pintaba esos cuatro meses y medio.

1. **Ver el hueco**: en el backlog o en el mapa,
   `:3000/?n=pais&fr=openhistoricalmap&as=1899`.
2. **Diagnosticarlo** sobre una instantánea local, sin red ni BD:

   ```bash
   docker run --rm --network none -v $PWD/ingest:/app:ro -v $PWD/scripts:/scripts:ro \
       -v /ruta/a/instantanea-ohm:/ohm:ro -w /app -e PYTHONPATH=/app \
       --entrypoint python datamaps-ingest:latest /scripts/derivar_linde_ohm.py \
       --archivo /ohm/ohm_fronteras.ndjson.gz --diagnostico 2936894
   ```

   Dice los extremos abiertos `(-68.3471918 -26.814429)` y `(-68.2989706 -26.8737666)`,
   que frente a `r2943070` (1893-1898) solo cambia una way (la 205153798, nueva, por la
   205153799) y, lo importante, que **ya existe en OHM una way que une los dos extremos**:
   `CANDIDATO way 205070193 (2 nodos) une dos extremos abiertos`, la que usan la Argentina
   de las mismas fechas (`r2936893`) y las versiones de Chile de 1902 en adelante. A la
   relación le falta un miembro.
3. **Sacar la geometría** (a `ingest/catalogs/hist_lindes/`):
   - derivada de OHM: `--cosido 0.08 2936894 --salida …` (puentes rectos hasta 0,08°) o
     `--copia-de <rel>` (otra versión tal cual, para un salto de cronología). Chile:
     cosida con un solo puente, que coincide con la way 205070193; la geometría es
     **idéntica** (`equals`, diferencia simétrica 0) a la de `r2936894` con esa way añadida;
   - dibujada en JOSM desde una fuente de dominio público o CC0, exportada a GeoJSON;
   - de borrador desde `/admin/territorios` (copiar o derivar entidades modernas y exportar),
     **nunca** editando allí la frontera histórica.
4. **Catalogarla** en `ingest/catalogs/hist_lindes_editoriales.csv`: clave, `polity_ref`,
   los cuatro puntos (año astronómico; `end_latest` exclusivo), `geojson`, `metodo`,
   `fuente`, `licencia_fuente`, `confianza`, `sustituye` (las relaciones de OHM que rellena),
   `ohm_estado` y una nota que diga qué se corrige y por qué. Chile:
   `chile_1898_puna,wikidata:Q298,1898-11-02,1898-11-02,1899-03-24,1899-03-24,day,…,cosido,…,CC0-1.0,probable,2936894,pendiente`.
5. `datamaps-ingest hist-lindes-load --dry-run`, revisar, y sin `--dry-run`.
6. `verify_hist_editorial.sql`, `verify_modelo_entidad.sql`, `verify_ohm_ids.sql`.
7. `datamaps-ingest hist-reparto`: la linde nueva invalida la caché de áreas.
8. `metricas_ohm.sql` antes y después: `polities_con_huecos` baja en 1, `lindes_editoriales`
   y `editoriales_sin_contribuir` pasan de 0 a 1, el resto no se mueve.
9. Contribuirla (abajo) y, cuando el sync la traiga, `ohm_estado=en_ohm`.

Comprobado en una copia desechable de la BD con la instantánea del 2026-10-11: ver
[Medidas de las lindes editoriales](#medidas-de-las-lindes-editoriales). Lo visual queda por
mirar a ojo en `:3000/?n=pais&fr=openhistoricalmap&as=1899` tras desplegar en dev: Chile
aparece en enero de 1899 y no se pinta dos veces.

## Contribuir a OpenHistoricalMap

**Qué se puede subir.** OHM es CC0: solo trabajo propio, dominio público o datos CC0.
Sí: lo derivado de la propia OHM (como Chile), Shepherd 1911/1923 (no la edición de 1964),
Spruner-Menke, Natural Earth, las etiquetas de Wikidata. No: OSM (ODbL), Chronas y los
mapas de Wikimedia (CC BY-SA), Geacron, Euratlas ni atlas modernos; lo que salga de ahí
queda `no_contribuible` con su motivo, y la BD no admite otra cosa.

**Con qué.** JOSM (abre `.geojson` directamente; al importar hay que **fundir los nodos**
con las ways compartidas en vez de duplicarlos). iD no importa GeoJSON: solo sirve para
calcar una capa superpuesta.

**El cambio de Chile (redactado, NO enviado).** Este repositorio no escribe en servicios de
terceros: lo sube el usuario con su cuenta de OHM.

1. JOSM → Preferencias → Conexión: servidor `https://www.openhistoricalmap.org/api`,
   autenticación OAuth 2.0.
2. Descargar objeto → `r2936894` con sus miembros, y `w205070193`.
3. Editor de relaciones de `r2936894`: **añadir `w205070193` con rol `outer`** (no dibujar
   nada ni alargar la 205153798: las ways las comparten unas 20 versiones; el panel de
   relaciones padre lo enseña). El validador deja de marcar el anillo abierto.
4. Changeset:
   - `comment=Close outer ring of Chile 1898-11-02/1899-03-24 (r2936894) at Puna de Atacama: add missing member w205070193, already used by Argentina r2936893 of the same dates`
   - `source=OpenHistoricalMap r2936893; r2943070; r2860799`
5. Tras subirlo, en el CSV: `ohm_estado=enviado`, `ohm_changeset=<n>`, `ohm_fecha`. Cuando
   `hist-ohm-sync` avise de que `chile_1898_puna` es redundante, `ohm_estado=en_ohm`,
   `ohm_relacion=2936894` y `hist-lindes-load`.

## Medidas de las lindes editoriales

En una copia desechable de la BD (plantilla a la 145 + 146 + 154, `hist.*` vaciado) con la
mini-instantánea del 2026-10-11 (62 relaciones: Chile y vecinas, Schwarzburg, Reino de
Francia), `--sin-wikidata`. La instantánea completa no se pudo cargar allí: PostGIS 3.4
(alpine) cayó con *segmentation fault* en `ST_MakeValid` dentro del `INSERT` de una linde de
OHM del sync de siempre. Las cifras de dev las saca `metricas_ohm.sql`.

`metricas_ohm.sql` antes y después de `hist-lindes-load` con `chile_1898_puna` (solo lo que
cambia; el resto, igual):

| Medida | Antes | Después |
|---|---|---|
| `polities_con_huecos` (y `_lag`) | 1 | 0 |
| `fronteras_hist_en_geo` | 54 | 55 |
| `lindes_editoriales` | 0 | 1 |
| `editoriales_sin_contribuir` | 0 | 1 |
| `lindes_tapadas_por_editorial`, `editoriales_redundantes`, `editoriales_tapan_parcial` | 0 | 0 |

- Segunda pasada de `hist-ohm-sync` sobre la misma instantánea: ningún contador de cambio
  (lindes, polities, códigos, nombres, `geo_*`) distinto de 0, y las métricas iguales. La
  segunda `hist-lindes-load`: `lindes_iguales=1`, `registro_cambiado=0`, sin tocar `geo.*`.
- `hist.lindes_en('1899-01-15')` devuelve para Chile `editorial:chile_1898_puna` (fuente
  `Editorial`, confianza `probable`). Chile sale del backlog.
- `verify_hist_editorial.sql` y `verify_ohm_ids.sql` en verde; el espejo `geo.*` (sección 6
  de `verify_modelo_entidad.sql`): 55 lindes, 55 copias, 0 distintas. El resto de
  `verify_modelo_entidad.sql` no aplica en esa copia (la plantilla no trae `geo.entidad`
  de países).
- `ingest/tests/test_hist_lindes_db.py` (con `DATAMAPS_TEST_DB`) repite el ciclo entero con
  tres polities de juguete: entra, segundo sync sin cambios, carga repetida sin cambios,
  rechazo de una editorial que tapa en parte, OHM la arregla (redundante, sin pintar dos
  veces, tercer sync sin cambios) y retirada con `en_ohm`.

Coste de `hist.v_shape` (EXPLAIN ANALYZE, 4.800 lindes sintéticas en 1.500 territorios, el
volumen de OHM; caché caliente, mediana de tres):

| Consulta | 114 | 154, sin editoriales | 154, 50 editoriales |
|---|---|---|---|
| `elegidas` de `getGeomPaisesHist` (1899-01-15) | 3,3 ms | 3,5 ms | 4,5 ms (114: 4,0) |
| `count(*)` de la vista entera | 5,1 ms | 4,8 ms | 4,4 ms (114: 5,0) |
| `hist.lindes_en('1899-01-15')` | — | 7,1 ms | 7,0 ms |

La vista son dos ramas (`UNION ALL`): las editoriales, y el resto con un *hash anti join*
contra ellas. Con un `OR` en el mismo `WHERE` el `NOT EXISTS` era un subplan por linde y la
vista entera tardaba el doble (8,8-9,4 ms). `hist.huecos_ohm()` en ese volumen, con 292
saltos de cronología: 7,8 s (es un informe, no algo que lea la web).

## Orden de despliegue

1. Web que no lee `hist.polity.note`.
2. `migrate up` (133 grafía canónica, 134 piezas de la sincronización) y
   `VACUUM (ANALYZE) hist.territory_shape`.
3. `datamaps-ingest hist-ohm-sync --dry-run`, revisar, y sin `--dry-run`.
4. `datamaps-ingest hist-reparto` (migración 143): **después de cada `hist-ohm-sync`**.
   Las series repartidas a las polities (`referencia=epoca`) se calculan con las
   áreas de cada linde dentro de los países actuales, que son una caché por
   `shape_id` (`hist.reparto_area`, `hist.reparto_solape`). La sincronización
   sustituye lindes y sus `shape_id` nuevos se llevan esa caché en cascada: hasta que
   `hist-reparto` mide las nuevas, los pesos y los valores repartidos se quedan con
   las lindes de antes. Solo mide lo que falta (minutos, no horas). Detalle en
   [`ingesta-maddison.md`](./ingesta-maddison.md#referencia-territorial-y-reparto).

Para las lindes editoriales (154), en este orden:

1. `migrate up` (154). `hist-ohm-sync` exige la 154 (escribe las columnas nuevas del
   informe) y la 160 (lee sus vistas y reapunta `hist.equivalencia`): el sync nuevo no corre
   sobre una BD sin ellas. `hist-reparto` y `hist-lindes-load` también exigen la 160.
2. Imagen nueva de la ingesta (worker): `hist-lindes-load` y el informe ampliado.
3. `datamaps-ingest hist-ohm-sync --dry-run` y sin él (rellena vigencia, extensión,
   extremos y `fixme` del informe).
4. `datamaps-ingest hist-lindes-load --dry-run` y sin él.
5. `datamaps-ingest hist-reparto` (la linde editorial es una linde nueva).
6. La web no cambia: `hist.v_shape` ya enseña la editorial. La tarea del reparto por proxy
   (07) lee `hist.lindes_en` y hereda la precedencia, que es lo buscado.

Sustituye a `scripts/load_ohm_countries.py` (queda solo `--solo-cobertura`);
`scripts/load_ohm_codes.py` ejecuta suelto el paso 6.
