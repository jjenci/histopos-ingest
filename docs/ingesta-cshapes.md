# CShapes 2.0: fronteras de iure, 1886-2019 (`hist-cshapes-sync`)

[CShapes 2.0](https://icr.ethz.ch/data/cshapes/) son las fronteras de iure de estados y territorios
dependientes de 1886 a 2019. Cada fila es un tramo de una unidad (un gwcode), con precisión de día.
Entra en su **propia interpretación** (`cshapes_2_0`), aislada: no cambia el mapa por defecto y no
alimenta ningún derivado.

**Licencia: CC BY-NC-SA 4.0.** Es no comercial y hereda: nada derivado de esta fuente sale sin esa
licencia, y la web la enseña solo con `DATAMAPS_PERMITIR_NO_COMERCIAL`. Cita obligatoria:

> Schvitz, Guy, Seraina Rüegger, Luc Girardin, Lars-Erik Cederman, Nils Weidmann, and Kristian Skrede
> Gleditsch. 2022. "Mapping The International System, 1886-2017: The CShapes 2.0 Dataset." *Journal
> of Conflict Resolution* 66(1): 144–61.

Esa es la que pide la web del dataset, literal. Crossref da otro orden de autores y otro título
(Schvitz, Girardin, Rüegger, Weidmann, Cederman, Gleditsch, «…1886-2019…»,
[10.1177/00220027211013563](https://doi.org/10.1177/00220027211013563)).

La web enseña el rótulo corto (`atribucion`) y, en `aviso`, esa cita, el DOI y lo
modificado, que CC BY-NC-SA 4.0 exige indicar: «Modificado: geometría reparada, fechas convertidas a final
exclusivo y estatus añadido del paquete R cshapes 2.0». Es `Lote.aviso`, que la carga escribe en
`hist.interpretacion_fuente`. Hasta la primera carga la vista da la forma corta de la semilla de la 160,
pero entonces no hay ninguna linde que atribuir. `Fuente.atribucion` e `hist.source.attribution` conservan
esa forma corta, como pide el diseño para las cuatro fuentes.

## Comando

```bash
datamaps-ingest hist-cshapes-sync [--archivo CShapes-2.0.geojson --archivo-extra cshapes_2.0.tar.gz]
                                  [--guardar F] [--dry-run] [--permitir-borrado]
```

- Sin ficheros, baja los dos de las URL fijadas en `catalogs/hist_fuentes_versiones.csv`
  (≈30 MB) y los registra en el raw lake (`raw_sources = cshapes_2_0`).
- `--archivo` exige también `--archivo-extra`: una carga pensada sin red no se pone a bajar el
  paquete por su cuenta. Los dos pasan por el mismo sha256; un fichero que no coincide no se ingiere
  (`VersionNoFijada`). `--archivo-extra` reconoce el paquete por su sha256, no por su nombre.
- `--dry-run` hace toda la carga y la deshace, con los contadores de verdad. No registra la descarga.
- `--permitir-borrado` confirma una carga que el freno de seguridad pararía (lote vacío, o más del
  20 % de lindes o unidades borradas, o más del 5 % rechazadas por la BD). Solo desde la terminal: el
  worker no lo expone. No hay que usarlo en una carga normal, y si salta hay que mirar por qué.
- Desde la cola (`ops.comando`): `hist-cshapes-sync` con `dry_run`.

Es idempotente: la segunda ejecución sobre lo mismo no cambia nada. Si ChronoAtlas se carga o cambia
entre dos ejecuciones, la siguiente sí cambia las equivalencias que dependen de sus cruces.

## Flujo

1. **Captura** (`sources/cshapes.py`). Dos ficheros, los dos fijados por sha256:
   - `CShapes-2.0.geojson`, de la web del ICR: las fronteras con el detalle completo.
   - `cshapes_2.0.tar.gz`, de CRAN: `status`, `owner` y `b_def` solo están ahí.
2. **Paquete R**. Lo que se lee es `inst/extdata/cshapes_2_gw.topojson.xz`, y de él solo las
   propiedades, no la geometría. Es JSON comprimido con xz: se abre con `tarfile` y `lzma` de la
   biblioteca estándar, en memoria, sin extraer nada a disco y **sin ejecutar nada de R**. Las 710 filas
   casan una a una con el GeoJSON por (gwcode, primer día, último día). Si alguna no casa, los dos
   ficheros no son de la misma versión y la carga aborta antes de escribir.
3. **Fechas** (ver [Decisiones](#decisiones)). De las columnas de año, mes y día, con el final
   exclusivo. Las cadenas `gwsdate`/`gwedate`, que van un día por detrás, solo se contrastan.
4. **Geometría** (`hist_fuentes.normaliza_geometria`): se repara con shapely, en la rejilla de 1e-7°,
   sin `ST_MakeValid`. Una fila que no se puede reparar va al informe como `rechazada`.
5. **Unidades, lindes y relaciones**. Una unidad por gwcode (`dataset_unit`), una linde por fila,
   `colony_of`, `protectorate_of` o `dependency_of` por cada fila dependiente, con la vigencia de la
   fila.
6. **`carga_extra`**. Los vínculos `occupies`, los cruces de `staging.hist_cruce`
   (`dataset = 'cshapes_2_0'`) como evidencia de identidad, con su vigencia y su licencia, y las dudas de
   lo que esos cruces no cubren (ver [Por nombre](#por-nombre)). Si ChronoAtlas no se ha cargado, CShapes
   carga igual, sin esa evidencia.
7. **Identidad** (`hist_fuentes.resuelve_identidad`). `hist.equivalencia` con
   `licencia_evidencia = 'CC-BY-NC-SA-4.0'`; lo dudoso, a `staging.hist_identidad_propuesta`. Nunca se
   funde nada.

## Decisiones

**Dos copias del paquete 2.0.** La de CRAN (`7a2697…`) y la del ICR (`6708b2…`, la que usó ChronoAtlas)
tienen el mismo `cshapes_2_gw.topojson.xz`, byte a byte: solo cambian `DESCRIPTION` (CRAN añade
`Repository` y `Date/Publication`) y `MD5`. Las dos traen las columnas. Se fija CRAN porque el servidor
del ICR no responde desde algunos centros de datos (migración 051) y porque CRAN no reescribe una versión publicada; si
publica otra, esta pasa a `src/contrib/Archive/cshapes/`.

**La licencia de `status`, `owner` y `b_def` es ambigua.** El `DESCRIPTION` del paquete dice
«GPL (>= 2)» y la web del dataset licencia los datos como CC BY-NC-SA 4.0; el paquete no tiene ningún
fichero de licencia propio para los datos. Decisión del usuario (2026-11-04): **se importan, tratadas
como CC BY-NC-SA 4.0**, la más restrictiva. No se usa la GPL como vía para un uso comercial. ChronoAtlas
hizo lo mismo y pidió confirmación a los autores el 2026-09-27; en el commit fijado seguía sin
respuesta. Consta en `hist.source.note`.

**Las cadenas de fecha no se usan.** «31.12.1885 23:00:00» es el 1 de enero de 1886: es la medianoche de
Europe/Zurich escrita en UTC (22:00 en verano). Las 1.420 cadenas van un día por detrás y las 1.420
coinciden con las columnas al corregirlas (`dia_de_cadena`, `cadenas_incoherentes = 0`). El contraste se
queda para que una versión con otro convenio se note.

**Final inclusivo → exclusivo.** `end = último día + 1`. Dos filas seguidas no dejan hueco ni solape.

**Los bordes de los datos.** El 1886-01-01 (128 filas) y el 2019-12-31 (181) no son una fundación ni un
final, y la nota de la linde lo dice.
- La linde se queda en esos bordes, sin abrirla: pintar el mapa de 2019 en 2025 sería atribuir a CShapes
  algo que no afirma (`hist.shape_de('cshapes_2_0', '2020-01-01')` no devuelve nada), y un inicio abierto
  pintaría 1886 desde siempre. El reconocimiento proponía `end_latest` NULL en esas 181 filas, como el
  `ongoing` de ChronoAtlas; se descartó por esto.
- La **unidad** sí queda abierta por el final (`end_earliest = 2020-01-01`, sin `end_latest`): que los
  datos acaben no dice que Jamaica acabe.

**Fechas por defecto (día 1 del mes, 1 de enero).** El codebook avisa de que, sin saber el día, ponían
esos, sin marcarlo. No se puede distinguir un valor por defecto del 1993-01-01 de Chequia. Ese día puede
caer en cualquier lado del corte, y se anota en los tres casos:
- el primer día de la fila;
- el día siguiente al último;
- el propio último día: Estonia acaba el 1940-06-01, Vietnam el 1893-01-01. Son 24 filas. Si la siguiente
  empieza justo el día 2, lleva la misma duda, porque es el mismo corte.

Este último caso amplía el criterio de ChronoAtlas, que solo mira el final exclusivo, y no todas esas fechas
son por defecto (Marruecos, 1956-03-01, se independizó el 2 de marzo). Por eso solo se dice «quizá».
- `precision` sigue en `day`: es lo que afirma la fuente, y bajarla mentiría sobre las fechas reales.
- La nota de la linde y `detalle.precision_inicio`/`precision_final` dicen «quizá de año» o «de mes».
- En el inicio, `start_latest` llega hasta el final de ese año o mes, sin pasar del último día de la
  fila: `certain` se estrecha, `possible` (lo que se pinta) no cambia.
- En el final, los cuatro puntos no cambian: ampliar `end_latest` solaparía la fila con la siguiente y
  lo que se pinta dependería del desempate.

**Una fila, una linde.** 213 filas tienen la geometría de la anterior: el corte es de estatus o de capital
(Jamaica, 1962). No se funden, porque cada una lleva su estatus y su fila de informe. Los huecos (Serbia,
1918-2006; los Bálticos, 1940-1991) no son datos perdidos: constan en la nota de la unidad.

**Una unidad no es un régimen.** El 710 es Qing, la República y la RPC; sus cortes son cambios de frontera,
no de régimen (1912 cae dentro de la fila 1899-1912). No se trocea ninguna fila. `hist.equivalencia` lleva
la vigencia de cada tramo:

| Unidad | Destino | Tramo | Método |
|---|---|---|---|
| 710 | Qing | 1886-01-01 a 1912-01-01 | cruce de ChronoAtlas |
| 710 | República de China | 1912-01-01 a 1949-12-08 | cruce de ChronoAtlas |
| 710 | RPC | desde 1949-12-08 | cruce de ChronoAtlas |
| 713 | República de China | desde 1949-12-08 | cruce de ChronoAtlas |

**Estatus → relación con el `owner`.**

| `status` | Filas | Qué es |
|---|---:|---|
| `independent` | 365 | Nada |
| `colony` | 219 | `colony_of` |
| `protectorate` | 62 | `protectorate_of` |
| `mandate` | 23 | `dependency_of` (el vocabulario ya pone ahí los mandatos) |
| `occupied` | 39 | Vínculo `occupies` del `owner` sobre el territorio de la unidad, sin relación: ocupar no es dependencia ni soberanía |
| `N/A` | 2 | Nada (Marruecos, 1904-1912) |

El codebook lista también «leased territory», pero no sale en los datos. Los `owner` 0 (Danzig) y 1 (West
Irian, 1962-63) no son un gwcode y el codebook no los explica. Probablemente son la Sociedad de Naciones y
la ONU, pero la fuente no lo dice: esas filas se cargan, porque la frontera no depende de esto, sin relación y con una
nota. El `owner` no recibe un `sovereign_of` sobre la unidad: la tubería toma ese vínculo como el territorio de
cada unidad.

**`b_def = 0` (80 filas)**: «fronteras parcialmente indefinidas». `boundary_kind = 'frontier_zone'`,
`certainty = 'schematic'` y una nota. El resto, `linear` y `approximate`.

**Capitales.** Caben sin forzar: en la nota de la linde y en `detalle.capital` del informe. No se crean
asentamientos ni eventos.

<a id="por-nombre"></a>**Por nombre: sí.** `casa_por_nombre` sigue activo. Una unidad multi-régimen podría
parecer el caso que lo invalida, pero el tramo guardado es unidad ∩ destino: Turkey casa con Türkiye solo
desde 1924, y Germany con el Reich solo hasta 1918. `FRACCION_VIGENCIA_NOMBRE` deja fuera lo que cubre poco
de la unidad (Serbia), que va a `casamiento_dudoso` y lo mira una persona.

Los alias salen del propio `cntry_name`, también fuera de los paréntesis: «Italy/Sardinia» da Italy y
Sardinia, y «Vietnam, Democratic Republic of» da Vietnam y Democratic Republic of Vietnam. La única grafía
añadida a mano es «Bosnia and Herzegovina» (`GRAFIAS`). Con estos alias casan tres unidades que antes no
tenían ni equivalencia ni duda, las tres miradas a ojo: Italia (325 → Q38 desde 1946, con el Reino de Italia
en duda), Vietnam (816 → Q881 desde 1976) y Bosnia (346 → Q225 desde 1992). «Korea», «Congo» y «Yemen» no
casan con nada nuevo: las polities con esos nombres no pasan el IoU.

**Lo que un cruce no cubre.** Una unidad con alguna evidencia aceptada se salta entero el paso por nombre de
`resuelve_identidad`, incluso si esa evidencia es un `contiene`. El tiempo sin cruce se quedaría sin
equivalencia y sin duda: Rusia, con cuatro cruces hasta 1991, y nada de la Federación. Así que `carga_extra`
busca por nombre en lo que los cruces `misma` y las decisiones humanas no cubren, con el mismo umbral de IoU,
y lo manda a `casamiento_dudoso` con `evidencia.origen = 'cshapes.fuera_de_los_cruces'`. **Nunca lo casa
solo**: hay un cruce que dice otra cosa de otro tiempo, y cómo encajan los dos lo decide una persona. Son 7
unidades:

| Unidad | Candidatos por nombre | Días sin cubrir |
|---|---|---:|
| 200 United Kingdom (solo tiene `contiene`) | Q145 | 39.109 |
| 220 France (solo tiene `contiene`) | Q142 | 30.316 |
| 365 Russia (Soviet Union) | Q159 | 13.886 |
| 712 Mongolia | `ohm_relation:2694470` | 13.837 |
| 760 Bhutan (antes de 1949) | Q917 | 23.010 |
| 770 Pakistan | `ohm_relation:2801000`, `ohm_relation:2801022` | 899, 26.048 |
| 775 Myanmar (Burma) | Q2376315, Q836 | 3.930, 14.610 |

El Reino Unido y Francia casarían solos por nombre si un `contiene` no bloqueara ese paso, pero eso es regla
de la tubería común. Una decisión nueva en `hist_identidad_revisada.csv` quita su duda en la carga siguiente,
no en la que entra, porque estas dudas se calculan antes de aplicar el catálogo.

**Los pares mirados a ojo.** Se miraron los que salían sin cruces, sin contrastar cada uno con otra fuente, y
dos están claramente mal. Están en `DUDAS_CONOCIDAS`, como duda con ese candidato, lo que basta para que el
nombre no los case:
- 710 → Q865: la República de China sigue abierta en OHM (Taiwán), y el nombre le daba la unidad 710 también
  bajo la RPC. Con los cruces de ChronoAtlas sale bien; la duda queda pendiente para quien la revise.
- 678 → Q878: la polity de OHM de los Emiratos lleva también los nombres de Yemen (ver
  [Lo que queda](#lo-que-queda)).

**Cruces de ChronoAtlas.** Lo que hay en `staging.hist_cruce` son 117, de los que 40 son evidencia:
- `same-state` es `misma`.
- `dependency` (el destino administró un territorio de esta unidad: `cshapes-200` → British Raj) es
  `contiene`, con el tipo original en `evidencia`. `dependencia_de` diría lo contrario, que el Reino Unido
  depende del Raj. Ninguna relación de la 160 lo expresa bien, y `contiene` aquí no es inclusión geométrica:
  en CShapes son unidades disjuntas (IoU entre 0 y 0,0002). El texto de la evidencia lo avisa.
- Los 77 que apuntan a `cliopatria-…` no pueden ser una equivalencia, que solo admite polities por defecto:
  se quedan en staging y se cuentan (`cruces_a_otro_dataset`).
- Sin `revisado`, baja a `possible`. Un cruce con fecha ilegible, tipo desconocido u origen que no
  es `cshapes-<gwcode>` se cuenta y no se usa.

## Filas que no entran

Todas al informe, `hist.fuente_informe`, con su motivo. En la instantánea fijada no sale ninguna.

Son ficheros separados, así que lo normal es que el paquete R conserve la fila rota del GeoJSON. Esa fila del
paquete no cuenta como desacuerdo entre versiones: se empareja por su clave y, si la fecha es ilegible, se
descuenta una del mismo gwcode. **Una fila sin gwcode no se puede emparejar con nada**: si el paquete la
conserva, la carga aborta, y el mensaje lo dice.

| Estado | Motivo |
|---|---|
| `omitida` | `sin_gwcode`, `sin_nombre`, `fecha_ilegible` (incluidos el año 0 y los negativos: CShapes empieza en 1886, y son filas rotas, no fechas a. C.), `final_anterior_al_inicio`, `fila_repetida` |
| `rechazada` | `geometria_vacia_tras_reparar`, `geometria_irreparable`, `geometria_rechazada_por_la_bd` |

Una fila rechazada no deja nada: ni su relación, ni su unidad si era la única.

## Verificación

```bash
docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q < scripts/verify_fronteras_hist.sql
docker exec -i datamaps-db psql -U datamaps -d datamaps -At < scripts/metricas_ohm.sql   # tiene que dar lo mismo antes y después
```

Pruebas: `tests/test_cshapes.py`, con una mini-instantánea real (`tests/fixtures/cshapes/`, CC BY-NC-SA 4.0,
ver su README). Las de BD necesitan `DATAMAPS_TEST_DB`, y corren en una transacción con `ROLLBACK`.

## Contrato con la web

- Se lee con `hist.shape_de('cshapes_2_0', fecha)` y, antes, `hist.v_interpretacion_licencia`:
  `no_comercial` y `share_alike` son verdaderos, y hay que enseñar la atribución (el rótulo corto) y
  el aviso (la cita completa, el DOI y lo modificado): el primero sobre el mapa y los dos en cada
  exportación.
- `hist.shape_de.nombre`: el `cntry_name` tal cual («Russia (Soviet Union)»). Los alias entre paréntesis
  son nombres `alternative` de la unidad. `polity_kind = 'dataset_unit'` y `codigo = 'cshapes_gw:<gwcode>'`.
- Fechas: `possible = [start_earliest, end_latest)`, con final exclusivo. **La capa acaba el 2019-12-31**: a
  partir del 2020-01-01 no hay ninguna linde, y eso no es un fallo.
- `boundary_kind = 'frontier_zone'` / `certainty = 'schematic'`: fronteras parcialmente indefinidas.
- Estatus de una unidad en una fecha: `hist.relation` (`attrs.status`, `attrs.owner_gwcode`), los vínculos
  `occupies` de `hist.v_tie_interp`, o `detalle` de `hist.fuente_informe`. Ninguna de esas filas sale en
  `hist.v_relation` ni en `hist.principal_en`: solo leen la interpretación por defecto.
- Identidad: `hist.equivalencia`, con su vigencia. Una unidad tiene varias filas `misma` y hay que elegir por
  fecha, como `hist.shape_de.destino_entidad_id`. `licencia_evidencia = 'CC-BY-NC-SA-4.0'` en todo lo que se
  apoya en esta fuente.
- **`relacion = 'contiene'` aquí significa «administró una dependencia», no una inclusión geométrica**: la fila
  200 → Bhután no dice que el Reino Unido contenga Bhután en el mapa, y su `iou` es 0. El `kind` original está
  en `evidencia`. `hist.shape_de` solo lee `misma`, así que no afecta a lo que se pinta.

## Medidas (2026-11-05, instantánea completa, BD desechable con copia de `hist.*` de dev en la 160)

| Medida | Valor |
|---|---:|
| Filas leídas | 710 |
| Omitidas / rechazadas | 0 / 0 |
| Unidades / lindes | 252 / 710 |
| Geometrías reparadas | 11 |
| Relaciones: `colony_of` / `protectorate_of` / `dependency_of` | 219 / 61 / 22 |
| Vínculos `occupies` | 39 |
| Filas dependientes sin relación (`owner` 0 y 1, `N/A`) | 4 |
| `b_def = 0` | 80 |
| Inicios y finales en el borde de los datos | 128 / 181 |
| Inicios con duda: de año / de mes | 38 / 62 |
| Finales con duda: de año / de mes | 35 / 70 |
| Filas con la geometría de la anterior | 213 |
| Cadenas de fecha corregidas / incoherentes | 1.420 / 0 |
| Con cruces: equivalencias `misma` / `contiene` | 141 (27 por cruce, 114 por nombre) / 12 |
| Unidades casadas / sin casar | 132 / 120 |
| Propuestas (`casamiento_dudoso`) | 67, 7 de ellas por lo que los cruces no cubren |
| Sin cruces (ChronoAtlas vacío): unidades casadas / dudas | 126 / 64 |
| Cruces leídos / como evidencia / a otro dataset | 117 / 40 / 77 |

| Tiempo | |
|---|---:|
| Normalizar (con geometría) | 4 s |
| `--dry-run` (desde cero) | 54 s sin otra carga; 2 min 2 s con otras en la misma BD |
| Carga real (desde cero) | 1 min 8 s, con otras cargas en la misma BD |
| Segundo run | 47 s, `cambios = {}` |

Lindes vigentes en `hist.shape_de`:

| Fecha | Lindes | Con destino | Millones de km² |
|---|---:|---:|---:|
| 1886-01-01 | 128 | 34 | 111,2 |
| 1900-07-01 | 151 | 39 | 129,9 |
| 1914-07-01 | 150 | 43 | 129,9 |
| 1938-07-01 | 173 | 57 | 132,0 |
| 1950-07-01 | 172 | 72 | 132,0 |
| 1990-07-01 | 158 | 90 | 132,0 |
| 2019-12-31 | 181 | 109 | 132,0 |
| 2020-01-01 | 0 | 0 | 0 |

**Aislamiento**, comprobado tras la carga: `scripts/verify_fronteras_hist.sql` da OK; ninguna fila de CShapes en
`hist.v_shape`, `hist.v_relation`, `hist.v_polity`, `hist.lindes_en`, `hist.shape_tierra`, `hist.linde_editorial` ni
`geo.entidad_codigo`; y `geo.sincronizar_hist_polity()`, en una transacción con `ROLLBACK`, deja `geo.entidad`,
`geo.entidad_codigo` y `geo.entidad_frontera` con el mismo número de filas.

`scripts/metricas_ohm.sql` dio lo mismo, línea a línea, en la primera carga completa. Tras tres recargas desde cero,
una línea cambia: `polities_con_huecos_lag` da 126 en vez de 125. **No es un cambio de datos.** Esa consulta ordena
con `lag(...) ORDER BY lower(possible)`, sin desempate, y el orden entre iguales depende del plan: con los mismos
datos, desempatando por `upper(possible)`, da 123 en un sentido y 127 en el otro. Las 4.139 lindes de la
interpretación por defecto tienen la misma huella (`md5` de `id` y `possible`) que en la BD dev.

## Lo que queda

- Una persona tiene que revisar los `casamiento_dudoso`, y hacer firmes sus decisiones en
  `catalogs/hist_identidad_revisada.csv`.
- De las 120 unidades sin casar, 49 tienen duda y 71 no tienen ni equivalencia ni duda. No es un
  resultado limpio. Por qué se quedan fuera estas últimas:

  | Motivo | Unidades | Ejemplos |
  |---|---:|---|
  | Ningún nombre igual en una polity por defecto | 49 | Colonias y territorios sin polity (Alaska, Natal, Perak), y estados con otro nombre (260 German Federal Republic, 484 Congo) |
  | Nombre igual, IoU igual o menor que 0,3 | 16 | Islas (Jamaica, Bahamas, Malta, Fiji, Maldives) |
  | Nombre igual, vigencias disjuntas | 5 | 210 Netherlands (la polity con ese nombre es anterior), 817 Vietnam, Republic of |
  | Nombre igual, sin lindes coetáneas que medir | 1 | 652 Syria |

  Lo de las islas es lo que más se nota. Los polígonos de OHM abarcan bastante más que la tierra (Jamaica:
  11.028 km² en CShapes, 14.716 y 50.966 en dos lindes de OHM), así que el IoU da 0,297 frente al umbral de 0,3, y
  la tubería no deja duda de un nombre con IoU bajo. Los que son el mismo estado con otro nombre van al catálogo:
  `GRAFIAS` solo admite la misma cosa escrita de otra forma.
- El IoU se mide sobre `geom_simple`, y `ST_SimplifyPreserveTopology` no da siempre lo mismo: con el mismo
  `geom_core` (0 de 710 distintos), dos cargas desde cero dieron `geom_simple` distinta en 56 filas, y el IoU varía
  en el cuarto decimal (Norway, 0,5945 y 0,5947). Una segunda carga no reescribe las filas, así que sigue sin
  cambios. Un par pegado a un umbral sí podría cambiar de lado si se recarga desde cero.
- La polity Q878 de OHM (Emiratos Árabes Unidos) lleva también los nombres de Yemen (`Yemen`, `اليمن`). Es un
  dato de la interpretación por defecto, y lo tendría que corregir `hist-ohm-sync` o una linde editorial.
- Confirmar con los autores la licencia de `status`, `owner` y `b_def`. Si dijeran otra cosa, hay que
  recargar sin esas columnas.
- `hist_fuentes.VIGILABLES` solo vigila el GeoJSON. Una versión nueva del paquete no avisa, pero tampoco se
  ingiere: su sha256 no coincidiría.

## Orden de despliegue

1. `migrate up` (hasta la 160).
2. Imagen del worker con `sources/cshapes.py` y `catalogs/hist_fuentes_versiones.csv`, que trae la fila del
   paquete. Sin esa fila, `capturar` no sabe qué paquete pedir y aborta.
3. `hist-chronoatlas-sync`, si se quieren ya los cruces. CShapes carga igual sin ellos; una carga posterior de
   ChronoAtlas pide volver a lanzar `hist-cshapes-sync` para que se note.
4. `datamaps-ingest hist-cshapes-sync --dry-run`, y mirar los contadores: 710 lindes, 252 unidades, ningún
   rechazo.
5. `datamaps-ingest hist-cshapes-sync`. `--permitir-borrado` no hace falta en una carga normal; si el freno
   salta, léelo primero: no se ha confirmado nada.
6. `REFRESH MATERIALIZED VIEW hist.cobertura_anual`, si aún no se hizo tras la 160. Esta carga no la cambia,
   porque solo cuenta la interpretación por defecto.

Si el servidor del ICR no responde desde la máquina de la ingesta, hay que subir `CShapes-2.0.geojson` a mano y lanzarlo con
`--archivo` y `--archivo-extra`.
