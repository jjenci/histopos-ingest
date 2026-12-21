# ChronoAtlas: eventos, fuentes y cruces de identidad (`hist-chronoatlas-sync`)

[ChronoAtlas](https://github.com/chronoatlas-org/chronoatlas) es un atlas histórico con el código
en MIT y sus datos en CC0, salvo `data/imports/*`, que conservan la licencia de su origen. De aquí
**solo se ingiere lo que ChronoAtlas ha escrito**: 7 eventos de la crisis de Manchuria (1931-1933)
con sus citas, 5 fichas bibliográficas y sus cruces de identidad. Lindes: ninguna.

No se reingiere el resto, que no es suyo:

| Qué trae | Por qué no |
|---|---|
| `data/polities`: 62 polities, 3.246 nombres | Las 3.246 fuentes de nombre son `openhistoricalmap`. Ya están en `estandar` |
| `data/imports/openhistoricalmap` | 167 relaciones, todas ya en `hist` |
| `data/imports/cliopatria`, `cshapes-2-0` | Geometrías simplificadas y recortadas: esas fuentes se cargan del original |
| `data/imports/natural-earth` | Mapa físico, sin polities |

## Comando

```bash
datamaps-ingest hist-chronoatlas-sync [--archivo F.tar] [--guardar F.json] [--dry-run] \
                                      [--permitir-borrado]
```

- Sin `--archivo`, baja de `raw.githubusercontent.com` los 88 ficheros del catálogo, del commit
  fijado (≈1,5 min, uno por segundo).
- `--archivo` admite un **tar** del commit: el de `git archive` o el de GitHub con su carpeta de
  prefijo, también comprimido. Se leen de él solo los ficheros del catálogo, sin extraer nada a
  disco, y pasan por la misma comprobación que una descarga. El sha256 del tar no se fija, porque
  el de GitHub no es reproducible: la versión es la de cada fichero. Un evento, una ficha o una
  polity que está en el tar y no en el catálogo para la carga: no es el commit fijado.
- `--guardar` deja el extracto CC0. **No sirve de `--archivo`**: le faltan los cruces.
- `--dry-run` hace toda la carga y la deshace. No registra la captura.
- `--permitir-borrado` (solo terminal): ver [Orden de despliegue](#orden-de-despliegue).
- Desde la cola (`ops.comando`): `hist-chronoatlas-sync` con `dry_run`.

Es idempotente: la segunda ejecución sobre lo mismo no cambia nada. `hist_fuentes.cambios` no conoce
lo de `carga_extra`, así que la comprobación completa es `hist_fuentes.cambios(c)` **y**
`chronoatlas.cambios_extra(c)`. El resumen del comando imprime todos los contadores.

## Flujo

1. **Versión.** `catalogs/hist_fuentes_versiones.csv` fija el commit `4df9d52a` y el sha256 de
   `data/LICENSE`, que comprueba `ejecuta`. `catalogs/chronoatlas_ficheros.csv` fija ruta, sha256,
   tamaño y licencia de los 88 ficheros que se leen, y lo genera
   `scripts/chronoatlas_catalogo.py` (ver [Una versión nueva](#una-versión-nueva)). Lo que no coincide
   no se ingiere (`VersionNoFijada`): ni un byte, ni un tamaño, ni un fichero que falte, ni uno de más
   de los que se leen. Del tar, lo que no es un fichero regular del tamaño fijado no se llega a leer.
2. **Captura** (`capturar`, `captura_de`). `Captura.contenido` es un **extracto JSON determinista con
   solo los ficheros CC0**: `{"formato": "chronoatlas-extracto/1", "commit": …, "ficheros": {ruta:
   texto}}`. Da los mismos bytes venga de un tar o de la descarga. Los cruces no van ahí porque
   `raw.raw_documents` guarda una licencia por documento, y serían CC BY-NC-SA bajo un CC0. Van como
   `Anexo`: cada YAML y LICENSE.md de su carpeta, `data/LICENSE`, y un CSV por dataset.
3. **Lectura** (`normaliza`, puro). `lee_yaml` entiende el subconjunto de YAML que escribe
   ChronoAtlas y falla en el resto (anclas, `|`, escalares planos de varias líneas). Los escalares
   quedan como texto: `lang: no` es noruego, no `False`, y `from: 1949-12-08` sigue siendo lo que
   dice el fichero.
4. **Carga común** (`hist_fuentes.carga`): las unidades, el informe y la identidad.
5. **`carga_extra`**, en la misma transacción: fichas, eventos con citas y participantes, cruces,
   licencia de los anexos y verificación de la identidad.
6. **Identidad** (`_casa_participantes`, y luego la tubería común). Nunca se funde nada.

### Fechas

EDTF con año astronómico: `0000` es el 1 a. C. y `-0043` el 44 a. C. Se leen con `ohm.intervalo_edtf`
y se guardan con `Fecha.pg()`. **Final exclusivo**, el convenio de `hist.rango`: un evento del
1931-09-18 es `[1931-09-18, 1931-09-19)`. Un evento de «algún día de 1931» tiene `possible` el año
entero y `certain` vacío. Lo anterior a lo que cabe en `date` no se acota: va al informe. Los 7 eventos
reales son al día; lo demás lo cubren los tests con el fixture.

## Decisiones

- **Las polities que participan son unidades propias.** `hist-ohm-sync` funde polities y reapunta lo
  que cuelga de ellas, así que un evento no puede colgar de una polity de OHM. Son 4 (`china`,
  `empire-of-japan`, `manchukuo`, `united-states`), sin lindes, con un solo nombre: el inglés más
  largo en el tiempo que traiga su fichero, señalado en `hist.polity.note`. Su QID va en
  `wikidata_fuente`. El `polity_kind` lo pone DataMaps (`TIPOS_UNIDAD`: `republic`, `empire`, y `state`
  para Manchukuo, sin opinar sobre su reconocimiento). Las otras 58 van al informe como
  `polity_copia_de_ohm_sin_evento`.
- **Un participante conocido sin unidad no desaparece en silencio.** Si la unidad de una polity se
  omite (hoy no pasa con ninguna de las 4), el evento se carga sin ella, y su fila del informe lo dice
  en `detalle.participantes_sin_unidad`. Contadores: `eventos_participantes_sin_unidad` y
  `eventos_sin_ningun_participante`. Míralos en el `--dry-run` de una versión nueva.
- **La vigencia de esas unidades es una ventana, no la del Estado.** Es la de sus relaciones de OHM
  dentro del área importada por ChronoAtlas: Estados Unidos sale de 1899 a 1952. Por eso la
  equivalencia también queda en ese tramo.
- **`qid_verificado` aquí es consistencia con OHM, no una verificación externa del QID.** Un QID crudo
  no es evidencia. Si en la BD el QID y TODAS las relaciones de OHM de la polity resuelven y dan la
  misma polity por defecto, es `qid_verificado` (China, Manchukuo, Estados Unidos). No son dos claves
  independientes: ChronoAtlas toma el QID de la etiqueta de OHM y `hist-ohm-sync` agrupa las polities
  por esos mismos códigos, así que casi coinciden por construcción (los 48 QID de ChronoAtlas
  coinciden con los de sus relaciones en `hist`). Lo que detecta es que el QID o la agrupación ya no
  sean los de `hist`. La evidencia lo dice en su texto.
- **Con una relación ausente, la de número menor de las que SÍ resuelven.** Sin QID, o si falta el QID
  o alguna relación, `cruce_chronoatlas` con `ohm_relation:N` de una que resuelve (Imperio de Japón) y
  las que faltan dichas en el texto. No abre una duda: una relación que falta no contradice a la que
  está, porque OHM las borra y las funde; la suma está en `identidad_relaciones_ausentes`. Si no
  resuelve ninguna y sí el QID, `identidad_solo_qid`, con `possible`. Si no resuelve nada,
  `identidad_sin_destino`. Si se contradicen, `qid_sospechoso`; si las relaciones se reparten entre
  varias polities, `casamiento_dudoso`.
- **La confianza sale `possible`.** La tubería rebaja una `misma` que no puede contrastar con el mapa,
  y estas unidades no tienen lindes. Es correcto: dice cómo se comprobó, no que dude de la identidad.
- **`hist.event_participant.role` es siempre `subject`.** ChronoAtlas no da papeles. Deducir que
  Japón «firmó» sería atribuirle a la fuente algo que no dice; `subject` es el único valor que no
  afirma nada, y la nota lo aclara.
- **`event_kind` lo decide DataMaps, a mano** (`TIPOS_EVENTO`), porque ChronoAtlas no lo da y es
  obligatorio. Los 7 lo dicen al final de su nota: `[DataMaps: tipo «…» asignado a mano; ChronoAtlas no
  lo da. …]`. Un evento nuevo sin tipo va al informe. Los que necesitan aclaración:
  - Tres son `recognition`, por falta de un acto diplomático en el vocabulario: la adopción del informe
    por la Asamblea, la retirada de Japón de la Sociedad de Naciones y la nota de Estados Unidos. Esta
    última es de **NO** reconocimiento: `recognition` dice de qué trata, no en qué sentido. Quien
    filtre por ese tipo no puede leerla como un reconocimiento.
  - `manchukuo-proclaimed-1932` es `independence`: describe lo que se proclamó, no un juicio sobre su
    validez. Su resumen recoge que China no la reconoció y lo que concluyó la Comisión de Encuesta.
  - `mukden-incident-1931` (`battle`) y `tangku-truce-1933` (`treaty`) son aproximados: no hay un
    incidente armado ni un armisticio en el vocabulario.
- **Una afirmación por cita.** `hist.event.assertion_id` solo admite una: es la de la primera cita,
  con su ficha, y de ella cuelgan el título y los códigos. Las demás son afirmaciones de su ficha, en
  la misma interpretación, con el evento en el locator (`<evento>: document 264, pp. 257–258`). Así
  ninguna ficha queda sin su cita, y el informe Lytton, que nunca es la primera, sigue enlazado.
- **El evento se identifica por un código `chronoatlas` NO primario.** `_escribe_unidades` lee los
  primarios de ese esquema como sus unidades: con uno primario, borraría los eventos.
- **`effects` queda como texto en la nota.** Enlazar `territory_shape.start_event_id` sería escribir
  sobre una linde de OHM. `importance` tampoco tiene columna y también va a la nota.
- **Fichas.** `hist.source` con `source_kind='bibliography'`, `raw_source_id` NULL y `note` que empieza
  por `chronoatlas:<id>`. El informe Lytton no declara licencia: `No declarada en la ficha de
  ChronoAtlas`. Las 4 fichas de dataset no se cargan.
- **Limpieza de la recarga.** Lo que desaparece se va: el evento, su nodo, sus títulos, códigos,
  participantes y citas, y la ficha si ya nadie la cita. Solo se toca lo localizado por ficha
  `chronoatlas:` + interpretación `chronoatlas`, o por `raw_source_id` en `staging.hist_cruce`. Si otra
  fila apunta a un evento (una linde, un mandato), la FK aborta la carga.
- **PyYAML no está en la imagen**, y sumar una dependencia por 88 ficheros fijados no compensa. Sobre
  los 83 YAML del commit, `lee_yaml` da lo mismo que PyYAML 6.0.1 salvo en 8 `lang: no`, donde el
  bueno es `lee_yaml` (PyYAML devuelve `False`). Si la ingesta acaba necesitando PyYAML, se cambia.

### Lo que `--permitir-borrado` cubre y lo que no

`carga_extra` no recibe el flag y `_comprueba_freno` corre antes que ella. Por tanto el freno ve las
**unidades** (si se fueran las 4) y el **lote vacío**, y no ve eventos ni cruces sueltos. Lo que los
protege es la fijación: cambiar de versión exige una PR que cambie los sha256 de
`chronoatlas_ficheros.csv`, y un `polity-crosswalk.yaml` sin enlaces aborta en `normaliza`. Mira el
`--dry-run` (`eventos_borrados`, `cruces_borrados`) antes de cargar una versión nueva.

## Contrato con los otros adaptadores: `staging.hist_cruce`

Lo escribe este comando; lo leen `hist-cliopatria-sync` y `hist-cshapes-sync` en su `carga_extra`. Si
la tabla está vacía, ellos cargan igual, sin esa evidencia. Se lee **siempre por `dataset`**:

```sql
SELECT ref_origen, ref_destino, tipo, por_que, desde, hasta, revisado, licencia
  FROM staging.hist_cruce WHERE dataset = 'cshapes_2_0';
```

| Columna | Valor real |
|---|---|
| `raw_source_id` | `chronoatlas` |
| `dataset` | `cliopatria` (27 filas) o `cshapes_2_0` (117) |
| `fichero` | `data/imports/cliopatria/polity-crosswalk.yaml`, `data/imports/cshapes-2-0/polity-crosswalk.yaml` |
| `ref_origen` | Tal cual en su fichero: `cliopatria-republic-of-korea`, `cshapes-710` |
| `ref_destino` | `wikidata:Q865`, `ohm_relation:2961096` o `cliopatria-kingdom-of-great-britain`. De los códigos de la polity (el QID y, por número, sus relaciones), el primero que resuelve en la BD; si no resuelve ninguno, el primero |
| `tipo` | El `kind` del fichero, sin traducir: `same-state` o `dependency` |
| `por_que` | El `why` literal, con los espacios colapsados. `''` si no lo trae (22 de CShapes) |
| `desde`, `hasta` | `from` y `until` en texto, `YYYY-MM-DD`. **`hasta` es exclusivo**, como `end_latest`. `''` sin límite: «vale mientras existan los dos» (8 filas de CShapes con algún límite) |
| `revisado` | Si `crosswalk-reviewed.yaml` tiene un ámbito revisado contra el mapa del enlace: `cliopatria` para destinos `cliopatria-*`, `openhistoricalmap` para el resto. Hoy, `true` en las 144 |
| `licencia` | `CC-BY-4.0` o `CC-BY-NC-SA-4.0`, la de su carpeta |
| `version` | `4df9d52/cliopatria-v0.2.0` y `4df9d52/cshapes-2.0`: commit de ChronoAtlas / versión del dataset |

Cómo usarlo:

- **Evidencia:** los `ref_destino` que encajan en `hist_fuentes.RE_DESTINO` valen como
  `EvidenciaIdentidad(destino=ref_destino, metodo="cruce_chronoatlas", licencia=licencia, …)`. Son 67:
  52 `wikidata:` y 15 `ohm_relation:`. Las 67 resuelven hoy a una sola polity por defecto.
- **Que no resuelva es posible.** Si una polity de ChronoAtlas no tiene ningún código en la BD (hoy, ninguna)
  su `ref_destino` no resolverá, y `resuelve_identidad` lo descarta sin aviso. Si solo falta alguno, la
  carga ya ha elegido uno que sí, y lo cuenta en `cruces_destino_alternativo` (hoy, 0). Por eso una
  relación que desaparece de la BD puede dar `cruces_nuevos` y `cruces_borrados` en la misma carga.
- **Los 77 de `cliopatria-*`** (todos de CShapes) enlazan dos datasets: no son un destino de
  `EvidenciaIdentidad`. Conservan la licencia NC-SA de su fichero, aunque nombren una unidad CC BY.
- **`tipo`:** `same-state` es `relacion="misma"`. `dependency` significa que la polity administró un
  territorio que CShapes codifica como colonia, protectorado u ocupación de esa unidad: no es
  `misma`.
- **Los cruces de Cliopatria son de su v0.2.0** (commit `ad28a69`), y la tubería carga la v0.2.1: un
  `ref_origen` puede no estar en el fichero nuevo. El slug de ChronoAtlas quita los diacríticos: «Han» y
  «Hán» dan los dos `cliopatria-han`, así que un slug no identifica una fila por sí solo.
- **`revisado` no da el ámbito.** La revisión cubre un área y unos años: Asia oriental 1900-1951 y, en
  CShapes contra Cliopatria, Europa 1914-1945. La tabla no tiene dónde guardarlo: está en el CSV.

### El CSV publicado

Un anexo por licencia, para no mezclarlas, en el raw lake (`raw.raw_documents`, y el blob en
`_cache/raw/chronoatlas/<sha256>.csv`):

| Documento | Licencia |
|---|---|
| `…/data/imports/cliopatria/polity-crosswalk.yaml#csv` | CC BY 4.0 |
| `…/data/imports/cshapes-2-0/polity-crosswalk.yaml#csv` | CC BY-NC-SA 4.0 |

Columnas: `dataset, ref_origen, ref_destino, polity_chronoatlas, tipo, por_que, desde, hasta, revisado,
ambito_revisado, fichero, version, commit, licencia, atribucion`. Respecto a la tabla añade el slug
original de ChronoAtlas, el ámbito revisado en JSON y la atribución en cada fila: la cita literal de
ChronoAtlas, con el enlace a la licencia, porque el CSV puede viajar suelto.

El CSV es del commit y no depende de la BD, así que siempre lleva el `ref_destino` sin resolver contra
ella. Si difieren (hoy, en ninguna fila), manda la tabla para casar y `polity_chronoatlas` dice de dónde
sale cada uno.

`registrar_descarga` etiqueta todo anexo con la licencia de la fuente, CC0 aquí. `_licencia_de_anexos`
corrige `license_at_retrieval` y `attribution_text` en la misma transacción, y un test lo comprueba.

## Contrato con la web

- `hist.v_event` y las demás vistas de la interpretación por defecto no ven nada de esto. Todavía no
  hay una `hist.v_event_interp`: si la web quiere estos eventos, hay que añadirla (aparte) o leer
  `hist.event` con `hist.interpretation_assertion`, filtrando **siempre** por `chronoatlas`.
- El título está en `hist.entity_name` y el resumen en `hist.event.note`. Las citas, en las
  afirmaciones de `source_kind='bibliography'` cuyo locator empieza por `<evento>:`.
- Licencia y atribución: `hist.v_interpretacion_licencia`. `hist.shape_de('chronoatlas', d)` no da
  filas.
- `staging.hist_cruce` es legible por `app_web`, pero es evidencia de identidad, no datos que enseñar:
  si se enseña, hay que citar la licencia de cada fila, y los de CShapes no admiten uso comercial.

## Medidas (copia desechable de la BD, commit `4df9d52`, 2026-11-05)

Comando real con `--archivo` sobre el tar de 106 MB (`chronoatlas-4df9d52.tar`):

| Medida | Valor |
|---|---|
| Ficheros fijados y leídos | 88 de 14.879 (794 KB) |
| Extracto CC0 (`Captura.contenido`) | 771.747 bytes, sha256 `82e935f2…` |
| CSV de cruces | `cruces-cliopatria.csv` 20.128 B, `cruces-cshapes_2_0.csv` 123.803 B |
| Eventos | 7 leídos, 7 cargados, con 19 citas y 17 participaciones |
| Fichas | 9 leídas: 5 bibliográficas cargadas, 4 de dataset omitidas |
| Polities | 62 leídas: 4 unidades, 58 omitidas |
| Nombres | 3.246 de OHM no reingeridos, 0 propios |
| Lindes y relaciones | 0 |
| Cruces de Cliopatria | 27: 22 a `wikidata:`, 5 a `ohm_relation:` |
| Cruces de CShapes | 117: 30 a `wikidata:`, 10 a `ohm_relation:`, 77 a `cliopatria-*`; 22 sin `why`, 8 con límite |
| Equivalencias | 4 `misma`: 3 `qid_verificado`, 1 `cruce_chronoatlas`, ninguna propuesta |
| Referencias ausentes | `identidad_relaciones_ausentes`, `cruces_destino_alternativo`, `eventos_participantes_sin_unidad`: 0 |
| Informe | 84 filas: 18 cargadas y 66 omitidas (58 polities, 4 fichas de dataset, 4 carpetas) |
| Tiempo de la carga | 5,0 s la primera y 0,9 s la segunda (con otras cargas en la misma máquina), más unos 10 s de arrancar el contenedor |
| Descarga sin `--archivo`, probada una vez | 100 s, mismos bytes que del tar en el extracto y en los anexos |

Contadores de cambio de la primera carga, medidos desde vacío en una transacción deshecha:

```text
hist_fuentes.cambios      = {'unidades_nuevas': 4, 'nombres_nuevos': 4, 'codigos_nuevos': 7, 'equivalencias_nuevas': 4}
chronoatlas.cambios_extra = {'fichas_nuevas': 5, 'citas_nuevas': 19, 'eventos_nuevos': 7, 'participantes_nuevos': 17, 'cruces_nuevos': 144}
```

Segundo run, carga real en una BD de pruebas:

```text
hist_fuentes.cambios = {}
chronoatlas.cambios_extra = {}
```

Comprobado después de la carga:

- `scripts/verify_fronteras_hist.sql`: OK (71 s). `scripts/metricas_ohm.sql`: idéntico al de antes.
- `scripts/chronoatlas_catalogo.py` sobre el tar da un CSV idéntico, byte a byte, a
  `catalogs/chronoatlas_ficheros.csv`, y cuadra con el `sha256sum` hecho aparte.
- `hist.v_event` da 1.843 filas y `hist.event` 1.850: los 7 de ChronoAtlas no se ven.
- Las 67 referencias `wikidata:` y `ohm_relation:` de los cruces resuelven a una sola polity por defecto.
- Las 62 polities de ChronoAtlas resuelven a una sola polity por defecto cada una, y con QID, la misma.
- El down de la 160, en `ci` y en una transacción deshecha, deja 0 eventos y 0 fichas, y borra los 21
  nodos de `public.entities` que había creado la carga.

Mirado a ojo: los títulos y las fechas de los 7 eventos coinciden con sus ficheros, y cada uno enlaza su
primera cita. La vigencia de las unidades es la ventana de ChronoAtlas (Estados Unidos, 1899-1952), no
la del Estado; está dicho arriba. `cshapes-710` enlaza con Qing sin `why` ni límite, tal como viene, y
un lector que quiera acotarlo tiene `desde` y `hasta` solo en las otras dos filas de esa unidad.

## Orden de despliegue

1. `migrate up` hasta la 160: trae la fuente, la interpretación, `hist.vocab` y `staging.hist_cruce`.
2. Imagen nueva de la ingesta (worker): el comando, este adaptador y su catálogo.
3. `datamaps-ingest hist-chronoatlas-sync --dry-run`. Debe decir `eventos_nuevos=7`, `fichas_nuevas=5`,
   `cruces_nuevos=144`, `unidades_nuevas=4`, `equivalencias_nuevas=4`, y ninguna propuesta.
4. Sin `--dry-run`. **Antes que `hist-cliopatria-sync` y `hist-cshapes-sync`**, que leen sus cruces.
   Si ya corrieron, vuelve a lanzarlos: ganan esa evidencia.
5. `REFRESH MATERIALIZED VIEW hist.cobertura_anual`, si aún no se hizo tras la 160. ChronoAtlas no
   tiene lindes y no lo necesita por sí mismo, pero la 160 sí lo pide.
6. `scripts/verify_fronteras_hist.sql` y `scripts/metricas_ohm.sql`: métricas iguales a las de antes.

`--permitir-borrado` no hace falta para esto. Solo para confirmar a propósito que se van las 4 unidades
o que el lote viene vacío; con el lote vacío se borra todo lo de esta fuente, cruces incluidos, y
Cliopatria y CShapes pierden esa evidencia en su siguiente carga.

### Una versión nueva

El watcher (`VIGILABLES`) marca el commit nuevo para revisión; nunca ingiere solo.

1. Baja el tar del commit, y actualiza commit y sha256 de `data/LICENSE` en
   `catalogs/hist_fuentes_versiones.csv`.
2. Regenera el catálogo. La lista de lo que se lee está en `chronoatlas.clasifica_ruta`, así que un
   evento, una ficha o una polity nuevos entran solos, y el diff lo enseña:

   ```bash
   python scripts/chronoatlas_catalogo.py F.tar [--sumas SHA256SUMS] --salida catalogs/chronoatlas_ficheros.csv
   ```

3. Revisa las licencias de cada carpeta, `TIPOS_EVENTO` y `TIPOS_UNIDAD`.
4. `--dry-run`, y mira `eventos_borrados`, `cruces_borrados`, `identidad_relaciones_ausentes`,
   `cruces_destino_alternativo` y `eventos_participantes_sin_unidad`.
