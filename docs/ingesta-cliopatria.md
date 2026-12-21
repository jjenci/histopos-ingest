# Cliopatria: fronteras históricas (`hist-cliopatria-sync`)

[Cliopatria](https://github.com/Seshat-Global-History-Databank/cliopatria) es un dataset de
entidades políticas de todo el mundo, de 3400 a. C. a 2024, del Seshat Global History Databank
(CC BY 4.0). Cada fila dice el `Name` de la entidad, su polígono y los años en que vale. Se carga en
su propia interpretación, `cliopatria`, sin tocar el mapa por defecto (OHM): reglas en la cabecera
de la migración 160 y en `hist_fuentes.py`.

## Comando

```bash
datamaps-ingest hist-cliopatria-sync [--archivo F.zip] [--guardar F.zip] [--dry-run] \
                                     [--permitir-borrado]
```

- Sin `--archivo`, descarga el zip del tag fijado (46 MB, 3 s) y lo registra en el raw lake
  (`raw_sources = cliopatria`). `--archivo` pasa por la misma comprobación de sha256: un fichero
  distinto del de `catalogs/hist_fuentes_versiones.csv` no se ingiere.
- `--dry-run` hace TODA la carga en una transacción y la deshace; imprime los contadores de verdad,
  y el freno de seguridad salta igual. No registra la descarga.
- `--permitir-borrado` confirma una carga que el freno pararía: un lote vacío o que se lleve más
  del 20 % de las lindes o las unidades (mínimo 20), o que la BD rechace más del 5 %. **Solo desde
  la terminal** (el worker no lo expone). Ninguna versión nueva debería necesitarlo sin más: antes,
  mira el `--dry-run`. Una unidad que se va se lleva sus lindes, sus relaciones, sus equivalencias
  y sus decisiones humanas (`equivalencias_humanas_perdidas`).
- Desde la cola (`ops.comando`): `hist-cliopatria-sync` con `dry_run`.

Es idempotente: la segunda ejecución sobre la misma instantánea da `hist_fuentes.cambios` vacío.

Exige la migración **160**.

## Flujo

1. **Captura** (`capturar`). El zip del tag `v0.2.1` (commit `5f433377`, sha256 `e10a4e42…`). Dentro
   hay un solo GeoJSON cuyo nombre cambia entre versiones (el README dice `cliopatria.geojson`, la
   v0.2.1 trae `cliopatria_polities_only_v021.geojson`), así que se busca en la lista del zip.
2. **Fechas** (`vigencia_filas`). `FromYear` y `ToYear` son enteros inclusivos y astronómicos: **el
   año 0 existe** y las filas lo usan como cualquier otro (Roman Empire -14..0 y luego 1..5; ninguna
   acaba en -1). Una fila vale `[FromYear-01-01, (ToYear+1)-01-01)`, con precisión `year`:

   | Fila | `start_earliest` | `end_latest` (exclusivo) |
   |---|---|---|
   | Roman Empire -14..0 | `0015-01-01 BC` | `0001-01-01` |
   | Roman Empire 1..5 | `0001-01-01` | `0006-01-01` |
   | Elam -3200..-2701 | `3201-01-01 BC` | `2701-01-01 BC` |
   | Gabon 2024..2024 | `2024-01-01` | `2025-01-01` |

   Lo anterior al 4713 a. C. no cabe en `date` y va al informe (hoy, nada: el mínimo es -3400).
3. **Clases de fila**.
   - Polity base (12.064): una linde de su unidad, `certainty=approximate`,
     `evidence_kind=reconstructed`, `src_ref = cliopatria:<Name>|<From>|<To>` y el mismo texto de
     locator, que es como citan las filas las issues de la fuente.
   - `Type=RELATION` (385): al informe, `fila_relation`. No es una unidad.
   - Agrupación con `Components` (1.348, «(British Empire)»): al informe,
     `agrupacion_con_components`. Son la unión de sus miembros: como lindes, cada sitio se pintaría
     dos o tres veces. Pero son 43 **unidades sin ninguna linde**, porque `MemberOf` siempre apunta a
     una de ellas.
4. **Geometría** (`hist_fuentes.normaliza_geometria`). Reparada en Python, en la rejilla de 1e-7°.
   Lo irreparable se rechaza con su motivo y no se lleva la carga. Las 13 inválidas de la v0.2.1
   son todas de agrupaciones, que no se cargan: de las polities base no hay que reparar ninguna.
5. **Unidades** (`_unidad`). `clave = Name` (exacto: Han y Hán son dos, ver abajo). `kind =
   dataset_unit`. La vigencia es el **casco** de sus filas, también las rechazadas. Los huecos (414
   en las polities base y 8 en las agrupaciones; los 427 del reconocimiento contaban además 5 en las
   RELATION) no están en la vigencia sino en sus lindes, que es lo que se pinta, y en la nota:
   «Sin filas en los años -2700..-2201.» Si una fila llega al último año de los datos, la nota dice
   que no es el final del Estado.
6. **Códigos**. `cliopatria` (primario, el Name), `wikidata_fuente` (lo que declara, sin verificar)
   y `seshat` (uno por cada id; hay filas con varios separados por `;`).
7. **Relaciones** (`_relaciones`). `MemberOf` → `hist.relation` `member_of` entre unidades; las filas
   contiguas son un solo tramo (de 2.765 referencias salen 423). Lo que no apunta a una unidad queda
   en la nota. `Components` no se usa, porque lo cubre `MemberOf` salvo 29 referencias de la propia
   fuente («(Warring States China)» de -480 con Xu, Wey, Yue…), que se cuentan
   (`components_sin_member_of`).
8. **QID** (`valida_qids`). Ver [abajo](#los-qid-no-se-dan-por-buenos).
9. **Cruces de ChronoAtlas** (`carga_extra`). Ver [abajo](#los-cruces-de-chronoatlas).
10. **Carga** (`hist_fuentes.carga`). Una transacción. Luego casa la identidad (`resuelve_identidad`):
    con evidencia, y sin ella por nombre + vigencia + IoU. Nada se escribe sobre una polity de OHM:
    casar es una fila de `hist.equivalencia`, y la duda va a `staging.hist_identidad_propuesta`.

## Los QID no se dan por buenos

La columna `Wikidata` trae errores conocidos: Republic of China con Q148 (la RPC), Republic of Korea
con Q423 (Corea del Norte), Roman Empire con Q12544 (Bizancio), Slovakia con Q33946
(Checoslovaquia), Denmark con Q350186 (Cristóbal II)… Las issues #18, #24 y #28 de la fuente reportan
más. Por eso un QID solo es evidencia (`qid_verificado`) si pasa estas comprobaciones, para cada par
(Name, QID) de las polities base:

| Fallo | Regla | Pares que no la pasan (v0.2.1) |
|---|---|---|
| `enwiki_distinto` | El enwiki del QID es el campo `Wikipedia` de alguna de sus filas (sin distinguir `_`/espacio, guiones ni mayúsculas) | 121 |
| `p31_persona` | P31 no es Q5 | 16 |
| `p31_familia` | P31 no es Q8436 ni Q13417114 | 16 |
| `p31_no_politica` | P31 no dice que no sea una unidad política (`P31_NO_POLITICA`), salvo que otra clase diga que sí lo es (`P31_UNIDAD_POLITICA`) | 123 |
| `vigencia_incompatible` | Las filas de la evidencia y [P571, P576] se tocan con ±25 años | 58 |
| `qid_compartido` | Ningún otro Name base declara ese QID | 256 |

De los 1.545 pares, pasan 1.072 y **473** van a una propuesta `qid_sospechoso`, con lo que falla, el
enwiki, las clases y fechas de Wikidata y (si coincide con otra entrada del catálogo) el QID que
sugeriría el campo Wikipedia.

**`qid_verificado` significa «coherente con Wikipedia y Wikidata», no «es esta polity».** Que el
enwiki coincida no dice nada si el campo Wikipedia está igual de mal que el QID, y lo está a menudo:
Barghawata Conference lleva Casablanca en los dos, y Georgia, una página de desambiguación. Por eso
hacen falta las clases y las fechas, y aun así pasan cosas como Hashemite Arab Federation con
Q6000379 (Arab Iraq, una región), Duchies of Poland con el testamento de Boleslao III (sin P31) o
Kedah-Perlis District con Q213467 (Perlis, IoU 0,361). Quien decide de verdad es `resuelve_identidad`,
con la geometría, cuando OHM tiene una polity con ese QID: de los 1.072 pares, solo 379 acaban en una
equivalencia.

- La evidencia vale para las filas que pasan la primera comprobación, no para toda la unidad: el
  Spanish Empire de 1815 lleva Wikipedia=«History of Spain (1808–1874)» y se queda fuera. Las fechas
  se miden en esas mismas filas.
- **Las clases** (`P31_NO_POLITICA`) salen de mirar a mano las 419 clases de los QID de la v0.2.1:
  asentamientos y municipios, subdivisiones de un Estado actual, guerras y otros sucesos, partidos y
  organizaciones, accidentes geográficos, lenguas, religiones, periodos, y desambiguaciones, listas,
  títulos y cargos (26 de los 1.190 pares de antes eran páginas de desambiguación). Wikidata acumula
  clases, así que cualquiera de `P31_UNIDAD_POLITICA` las salva: Hamburgo es ciudad y ciudad-Estado.
  No descartan los yacimientos (Teotihuacan), las regiones históricas (Wallachia) ni los pueblos
  (Goths), porque ahí el QID suele ser lo que Cliopatria quiere decir. Caen también Names cuyo QID es
  correcto pero no es un Estado (Taliban, Kuomintang, Cuzco o Kathmandu como ciudades): es una duda
  que no cuesta nada, porque **ninguna de las 430 equivalencias depende de estos pares**. Una clase
  que nadie ha mirado pasa sin más: con una versión nueva, hay que repasar las clases nuevas.
- **La tolerancia es de 25 años, no de un siglo.** De los 15 pares que no compartían ningún año con su
  QID, los que están a 14 años o menos son el mismo Estado (Palmyrene Empire 261-269 con el de
  270-273) y los que están a 41 o más son otra cosa (Southern Liang 397-413 con la dinastía Liang de
  502-587; Republic of Baden 1849-1852 con la de 1918-1945). Lo que solo entra por la tolerancia se
  rebaja a `possible`, y la evidencia dice a cuántos años está.
- «Dinastía» (Q164950) no descarta: son 111 QID y la mayoría son justo los Estados de los que habla
  Cliopatria. Sí descarta «familia», aunque el QID sea también un Estado (Konbaung, Zirid): falsos
  negativos a propósito, los mira una persona.
- La regla del QID compartido también para al dueño: PRC y Republic of China comparten Q148, y la
  RPC tiene razón. La propuesta lo señala con `unico_cuyo_wikipedia_coincide` (47), para revisarlos
  de una vez.
- La propuesta solo nombra el QID declarado: una duda bloquea casar **por nombre** con lo que
  nombra, y lo que sugiere Wikipedia suele ser justo el destino bueno.

Una evidencia que `resuelve_identidad` no acepta acaba también en una propuesta: 14 `qid_sospechoso`
más (la polity de OHM con ese QID es de otro tiempo: `las vigencias… no se tocan`; a ojo el QID parece
bueno en Duchy of Milan o Albania, pero no se han revisado una a una) y 11 `conflicto` (la geometría
lo contradice: casi todos son territorios muy pequeños, como San Marino, donde el IoU apenas dice
nada).

Si un cruce de ChronoAtlas llega a la polity que nombra un QID en duda, la duda lo dice
(`cruce_al_mismo_destino`). No se cierra: el QID sigue compartido o mal enlazado, y el cruce no cambia
eso. Hoy, 3: People's Republic of China (Q148), Democratic People's Republic of Korea (Q423) y Republic
of Uryankhay (Q56282578), casadas las tres por su cruce.

### El catálogo de Wikidata

Para que normalizar no use la red, las comprobaciones leen `catalogs/cliopatria_wikidata.csv`: QID,
enwiki, las clases P31 que deciden algo, P571 y P576 (años: el más antiguo y el más reciente, sin los
valores rechazados), de los 1.420 QID de la v0.2.1. Es CC0 y está en git; 65 KB. Se saca de las entidades
descargadas con `wbgetentities`, 29 ficheros `wd_qchunk_*.json` en la carpeta de la captura:

```bash
python -m datamaps_ingest.sources.cliopatria catalogo-wikidata \
    /datos/cliopatria/2026-11-04/wikidata catalogs/cliopatria_wikidata.csv 2026-11-04
```

Con una versión nueva de Cliopatria hay que bajar primero los QID nuevos: uno que no está en el
catálogo no se da por bueno (`sin_datos_de_wikidata`). Si cambian las listas de clases del módulo, hay
que regenerarlo: el catálogo solo guarda las clases de esas listas.

## Los cruces de ChronoAtlas

`carga_extra` lee `staging.hist_cruce` (`dataset = 'cliopatria'`, CC BY 4.0). `ref_origen` es
`cliopatria-<slug>`, con el `slugify` de su `import-cliopatria.ts` (`slug_chronoatlas`). Da una
evidencia `cruce_chronoatlas`, `probable` si está revisado, en este orden de cuentas:

- `cruces_slug_perdido`: sus cruces son de la **v0.2.0**, y un slug que ya no existe no se usa. Hoy,
  0 de 27.
- `cruces_slug_ambiguo`: `han` son dos Name (Han, el reino de Zhou, y Hán, de los Dieciocho Reinos).
  En su importación se fundieron; aquí no se adivina. Hoy, 0.
- `cruces_destino_sin_resolver`: el destino no es `wikidata:Q…` ni `ohm_relation:N`. Hoy, 0.
- `cruces_contradictorios`: un cruce `misma` y un QID verificado nombran polities distintas en el
  mismo tiempo. Va a una propuesta `cruce_contradictorio` y ninguno se acepta. Hoy, 0. Los cruces no
  traen fechas, así que el tiempo es el de las polities: el tramo donde coinciden unidad, polity y
  evidencia. Una polity y su sucesora son dos tramos, no una contradicción.

Sin cruces se carga igual. Son **evidencia de terceros**: si ChronoAtlas republica sus cruces, la
siguiente carga de Cliopatria cambia sus equivalencias (hay que relanzarla después).

## Decisiones

- **Las agrupaciones son unidades sin lindes.** Es lo único que permite guardar `member_of` entre
  unidades, porque `MemberOf` nunca apunta a una polity base. Su `hist.territory` no tiene lindes,
  así que `hist.shape_de` no las devuelve. Salen en `hist.v_polity_interp`, con su nota.
- **`ToYear=2024` se guarda tal cual** (final `2025-01-01`), por decisión de diseño, y la nota lo
  aclara. En `hist.shape_de('cliopatria', <2025 en adelante>)` no hay nada.
- **Las filas RELATION no se convierten**, aunque el vocabulario tendría `vassal_of` y `allied_with`:
  quedan en el informe con sus `Components`. Convertirlas es una decisión abierta.
- **Seshat solo sirve para enlazar.** Las condiciones de seshat-db.com dicen CC BY-SA para sus
  «Public Data»: no se importa nada de allí.
- **Nombre con paréntesis tal cual**: «(British Empire)» es otra unidad que «British Empire».

### Decisiones abiertas

- **Las 812 correcciones de la issue #28** no se usan: son de un tercero y su licencia no está
  aclarada. Tampoco las de #18 y #24. Haría falta preguntarlo en origen.
- **Revisar los QID compartidos.** 73 unidades tienen una polity de OHM con su QID y su único fallo
  es que otro Name lo comparte (Republic of Italy e Italian Republic con Q38). Es lo que más casadas
  costaría recuperar. Se hace en `catalogs/hist_identidad_revisada.csv`, una por una, no relajando
  la regla: la misma forma tienen los errores de verdad.
- **Convertir las filas RELATION**, si la web las llega a necesitar.

## Contrato con la web

- Hay que filtrar SIEMPRE por interpretación: `hist.v_shape_interp`, `v_name_interp`… o
  `hist.shape_de('cliopatria', fecha)`.
- Atribución y licencia: `hist.v_interpretacion_licencia`, que es lo que hay que enseñar. CC BY pide
  decir qué se ha cambiado: el texto («modificado: simplificado y fechas convertidas») ya lo hace.
- Identidad: `Unidad.clave` en `hist.entity_code` esquema `cliopatria`, primario. **No es estable
  entre versiones**: la v0.2.0 renombró polities.
- `wikidata_fuente` es lo que la fuente declara y puede estar mal: no sirve como identidad ni para
  enlazar a Wikidata sin más. Lo que sí se ha contrastado, también con la geometría, es
  `hist.equivalencia`; y su `metodo = qid_verificado` significa coherente con Wikipedia y Wikidata, no
  comprobado por una persona (eso es `revision_humana`).
- `seshat`: enlace a `https://seshat-db.com/core/polity/<id>`. Una unidad puede tener varios.
- Fechas: `possible = [start_earliest, end_latest)`, con final exclusivo y precisión `year`. Son los
  «frame years» de la fuente, no fechas de acontecimientos.
- Una unidad vigente no tiene por qué tener linde: dentro de un hueco, o si es una agrupación, no
  sale en `hist.shape_de`.

## Medidas (BD desechable, copia de dev en la 160, 2026-11-04)

| Medida | Valor |
|---|---|
| Filas leídas | 13.797 |
| Lindes cargadas | 12.064, 0 rechazadas, 0 reparadas |
| Omitidas | 1.348 `agrupacion_con_components`, 385 `fila_relation` |
| Unidades | 1.587: 1.544 con lindes y 43 agrupaciones |
| Huecos | 422 en 286 unidades |
| Relaciones `member_of` | 423 tramos, de 280 unidades a 43 agrupaciones |
| Códigos | 1.588 `wikidata_fuente`, 916 `seshat`, 0 de otro esquema |
| Equivalencias | 430 en 429 unidades: 379 `qid_verificado` (375 `probable`, 4 `possible`), 39 `nombre_vigencia_iou`, 12 `cruce_chronoatlas` |
| Propuestas | 486 `qid_sospechoso`, 23 `casamiento_dudoso`, 11 `conflicto` |
| Tiempos | Normalizar, 18 s. Primer `--dry-run`, 4 min 15 s; primera carga, 2 min 24 s; recargas sin cambio de lindes, unos 90 s (casi todo, el IoU contra OHM) |
| Memoria | Pico de 1,09 GB, al leer el JSON de 173 MB. El worker no tiene límite: si se le pone, tenerlo en cuenta |

Comprobaciones hechas en esa BD tras la carga:

- **Segundo run**: `hist_fuentes.cambios` → `{}`, y una huella de unidades, lindes (id incluido),
  equivalencias y propuestas (`actualizado_en` incluido) y relaciones igual antes y después.
- `scripts/metricas_ohm.sql`: igual que antes de cargar, salvo `polities_con_huecos_lag`, que no es
  determinista: su `lag` ordena solo por `lower(possible)`, y 18 territorios empatan ahí con finales
  distintos. Con los mismos datos ha dado 124, 125 y 126 (según el desempate, entre 123 y 127). Las
  4.138 lindes y las 1.518 polities de OHM no se han tocado: su `xmin` sigue siendo el de la copia.
  `scripts/verify_fronteras_hist.sql`: OK.
- Área de la fuente (`Area`) contra `ST_Area(geom_core::geography)` en las 12.064: mediana 0,01 %,
  máximo 1,9 %, ninguna por encima del 5 %. La reparación no se ha comido nada.
- Ninguna linde se sale de la vigencia de su unidad.
- `hist.shape_de`: 45 lindes en el año 1, 126 en el 1000, 130 en el 1500, 83 en 1900, 192 en 2024,
  como cuenta el reconocimiento. Roman Empire se pinta sin saltos alrededor del año 0, y Elam no se
  pinta en su hueco.

### Tasa de casadas

| Año | Lindes en `shape_de` | Casadas con OHM |
|---|---|---|
| -499 | 45 | 2 |
| 1 | 45 | 6 |
| 1000 | 126 | 21 |
| 1500 | 130 | 27 |
| 1800 | 123 | 33 |
| 1900 | 83 | 39 |
| 2000 | 189 | 134 |
| 2024 | 192 | 139 (72 %) |

En total, 429 de las 1.544 unidades con lindes (28 %). **No es un fallo de la carga, pero conviene
saberlo**: casi todas las que no casan no están en OHM, y por nombre casan pocas (39) porque se exige
mucho y porque muchas polities de OHM solo tienen su nombre en la lengua local. Lo que se ha mirado
tiene buena pinta: los casos de prueba caen donde deben, y una revisión a ojo de las 430 no vio
ninguna a la polity equivocada (solo Kedah-Perlis District con Perlis queda dudosa).

| Unidad | QID declarado | Resultado |
|---|---|---|
| Republic of China | Q148 (RPC), sospechoso | Q865 (中華民國), por cruce de ChronoAtlas y por nombre |
| Republic of Korea | Q423 (Corea del Norte), sospechoso | Q884 (대한민국), por cruce y por nombre |
| Roman Empire | Q12544 (Bizancio), sospechoso | Q2277 (Imperium Romanum), por nombre |
| Slovakia | Q33946 (Checoslovaquia), sospechoso | Q214 (Slovensko), por nombre |

Lo que más cuesta en 2024 es `qid_compartido` (Republic of Italy, Republic of Iraq, Republic of
Armenia, Republic of Estonia, Republic of Brazil, Union of Myanmar): ver las decisiones abiertas.
Denmark no casa ni por nombre: Cliopatria dibuja Groenlandia y la Dinamarca de OHM no (IoU en grados
0,011).

### Rarezas que quedan

- Hay Names que no son Estados (Chinese Communists, Li Zicheng, Tibetans, Turks, Gaza/Hamas). Se
  cargan como unidades: son `dataset_unit`, «la unidad tal como la define la fuente».
- Una linde sale de un fotograma: 1.203 filas son de un solo año, y los bordes de intervalo se
  concentran en unos pocos años.
- Los 427 huecos pueden ser ausencia real o un artefacto del muestreo: Republic of China no tiene
  filas de 1916 a 1929.
- Cliopatria no distingue control de soberanía, y funde los títeres en su patrón (no hay Manchukuo).
- El README llama «3400BCE» al -3400: antes del año 1 la cuenta puede ir un año desplazada, menos
  que la resolución de los datos. Queda dicho en `hist.source.note`.

## Pruebas

`tests/test_cliopatria.py` no necesita BD ni red. `tests/test_cliopatria_db.py` corre con
`DATAMAPS_TEST_DB`, dentro de una transacción con ROLLBACK, en una BD en la 160 con la interpretación
`cliopatria` vacía. La mini-instantánea, con su licencia y atribución, está en
`tests/fixtures/cliopatria/`.

## Orden de despliegue

1. `migrate up` (160). Tras migrar, `REFRESH MATERIALIZED VIEW hist.cobertura_anual`: la 160 la
   recrea sin poblar y hasta entonces la web dice «cobertura no calculada». Solo hace falta una vez,
   y Cliopatria no la cambia (solo cuenta lindes de la interpretación por defecto).
2. Actualizar el checkout de ingesta (trae el adaptador y el catálogo: el código llega al worker por
   el bind mount `./ingest:/app`) y reiniciar el worker. La imagen solo hace falta reconstruirla si
   cambian las dependencias, y Cliopatria no añade ninguna.
3. Si se van a usar sus cruces, antes `datamaps-ingest hist-chronoatlas-sync`, y si no, relanzar
   Cliopatria después.
4. `datamaps-ingest hist-cliopatria-sync --dry-run` y revisar: `lindes_nuevas=12064`, ningún
   rechazado, `cruces_slug_perdido=0`.
5. `datamaps-ingest hist-cliopatria-sync`. La primera carga sin `--permitir-borrado`, que **solo**
   hace falta si el freno salta y alguien ha decidido que es lo que quiere.
6. `verify_fronteras_hist.sql` en verde y `metricas_ohm.sql` igual que antes.
7. Revisar las propuestas (`staging.hist_identidad_propuesta`). Lo que quede decidido va a
   `catalogs/hist_identidad_revisada.csv`.

Una versión nueva de Cliopatria nunca entra sola: el vigilante (`VigilaGitHub`) la marca para
revisión, y hay que actualizar `catalogs/hist_fuentes_versiones.csv` (tras releer la licencia) y el
catálogo de Wikidata en una PR. Como `Name` no es estable, un renombre es una unidad que se va y otra
que llega; si son muchas, el freno salta y lo decide una persona.
