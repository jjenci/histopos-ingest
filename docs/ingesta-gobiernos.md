# Gobiernos: partido, ideología y gobiernos subnacionales (151-153)

«Quién gobierna» una entidad en una fecha y con qué partido. Wikidata (CC0) es la fuente, y un
catálogo editorial corrige o rellena lo que haga falta. El código puro está en
`ingest/datamaps_ingest/gobiernos.py`, que la CI prueba con fixtures. La parte de BD está en
`gobiernos_db.py`. El cargador de red es `scripts/load_wikidata_gobiernos.py`.

## Modelo

| Tabla / función | Qué es |
|---|---|
| `hist.party` (151) | Partido como agente histórico (`entity_type` `party`). Su QID va en `hist.entity_code`. Nombre y sigla van en `hist.entity_name`: `common` en es/en y `short` para la sigla. Lleva su fundación y disolución (P571/P576) y su color (P465). `partido_entity_id` lo casa con el `elections.partido` que es el mismo partido. |
| `hist.affiliation` (151) | Afiliación de una persona a un partido (P102), con fechas. `attrs.origen` vale `P102`, `calificador` (el P102 es calificador del enunciado del mandato, con `tenure_id`) o `editorial`. |
| `hist.party_position` (151) | Posición P1387 traducida a `hist.posicion_politica`: 8 claves y un eje de -3 a 3, con la transversal sin eje. |
| `hist.party_ideology` (151) | Ideología P1142 tal cual, con su QID y su etiqueta. Solo se usa en la ficha. |
| `hist.tenure` + `src_ref`/`attrs` (152) | Mandatos. Los subnacionales cuelgan del `entity_id` de la `geo.entidad` de la CCAA o del estado; no se crea una `hist.polity` por cada unidad. |
| `hist.v_mandato`, `hist.v_affiliation`, `hist.v_party_position` | Vistas de la interpretación por defecto, con la fuente y la licencia. **Lo editorial prevalece** (patrón de la 108): una fila de fuente se oculta si una editorial dice lo mismo. |
| `hist.partido_de(persona, fecha, mandato)` (153) | Elige el partido de la persona en esa fecha. |
| `hist.gobierno_en(entidad, fecha, subir)` (153) | Devuelve un mandato por `geo.entidad.id`, con su partido, sigla, color, posición, bloque, fuentes y licencias. |
| `hist.gobiernos_en(entidades[], fecha)` (153) | Lo mismo para muchas entidades a la vez, pensado para la lente «Gobierno». |

`hist.partido_de` elige el partido por este orden:

1. La afiliación editorial.
2. El P102 calificador del enunciado del mandato.
3. Un P102 fechado que contenga la fecha.
4. El único P102 sin fecha de la persona.
5. Si no hay ninguno, `NULL`, con el motivo `ambiguo` o `sin_afiliacion`.

Es el espejo de `gobiernos.partido_en`. Si cambias una, cambia la otra.

`hist.gobierno_en` elige el mandato y sus datos así:

- **Mandato:** el jefe de gobierno gana al jefe de Estado. Después cuenta, por este orden, que sea editorial, que sea cierto en la fecha y que tenga el inicio más reciente. Con `subir` y sin mandato propio, sube por `geo.entidad_jerarquia` y devuelve la entidad de la que viene en `entidad_origen_id`.
- **Color:** el del sistema (`elections.partido`, salvo el gris por defecto `#888888`). Si no hay, el P465. Si tampoco, uno fijo calculado del id.
- **Bloque:** el de `elections.espectro`, por la familia del partido casado, que es lo que se edita en `/admin`. Si el partido no está casado, el signo del eje de la posición.

## Cargas

```sh
# Catálogos editoriales (también desde la cola: ops.comando hist-gobiernos-load)
python -m datamaps_ingest.cli hist-gobiernos-load

# Wikidata (manual, red)
python /scripts/load_wikidata_gobiernos.py --cache /cache [--solo-qid Q29] [--unidad ine_ccaa:09] \
    [--fase partidos|subnacional|todo] [--dry-run] [--reprocesar]
python /scripts/medir_gobiernos.py --cache /cache [--grabar ingest/tests/fixtures/gobiernos] [--catalogo]
psql ... < scripts/verify_gobiernos.sql
```

- **Subnacional.** Los titulares salen de P39 sobre el cargo de cada unidad de `catalogs/gobierno_unidades.csv` (las 19 CCAA y 55 unidades de EE. UU.: estados, DC y territorios), recortados a `desde`. Se añade el P6 de la unidad cuando no repite un P39, es decir, cuando no es la misma persona con un inicio a 31 días o menos. Un mandato sin ninguna fecha se descarta.
- **Partidos.** Se cargan P102 de las personas en alcance y los calificadores `pq:P102`. De cada partido se cargan nombre, sigla, color, posición e ideología. Al final se aplica el casamiento de `catalogs/hist_partidos.csv`. El `--dry-run` sugiere casamientos por `elections.fam_sigla`, pero no los aplica.
- **Escritura.** El cargador primero descarga todo y luego escribe en una sola transacción. Si un lote falla, termina con código 1. Es idempotente: una segunda pasada con la misma caché da `nuevas=0`.

## Catálogos

- `gobierno_unidades.csv`: unidad (`ine_ccaa:NN` o `adm1:US-XX`), QID de la unidad, cargo(s), rol, `desde` y nota.
  - CCAA: recorte común a 1977-01-01.
  - Cataluña: desde el RDL 41/1977.
  - EE. UU.: sin recorte.
- `hist_gobiernos.csv`: mandatos, afiliaciones y posiciones editoriales. Solo admite filas con nota y fuente verificable. Hoy está **vacío** y documenta los huecos conocidos:
  - Murcia, con 4 de unos 7 titulares.
  - Canarias, con 6 de unos 9.
  - Cataluña entre 2017-10-28 y 2018-05-17 (art. 155), que es un hueco real.
  - La posición del PP.
- `hist_partidos.csv`: casamiento QID ↔ `elections.partido`. Cubre PSOE, PP, CDC, ERC, CDS y Junts.

## Medidas (2026-10-25)

- **Unidades:** 19/19 CCAA con ISO 3166-2 y cargo; tres de ellas (Extremadura, Canarias, Ceuta) no tienen P1313 y el cargo sale por P1001. EE. UU.: 56 unidades con ISO 3166-2, 55 con cargo (US-UM no tiene).
- **Casos de prueba:** cargo de Cataluña, 144 titulares desde 1359 (135 caen por `desde`); California, 42; Virginia Occidental, 38; Extremadura, 4.
- **Personas desde 1900:** 70 de 72 tienen P102; 20 tienen alguno fechado.
- **Posición del PP:** Wikidata da «derecha» (Q76074), no «centroderecha».
- **Municipios (fase 3): aplazada.** Solo el 27 % de los enunciados P6 tiene fecha y solo el 17 % de los alcaldes tiene P102.
- **P39 por cargo nacional (fase 2b):** fuera de alcance, queda como siguiente paso.
