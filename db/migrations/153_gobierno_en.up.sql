-- «Quien gobierna» una entidad en una fecha, con su partido: el contrato SQL de la lente
-- «Gobierno» del mapa y de la ficha (fase 4 en la app).
--
-- TRES FUNCIONES, todas de solo lectura sobre hist.* y elections.* (nada se escribe):
--   * `hist.partido_de(persona, fecha, mandato)`: el partido de una persona en una fecha.
--     ESPEJO de `gobiernos.partido_en` (Python, probado en la CI con fixtures de WDQS):
--       1. afiliacion editorial que contiene la fecha;
--       2. P102 calificador del enunciado del mandato (attrs.origen = 'calificador');
--       3. P102 fechado que contiene la fecha;
--       4. el UNICO P102 sin fecha de la persona;
--       5. ninguno: party_id NULL y motivo 'ambiguo' (varios sin fecha) o 'sin_afiliacion'.
--     Dentro de un nivel gana el inicio mas reciente y despues el QID menor.
--   * `hist.gobierno_en(entidad, fecha, subir)`: UN mandato por entidad (geo.entidad.id).
--     Los agentes de la entidad son su propio entity_id (CCAA, estados de EE. UU.) y las
--     polities enlazadas por el codigo `hist_polity` vigente en la fecha, como en
--     `geo.v_entidad_relacion` (107). Orden: jefe de gobierno antes que jefe de Estado,
--     editorial, cierto en la fecha y no solo posible, inicio mas reciente. Con `subir` y sin
--     mandato propio, sube por `geo.entidad_jerarquia` 'contiene' y dice de donde viene
--     (`entidad_origen_id`). El color: el del sistema (`elections.partido`, si el partido esta
--     casado y no es el gris por defecto), si no el de Wikidata (P465), si no uno fijo sacado
--     del id. El bloque: `elections.espectro` de la familia del partido casado (lo que se edita
--     en /admin), si no el signo del eje de la posicion.
--   * `hist.gobiernos_en(entidades[], fecha)`: lo mismo para muchas a la vez (la lente).
--
-- Sin mandato en la fecha la funcion no devuelve filas: la leyenda dice «sin datos».

CREATE FUNCTION hist.partido_de(p_persona uuid, p_fecha date, p_tenure uuid DEFAULT NULL)
RETURNS TABLE (party_id uuid, fuente text, licencia text, editorial boolean, motivo text)
LANGUAGE sql STABLE AS $$
    WITH af AS (
        SELECT a.party_id, a.fuente, a.licencia, a.editorial, a.start_earliest, a.possible,
               CASE WHEN a.editorial THEN 'editorial'
                    WHEN a.attrs->>'origen' = 'calificador' THEN 'calificador'
                    ELSE 'P102' END AS origen,
               (a.start_earliest IS NOT NULL OR a.start_latest IS NOT NULL
                OR a.end_earliest IS NOT NULL OR a.end_latest IS NOT NULL) AS fechada,
               a.attrs->>'tenure_id' AS tenure_id,
               (SELECT min(ec.code COLLATE "C") FROM hist.entity_code ec
                 WHERE ec.entity_id = a.party_id AND ec.scheme = 'wikidata') AS qid
          FROM hist.v_affiliation a
         WHERE a.person_id = p_persona
    ), cand AS (
        SELECT af.*, CASE af.origen WHEN 'editorial' THEN 1 WHEN 'calificador' THEN 2 ELSE 3 END AS nivel
          FROM af
         WHERE af.possible @> p_fecha
           AND (af.origen <> 'P102' OR af.fechada)
           AND (af.origen <> 'calificador' OR p_tenure IS NULL OR af.tenure_id = p_tenure::text)
        UNION ALL
        SELECT af.*, 4 FROM af
         WHERE af.origen = 'P102' AND NOT af.fechada
           AND (SELECT count(*) FROM af x WHERE x.origen = 'P102' AND NOT x.fechada) = 1
    ), elegido AS (
        SELECT c.party_id, c.fuente, c.licencia, c.editorial,
               CASE c.nivel WHEN 1 THEN 'editorial' WHEN 2 THEN 'calificador'
                            WHEN 3 THEN 'fechado' ELSE 'unico_sin_fecha' END AS motivo
          FROM cand c
         ORDER BY c.nivel, c.start_earliest DESC NULLS LAST, c.qid COLLATE "C" NULLS LAST, c.party_id
         LIMIT 1
    )
    SELECT * FROM elegido
    UNION ALL
    SELECT NULL::uuid, NULL::text, NULL::text, NULL::boolean,
           CASE WHEN EXISTS (SELECT 1 FROM af WHERE af.origen = 'P102' AND NOT af.fechada)
                THEN 'ambiguo' ELSE 'sin_afiliacion' END
     WHERE NOT EXISTS (SELECT 1 FROM elegido)
$$;
COMMENT ON FUNCTION hist.partido_de(uuid, date, uuid) IS
'Partido de una persona en una fecha (hist.v_affiliation): editorial > P102 calificador del mandato p_tenure > P102 fechado que contiene la fecha > el unico P102 sin fecha > NULL con motivo ambiguo/sin_afiliacion. Una fila siempre. Espejo de gobiernos.partido_en.';

CREATE FUNCTION hist.gobierno_en(p_entidad bigint, p_fecha date, p_subir boolean DEFAULT false)
RETURNS TABLE (
    entidad_id bigint, entidad_origen_id bigint, rol text, tenure_id uuid,
    persona_id uuid, persona text, qid_persona text,
    partido_id uuid, partido text, sigla text, color_hex text,
    posicion text, posicion_eje smallint, bloque text,
    desde date, hasta date, "precision" text, cierto boolean,
    fuente_mandato text, fuente_partido text, licencias text[], motivo_partido text)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE sube AS (
        SELECT p_entidad AS ent, 0 AS prof
        UNION ALL
        SELECT j.padre_id, s.prof + 1
          FROM sube s
          JOIN geo.entidad_jerarquia j
            ON j.hijo_id = s.ent AND j.tipo = 'contiene' AND j.vigencia @> p_fecha
         WHERE p_subir AND s.prof < 8
    ), agentes AS (
        SELECT s.ent, s.prof, e.entity_id AS agente
          FROM sube s JOIN geo.entidad e ON e.id = s.ent
        UNION
        SELECT s.ent, s.prof, c.codigo::uuid
          FROM sube s
          JOIN geo.entidad_codigo c
            ON c.entidad_id = s.ent AND c.esquema = 'hist_polity' AND c.vigencia @> p_fecha
         WHERE c.codigo ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
    ), m AS (
        SELECT a.ent, a.prof, v.*
          FROM agentes a
          JOIN hist.v_mandato v ON v.polity_id = a.agente
         WHERE v.possible @> p_fecha AND v.role IN ('head_of_government', 'head_of_state')
         ORDER BY a.prof, (v.role = 'head_of_government') DESC, v.editorial DESC,
                  (v.certain @> p_fecha) DESC, v.start_earliest DESC NULLS LAST, v.id
         LIMIT 1
    )
    SELECT p_entidad, m.ent, m.role, m.id,
           m.person_id,
           COALESCE((SELECT n.name FROM hist.entity_name n
                      WHERE n.entity_id = m.person_id AND n.name_kind = 'common'
                      ORDER BY n.is_primary DESC, (n.lang = 'es') DESC NULLS LAST, n.name
                      LIMIT 1),
                    (SELECT pe.note FROM hist.person pe WHERE pe.entity_id = m.person_id)),
           (SELECT min(ec.code) FROM hist.entity_code ec
             WHERE ec.entity_id = m.person_id AND ec.scheme = 'wikidata'),
           pd.party_id,
           (SELECT n.name FROM hist.entity_name n
             WHERE n.entity_id = pd.party_id AND n.name_kind = 'common'
             ORDER BY n.is_primary DESC, (n.lang = 'es') DESC NULLS LAST, n.name LIMIT 1),
           COALESCE(ep.sigla,
                    (SELECT n.name FROM hist.entity_name n
                      WHERE n.entity_id = pd.party_id AND n.name_kind = 'short'
                      ORDER BY n.is_primary DESC, n.name LIMIT 1)),
           CASE WHEN pd.party_id IS NOT NULL THEN
                COALESCE(NULLIF(ep.color_hex::text, '#888888'), NULLIF(ec.color_hex::text, '#888888'),
                         hp.color_hex, '#' || substr(md5(pd.party_id::text), 1, 6)) END,
           pos.posicion, pos.eje,
           COALESCE(
               (SELECT es.bloque_id FROM elections.espectro es
                 WHERE es.familia = elections.fam_sigla(ec.sigla)
                   AND es.valid_from <= p_fecha AND (es.valid_to IS NULL OR es.valid_to > p_fecha)
                 ORDER BY es.valid_from DESC LIMIT 1),
               CASE WHEN pos.eje < 0 THEN 'izquierda' WHEN pos.eje > 0 THEN 'derecha'
                    WHEN pos.eje = 0 THEN 'centro' END),
           m.start_earliest, m.end_latest, m.precision, COALESCE(m.certain @> p_fecha, false),
           m.fuente, pd.fuente,
           ARRAY(SELECT DISTINCT l FROM unnest(ARRAY[m.licencia, pd.licencia, pos.licencia]) l
                  WHERE l IS NOT NULL ORDER BY l),
           pd.motivo
      FROM m
      CROSS JOIN LATERAL hist.partido_de(m.person_id, p_fecha, m.id) pd
      LEFT JOIN hist.party hp ON hp.entity_id = pd.party_id
      LEFT JOIN elections.partido ep ON ep.entity_id = hp.partido_entity_id
      LEFT JOIN elections.partido ec ON ec.id = ep.canonico_id
      LEFT JOIN LATERAL (
          SELECT vp.posicion, vp.eje, vp.licencia
            FROM hist.v_party_position vp
           WHERE vp.party_id = pd.party_id AND vp.possible @> p_fecha
           ORDER BY vp.editorial DESC, (vp.eje IS NOT NULL) DESC, (vp.certain @> p_fecha) DESC,
                    vp.start_earliest DESC NULLS LAST, vp.posicion
           LIMIT 1) pos ON true
$$;
COMMENT ON FUNCTION hist.gobierno_en(bigint, date, boolean) IS
'Quien gobierna la geo.entidad p_entidad en p_fecha: un mandato (jefe de gobierno > jefe de Estado; editorial, cierto, inicio mas reciente) con su partido (hist.partido_de), sigla, color (sistema > P465 > fijo), posicion y bloque (elections.espectro > signo del eje). Con p_subir, si la entidad no tiene mandato, el de la entidad que la contiene (entidad_origen_id). Sin filas = sin mandato conocido.';

CREATE FUNCTION hist.gobiernos_en(p_entidades bigint[], p_fecha date, p_subir boolean DEFAULT true)
RETURNS TABLE (
    entidad_id bigint, entidad_origen_id bigint, rol text, tenure_id uuid,
    persona_id uuid, persona text, qid_persona text,
    partido_id uuid, partido text, sigla text, color_hex text,
    posicion text, posicion_eje smallint, bloque text,
    desde date, hasta date, "precision" text, cierto boolean,
    fuente_mandato text, fuente_partido text, licencias text[], motivo_partido text)
LANGUAGE sql STABLE AS $$
    SELECT g.* FROM unnest(p_entidades) AS e(id)
     CROSS JOIN LATERAL hist.gobierno_en(e.id, p_fecha, p_subir) g
$$;
COMMENT ON FUNCTION hist.gobiernos_en(bigint[], date, boolean) IS
'hist.gobierno_en para muchas entidades a la vez (la lente Gobierno del mapa). Por defecto sube a la entidad que contiene a la que no tiene mandato propio: entidad_origen_id <> entidad_id lo dice.';

-- ── Comando de la cola ──────────────────────────────────────────────────────────
--
-- Solo los catalogos editoriales (hist_gobiernos.csv, hist_partidos.csv): locales y rapidos.
-- El cargador de Wikidata (scripts/load_wikidata_gobiernos.py) es manual, como los demas de red.

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('hist-gobiernos-load', 'Cargar gobiernos historicos (catalogos editoriales)',
     'Carga ingest/catalogs/hist_gobiernos.csv (mandatos, afiliaciones y posiciones editoriales) '
     'y casa los partidos de hist.party con elections.partido segun hist_partidos.csv. '
     'Idempotente: borra solo las filas del catalogo que ya no estan en el CSV.',
     'geo', '[]', true, 300, false, 44)
ON CONFLICT (clave) DO NOTHING;
