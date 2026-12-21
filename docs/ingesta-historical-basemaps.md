# Historical Basemaps: instantáneas de fronteras (`hist-hbm-sync`)

[Historical Basemaps](https://github.com/aourednik/historical-basemaps) (A. Ourednik et al.) son
54 mapas del mundo, un GeoJSON por año elegido, del 123000 a. C. a 2010. Entra en `hist.*` con **su
propia interpretación** (`historical_basemaps`), **aislada** y con `comercial=false`: el `LICENSE`
es GPL-3.0, pero el autor dice en la [issue 76](https://github.com/aourednik/historical-basemaps/issues/76)
«Sorry, no commercial use», y por decisión del usuario se le hace caso. La web la sirve solo con
`DATAMAPS_PERMITIR_NO_COMERCIAL`, que por defecto es `false`.

Son **instantáneas, no intervalos**: `world_1900` dice cómo era el mundo en 1900, y nada del 1901.

## Comando

```bash
datamaps-ingest hist-hbm-sync [--archivo F.tar[.gz]] [--guardar F.tar] [--dry-run] \
                              [--permitir-borrado]
```

- Sin `--archivo`, baja el tarball del commit fijado de `codeload.github.com` (52,6 MB, unos 8 s).
- `--archivo` lee ese mismo tarball u otro tar con los mismos ficheros, como el que deja `--guardar`.
  Pasa por las mismas comprobaciones que una descarga. No usa `--archivo-extra`.
- `--guardar` deja el tar propio de la captura (71,2 MB), no el tarball de GitHub.
- `--dry-run` hace TODA la carga en una transacción y la deshace; imprime lo que habría cambiado.
  No registra la descarga.
- `--permitir-borrado` confirma la carga aunque el lote venga vacío, se borre más del 20 % de las
  lindes o las unidades o la BD rechace más del 5 % (a partir de 20 filas).
  **Sin él esas cargas no se confirman**
  (`FrenoDeSeguridad`); solo se puede pasar desde la terminal, el worker no lo expone. Es lo que
  hace falta si una versión nueva renombra muchas unidades, porque la clave es el nombre: mira antes
  el `--dry-run`.
- Desde la cola (`ops.comando`): `hist-hbm-sync` con `dry_run`.

Es idempotente: la segunda ejecución sobre la misma versión no cambia nada, y
`hist_fuentes.cambios` da vacío. No cambia el mapa por defecto ni lo que lee `hist-ohm-sync`.

## Flujo

1. **Captura** (`sources/historical_basemaps.py`, `capturar`). El tarball de GitHub no es reproducible
   byte a byte, así que su sha256 no fija nada. Lo que se fija es:
   - el commit, en `catalogs/hist_fuentes_versiones.csv` (con el sha256 de `index.json`, que
     `hist_fuentes.ejecuta` exige ver en la captura);
   - el sha256 y el tamaño de cada fichero que se usa, en `catalogs/hist_hbm_sha256.csv`: las 54 fotos,
     `index.json`, `LICENSE`, `README.md` y `CONTRIBUTING.md`, cada fila con su commit.

   Si un fichero falta, sobra una foto, cambia un byte o el catálogo es de otro commit, no se ingiere
   (`VersionNoFijada`). El tar nunca se extrae a disco y un miembro con otro tamaño ni se llega a leer.
2. **Raw lake**. `Captura.contenido` es **un tar sin comprimir y con metadatos fijos**
   (`empaqueta`) con los 58 ficheros fijados: los mismos ficheros dan los mismos bytes, venga de donde
   venga el tarball (sha256 `24319539…`), y la segunda carga no crea otro snapshot. Sin comprimir porque
   la salida de zlib cambia entre versiones. `index.json` y `LICENSE` van además como anexos, para
   encontrar la licencia sin abrir nada. Van `world_1492` y las cuatro fotos que no caben en `date`,
   aunque no se carguen: el informe sale de ellas y sin ellas no se podría reconstruir. No van
   `places.geojson`, `world_bc300.qmd` ni el código del repositorio. La URL del documento es la del árbol
   del commit, no la del tarball, porque los bytes guardados no son los que sirve GitHub.
3. **Fechas** (`foto_de`, `Foto.vigencia`). `world_N` es `[N-01-01, N+1-01-01)`; `world_bcN` es el año
   astronómico −(N−1), o sea `'N-01-01 BC'`, y su final es el año siguiente (`world_bc1`:
   `['0001-01-01 BC', '0001-01-01')`). Ojo: `index.json` pone `year=-1` para `bc1`, que no es el año
   astronómico −1. **La vigencia no llega a la foto siguiente**: eso lo decide `hist.shape_de`.
4. **Filtros** (`_lee_foto`), en este orden. Cada feature acaba en una linde o en una fila del informe,
   nunca en las dos ni en ninguna, y la fila dice fichero e índice (`world_1900.geojson#12`: la fuente
   no les da id):

   | Qué | Estado y motivo |
   |---|---|
   | `world_bc5000`, `bc8000`, `bc10000`, `bc123000`: antes del rango de `date`. `fecha_pg` acotaría al 4700 a. C. y sería mentira | `omitida`, `fuera_del_rango_de_date`, sin fechas |
   | `world_1492`: procedencia sin verificar, posible Native Land (decisión del usuario; [ojo con las demás fotos](#procedencia-la-duda-de-world_1492-no-acaba-en-world_1492)) | `omitida`, `procedencia_sin_verificar` |
   | No queda superficie al reparar con `normaliza_geometria` | `rechazada`, `geometria_vacia_tras_reparar` |
   | Ni se puede construir, o se sale de EPSG:4326 | `rechazada`, `geometria_irreparable` |
   | NAME nulo o de espacios (relleno) | `omitida`, `sin_nombre` |
   | NAME sin ninguna letra (`'?'`) | `omitida`, `nombre_sin_letras` |

   La geometría va antes que el nombre para que un polígono degenerado conste como tal aunque tampoco
   tenga nombre. Se repara en Python, sin `ST_MakeValid`
   ([por qué](./ingesta-ohm.md#medidas-de-las-lindes-editoriales)).
5. **Unidades** (`clave_de`). No hay ninguna clave en la fuente: una unidad es su **NAME normalizado**
   (esquema `hbm_name`), el mismo rótulo en dos fotos es la misma unidad. Solo se pliegan mayúsculas y
   espacios (NFKC, NBSP, `casefold`). No se quitan acentos ni puntuación, como hace `ohm.normaliza_nombre`,
   porque fundiría entidades distintas: Han (dinastía) y Hän (pueblo), o Wari y Wari'. Lo que queda
   separado siendo quizá lo mismo se avisa en la nota de la unidad (`parecidas_de`), que compara solo letras y
   cifras, sin acentos, y lee un `?` dentro del rótulo como un carácter perdido al codificar. El nombre primario es
   la grafía más usada, sin `lang` porque la fuente no lo declara. `ABBREVN` no es un nombre (`DenmarkNorwa`,
   `Peru` para el Virreinato): solo va al informe, porque casar por él daría falsos positivos.
   La **vigencia de la unidad es el casco de sus fotos**, sin afirmar continuidad: entre dos fotos de una unidad, solo
   se pinta si la foto elegida la trae.

   `polity_kind = 'dataset_unit'`, porque el tipo solo consta en parte. Unas pocas fotos traen `TYPE` o `type`, 104
   lindes cargadas de `bc4000` a `bc700` con un vocabulario propio (`culture`, `kingdoms`, `hunter-gatherers and maïze
   farmers`), y otras traen enlaces: `wikipedia` 21, `weblnks` 10, `INFO_UR` 4; y `FIPS_CO` 156 y `WB_CNTR` 130 en 1994.
   Eso no decide nada, pero es la única pista externa de identidad de una fuente sin QID: va al `detalle` del informe,
   solo donde hay valor, para poder revisar las dudas a mano.
6. **Lindes** (`hf.une_geometrias`). Una por (unidad, foto), porque `hist.shape_de` pinta una por territorio:
   Fiji ×35 en 1900, Sweden ×13 en 1600 y las USSR que se pisan en 1920 son una sola. El antimeridiano no
   se rompe: las partes en ±180 no se tocan en el plano y la unión no las cose (ver
   [medidas](#medidas-instantanea-del-commit-4b5039e)). `src_ref = hbm:<foto>:<clave>`, locator
   `<fichero>: <clave>`, `evidence_kind = 'reconstructed'`.
7. **BORDERPRECISION** (`precision_de`). Si una linde une partes con valores distintos, manda el más flojo.

   | Valor | `certainty` | `boundary_kind` | `confidence` |
   |---|---|---|---|
   | 3 (fijada por el derecho internacional) | `exact` | `linear` | `probable` |
   | 2 (moderadamente precisa) | `approximate` | `linear` | `probable` |
   | 1 (aproximada; el autor: «Beaker o Afanasevo») | `schematic` | `frontier_zone` | `possible` |
   | 0 o nulo | `unknown` | `linear` | `possible` |

   0 y nulo no están definidos y no se deducen: los 0 de 1783 parecen una columna desplazada (esas features
   traen `SUBJECTO='3'`) y los nulos de 1930 conviven con un 3, pero la fuente no dice ninguna de las dos
   cosas. `linear` porque no se afirma una franja. El valor original queda en la nota y en el informe.
8. **Relaciones** (`_relaciones_de`), con la vigencia del año de la foto:
   - `SUBJECTO` → `dependency_of`, `PARTOF` → `member_of`, si nombra **otra unidad**. Con
     `attrs = {campo, valor, foto}` y, si esa foto no trae la linde del objeto, una de estas dos marcas:
     - `objeto_sin_linde_en_la_foto`: la foto cae dentro del casco del objeto (Armenia → USSR en 1930).
     - `objeto_fuera_de_vigencia`: cae fuera. Dos casos que solo una persona distingue: el rótulo es de otra época
       (`russian empire` → `russia` en 1914, con `russia` solo desde 1994) o la dependencia es real y la fuente solo
       rotula esa unidad en una foto (`ilkhanate` → `mongol empire` en 1279, con `mongol empire` solo en 1200). Por
       eso se crea y se marca, en vez de decidirlo aquí por el casco: **filtra por `attrs` al leer**.
   - A sí misma: nada.
   - Basura (`'3'`, `'1'`, `'true'`, sin letras): nada, solo el contador `*_basura`.
   - No es una unidad (`UK`, `Spanish Habsburg`, `Baltic archeological cultures`): a la **nota** de la linde. No se
     inventa un alias. Tampoco se adivinan los rótulos con la codificación rota (`Arag�n`, `Monte Alb?n`): van también
     a la nota.
9. **Carga** (`hist_fuentes.ejecuta`). Común a las cuatro fuentes: unidades y territorios propios,
   afirmación por linde, informe, equivalencias, propuestas. Nunca se escribe sobre una polity de OHM.
10. **Identidad**. Sin QID ni evidencia externa: solo `nombre_vigencia_iou` (`casa_por_nombre=True`), siempre
    `possible` y con `licencia_evidencia='GPL-3.0-only'`. Lo dudoso va a `staging.hist_identidad_propuesta`.
    Las decisiones firmes, a `catalogs/hist_identidad_revisada.csv`.

## Verificación

```bash
docker exec -i datamaps-db psql -U datamaps -d datamaps -v ON_ERROR_STOP=1 -q < scripts/verify_fronteras_hist.sql
docker exec -i datamaps-db psql -U datamaps -d datamaps < scripts/metricas_ohm.sql   # idéntico a antes
```

Lo que dejó de cargarse, por motivo y por fichero:

```sql
SELECT estado, split_part(motivo, ':', 1) AS motivo, split_part(locator, '#', 1) AS fichero, count(*)
  FROM hist.fuente_informe
 WHERE raw_source_id = 'historical_basemaps' AND estado <> 'cargada'
 GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;
```

Tests: `ingest/tests/test_historical_basemaps.py` sin BD, con la mini-instantánea de
`tests/fixtures/historical_basemaps/` (su licencia, en el README de al lado), y
`test_historical_basemaps_db.py` con `DATAMAPS_TEST_DB`, dentro de una transacción que se deshace.

## Contrato con la web

- Se lee con `hist.shape_de('historical_basemaps', fecha)`. `fecha_efectiva` es la foto elegida: **hay que
  enseñarla**. Es la foto anterior más reciente, no la más cercana: pedir 1850 pinta 1815, aunque 1878 esté más cerca,
  y pedir 2026 pinta 2010. Antes de `world_bc4000` no hay ninguna foto: `hist.shape_de` devuelve **0 filas**. 1492 no
  existe: de 1400 se salta a 1500.
- Antes de pintar, `hist.v_interpretacion_licencia`: `no_comercial = true`, `copyleft = true`, `aviso`, `origen_url`
  y `modo_temporal = 'instantanea'`. La web exige `DATAMAPS_PERMITIR_NO_COMERCIAL`. **`share_alike` da `false`**:
  solo mira si la licencia lleva `-SA-`. El copyleft de la GPL está en `copyleft`.
- Lo derivado es GPL-3.0: `hist.equivalencia.licencia_evidencia` lo dice en cada fila. `codigo_url` apunta a este
  adaptador. Nada de esta fuente llega a `hist.v_shape`, `hist.v_polity`, `geo.*`, `hist.cobertura_anual` ni al
  reparto: lo imponen los triggers de la 160.
- `boundary_kind = 'frontier_zone'` en lo de BORDERPRECISION 1: conviene dibujarlo difuso.
  **`certainty` no mide cada polígono**: la marca funciona como «antes o después de Westfalia» (1 hasta 1600,
  3 desde 1650, incluidos `Amazon hunter-gatherers` con `exact`). No se presenta como precisión real.
- Una unidad es un rótulo, no un Estado: `Egypt` tiene 20 fotos en 6.010 años. Para decir «la misma entidad» está
  `hist.equivalencia`, no la clave.
- El rótulo se pinta como viene: `hist.shape_de` en 1878 da `M?ori`, con su codificación rota. No se corrige en la
  ingesta porque la fuente es lo que se atribuye.
- Las relaciones con `attrs ? 'objeto_fuera_de_vigencia'` son texto de la fuente sin contraste: no las pintes como
  dependencia sin filtrarlas.
- Los solapes dentro de una foto son a propósito (issue 34: territorios disputados, cada uno con su extensión
  máxima percibida). No se recortan, y no sirve para topología.

## Medidas (instantánea del commit `4b5039e`)

Sobre una BD desechable (con `hist.*` y `world.*` copiados de dev), con `--archivo` y el tarball del
2026-11-04. El adaptador solo: captura 0,6 s, `normaliza` 12,1 s y 248 MB de pico.

| Medida | Valor |
|---|---|
| Descarga, una vez, para probarla | 8,2 s; misma captura, byte a byte, que con `--archivo` |
| `--dry-run` | 58 s, con otras fuentes ya cargadas en la misma BD |
| Primera carga, desde vacío / recarga con 391 notas cambiadas / sin cambios | 1 min 37 s / 59 s / 1 min 6 s |
| `hist_fuentes.cambios` en la segunda | `{}`, con `lindes_iguales=8715` |
| Fotos | 54 leídas, 49 cargadas |
| Unidades | 1.800: 391 en una sola foto y 1.060 con un casco de más de 100 años |
| Lindes | 8.715, de 8.980 features; 171 unen varias (436 features) |
| Geometrías distintas | 3.205 de 8.715 |
| Espacio | 18,7 MB `geom_core`, 9,3 MB `geom_simple`; raw lake 71,2 MB (+274 KB de anexos) |
| `certainty` | `exact` 5.207, `schematic` 3.497, `unknown` 7, `approximate` 4 |
| Relaciones | 489: 388 `dependency_of`, 101 `member_of`; 41 con el objeto sin linde en esa foto y 80 fuera de su vigencia |
| Parecidas a `world_1492` | 347 lindes de 85 unidades, [216 de 66 entre 1500 y 1800](#procedencia-la-duda-de-world_1492-no-acaba-en-world_1492) |
| Equivalencias | 166 `misma` por nombre, IoU 0,30-0,98, media 0,73 |
| Propuestas | 97 `casamiento_dudoso` (120 pares) |
| Sin casar | 1.634, los 97 de las dudas incluidos |

Las 17.783 features, sin que sobre ni falte ninguna:

| Destino | Motivo | Features |
|---|---|---|
| Linde | | 8.980 |
| `omitida` | `sin_nombre` | 4.678 |
| `omitida` | `procedencia_sin_verificar` (`world_1492`) | 1.946 |
| `rechazada` | `geometria_vacia_tras_reparar` | 1.473 |
| `omitida` | `fuera_del_rango_de_date` (`bc5000` 279, `bc123000` 157, `bc10000` 135, `bc8000` 134) | 705 |
| `omitida` | `nombre_sin_letras` (`'?'`) | 1 |

**Los rechazos son más que las 205 de área cero**: otras 1.268 tienen área, pero no superficie al pasar a la rejilla
de 1e-7°. Son hilos, un anillo que va y vuelve casi por el mismo sitio; la mayor mide 2,5e-8 grados² (unos 300 m²).
Con nombre, 48. En 10 de ellas era la única feature de esa unidad en esa foto: **Kuwait y Jordan en 1938, Algiers y
Tunis en 1650**, Athabascan en 1600 y 1650, Andean y Savanna hunter-gatherers en 1783, West African cereal farmers
en 900, y Bahmani Kingdom en 1500, que es su única foto y no llega a ser unidad. El dato de la fuente en esos casos
no es una frontera, y no se inventa.

De las 267 geometrías inválidas de la fuente, 263 están en fotos que se cargan, y las reparadas no pierden nada:
comparando cada linde con la unión de sus features en origen, ninguna difiere en más del 0,1 % de área.

**Antimeridiano.** 70 lindes tienen una envolvente de más de 350° (Fiji, Rusia, Chukchi, la Antártida...). La unión
no cose lo que está a cada lado de ±180: Fiji de 1900, de 35
features, da 35 partes, `x` de -180 a 180 y 1,64 grados²; Rusia de 2010, 25 partes y 2.845,5 grados², lo mismo que
la unión en origen. También en `geom_simple`, y todas válidas en PostGIS. La envolvente da la vuelta al mundo: un
cálculo por `bbox` o centroide no sirve con ellas.

**Claves.** Solo 1 tiene dos grafías (`Chinese Warlords`, `Chinese warlords`). Sin fundir y avisadas en su nota, 7
claves en 3 grupos: `maori`, `māori` y `m?ori`; `sami` y `sámi`; `french indochina` (1878-1914) y `french indo-china`
(1920-1938). `m?ori` es de una sola foto (1878), con el NAME y el SUBJECTO rotos en origen: ese territorio queda
repartido en tres unidades, y la fuente es la que los separa. Las otras cinco parejas de la fuente (Awá y Ãwa, Han y
Hän, Wari y Wari', Kwakwaka'wakw, Yup'ik) tienen al menos una de las dos en `world_1492`, y saldrán el día que se
cargue.

**`world_1994`, `2000` y `2010`** tienen las mismas 193 unidades, y 189 con geometría idéntica en las tres. Argentina, Chile,
Rusia y Taiwán cambian de 1994 a 2000; 2000 y 2010 son iguales del todo. Se cargan las tres, con 579 lindes: son tres afirmaciones de la fuente y cada una vale su año. Que coincidan no
dice que nada cambiara.

**Las relaciones que no se enlazan** van a la nota: SUBJECTO sin unidad 45 (`Spanish Habsburg`, `UK`, `USA`, `Great
Britain`, erratas como `Danemark` o `Neterlands`) y PARTOF sin unidad 229 (`Baltic archeological cultures` 72,
`Khoiasan`, `Deccan Sultanates`). Basura: 2 (`'3'`). Con la marca `objeto_fuera_de_vigencia`: 54 de SUBJECTO y 26 de
PARTOF. Unas son dependencias reales (`dutch east indies` → `netherlands` en 1650 y 1700, porque `netherlands` no se
rotula hasta 1715; los kanatos → `mongol empire`) y otras, anacronismos (`russian empire` → `russia`, `algeria (fr)` →
`algeria` en 1878).

### Procedencia: la duda de `world_1492` no acaba en `world_1492`

**Decisión pendiente del usuario.** `world_1492` no se carga por si sale de Native Land, pero otras fotos que **sí se
cargan** traen pueblos de América con el mismo nombre y polígonos muy parecidos. Es un indicio, no una prueba: no hay
polígonos iguales salvo los genéricos (islas), y no se sabe quién copia a quién. El adaptador no cambia lo que carga, y
la verificación pendiente tiene que cubrir también estas lindes. Si se confirma el origen, hará falta poder excluirlas
(un catálogo de claves por foto, por ejemplo): hoy no hay forma.

El informe marca cada una en `detalle.parecida_a_world_1492 = {nombre, iou, mismo_nombre}`: IoU de 0,5 o más con un
rótulo de `world_1492` en América (la parte mayor al oeste de 25° O). Va por geometría porque el nombre cambia de grafía,
y compara con el rótulo ya unido, como una linde.

| Fotos | Lindes | Con contorno idéntico (IoU ≥ 0,999) | Unidades |
|---|---|---|---|
| Antes de 1500 | 106 | 19 | 20 |
| **1500 a 1800** | **216** | 14 | **66** |
| Después de 1800 | 25 | 21 | 6 |
| Total | 347 | 54 | 85 |

- Con el mismo nombre, 80 de 347. `Yankton` 0,78; `Timucua` 0,75; `Chumash` e `Iowa` 0,74; `Spokane` 0,69; `Yokuts` 0,68;
  `Ponca` 0,67; `Biloxi` 0,65; `Kalapuya` 0,64; `Mi'kma'ki` 0,62 (un nombre al estilo de Native Land, de 1500 a 1715).
- Con otra grafía: `Yup'ik & Cup'ik` y «Yup’ik/Cup’ik» 0,84; `Havasupai` y «Havasu Baaja (Havasupai)» 0,81; `Nez Perce` y
  «Nimiipuu (Nez Perce)» 0,80; `Ute` y «Núu-agha-tʉvʉ-pʉ̱ (Ute)» 0,66.
- 1530 y 1600 concentran 102 de las 216. Antes de 1500 también hay parecidos, en culturas arqueológicas: `Swift Creek
  culture` y Mvskoke 0,79 (de 100 a. C. a 500), `Huari Empire` y Wari 0,76.
- **Lo que no dice nada**: un contorno de isla da IoU 1 con cualquier mapa (`Puerto Rico`, `Jamaica`, `Polynesians`), y
  una unidad con otro nombre puede ser un vecino que ocupa lo mismo (`Catawba` y Neusiok, `Florida` y Seminole). Hay
  que leer el valor y el nombre, no solo el recuento.

**Australia queda fuera de esta medida, y conviene mirarla también.** El README de la fuente enlaza Native Land por sus
«maps of territorial conventions between colonizers and native populations in the Americas and Australia». `world_1600`,
`1650`, `1700`, `1715`, `1783` y `1800` traen cada una 377 lindes en Australia (`Alawa`, `Dja Dja Wurrung`, `Umpila`...),
y `world_1815` 155: unas 2.400 lindes con BORDERPRECISION 3, más de la cuarta parte de lo cargado. `world_1492` no tiene
esos rótulos, de modo que compararla con ella no las detecta y no llevan marca. No se sabe de dónde salen: otra fuente,
como los mapas de Tindale, lo explicaría igual.

```sql
SELECT split_part(locator, '.', 1) AS foto, split_part(locator, ': ', 2) AS unidad,
       detalle->'parecida_a_world_1492'->>'nombre' AS en_1492,
       (detalle->'parecida_a_world_1492'->>'iou')::numeric AS iou
  FROM hist.fuente_informe
 WHERE raw_source_id = 'historical_basemaps' AND detalle ? 'parecida_a_world_1492'
   AND (detalle->'parecida_a_world_1492'->>'iou')::numeric < 0.999
 ORDER BY unidad, foto;
```

**Identidad y casco.** La fracción que exige la tubería (`FRACCION_VIGENCIA_NOMBRE`, 50 %) se mide contra el casco, y
el casco de un rótulo longevo no se parece al de una polity de OHM: `Egypt` (4000 a. C.-2011) cubre con la
polity actual el 0,7 %, `Germany` (1878-2011) el 15 % con la actual y el 31 % con el Reich, y van a revisión con
IoU de 0,9. Mediana en los 120 pares dudosos: 16 % por días y 33 % contando fotos. Con fotos en vez de días, 27 de las
97 unidades tendrían un único destino por encima del 50 %. No se cambia aquí: la tubería es común, y lo que hay falla
del lado seguro (va a una persona). De las 166 casadas, 26 son unidades de una sola foto.

Verificación (mismo día, en una BD de pruebas):

- `scripts/verify_fronteras_hist.sql`: OK (45 s), con las siete secciones en verde.
- `scripts/metricas_ohm.sql`: idéntico al de antes de cargar nada.
- Nada de esta fuente en `hist.v_shape`, `hist.v_polity` ni `geo.entidad_codigo`: 0 filas en las tres.

`--permitir-borrado` no ha hecho falta.

## Orden de despliegue

1. `migrate up` (160: interpretación, política, vistas, `hist.shape_de`).
2. Imagen nueva de la ingesta (worker): el adaptador y `catalogs/hist_hbm_sha256.csv`.
3. `datamaps-ingest hist-hbm-sync --dry-run` y revisar el informe: lindes, rechazos, `propuestas:*` e `indicio_1492:*`.
   Antes de servir esta fuente, tiene que estar decidida la [duda de procedencia](#procedencia-la-duda-de-world_1492-no-acaba-en-world_1492).
4. `datamaps-ingest hist-hbm-sync`. Si el freno salta y lo que dice se entiende, `--permitir-borrado`, desde la
   terminal y nunca como costumbre.
5. `REFRESH MATERIALIZED VIEW hist.cobertura_anual` si aún no se hizo tras la 160 (se recrea sin poblar). Esta fuente no la
   mueve (solo cuenta la interpretación por defecto); es lo que la 160 deja pendiente.
6. `verify_fronteras_hist.sql` y `metricas_ohm.sql`: idéntico a antes.
7. No hace falta `hist-reparto`: el reparto solo usa lindes por defecto.

**Una versión nueva** (el repo cambia a menudo: 8 commits entre el 29-oct y el 2-nov de 2026) no se ingiere sola.
La vigilancia avisa de que el commit ya no es el fijado, y hay que:

1. Revisar el `LICENSE`, el README y las issues (la 76 y la 74, que pregunta si la GPL vale para los datos).
2. Generar `hist_hbm_sha256.csv` y poner el commit y el sha256 de `index.json` en
   `hist_fuentes_versiones.csv`, en la misma PR.
3. `--dry-run`: un renombre es unidad nueva y unidad borrada.
