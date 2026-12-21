-- Deshace la 182: devuelve a elections.resultado_de y elections.participacion_de las definiciones
-- de la 179 (SQL de una sentencia sobre v_resultado_entidad y v_participacion_entidad, que se
-- despliegan en la consulta que las llama). Misma firma: CREATE OR REPLACE, sin locks de tabla; el
-- SET plan_cache_mode de la 182 desaparece con la definición nueva. Ningún dato cambia.

CREATE OR REPLACE FUNCTION elections.resultado_de(p_eleccion text, p_entidades bigint[],
                                       p_vuelta integer DEFAULT 1, p_tier integer DEFAULT 1)
RETURNS TABLE (entidad_id bigint, candidatura_id integer, partido_id integer, votos bigint,
               escanos integer)
LANGUAGE sql STABLE PARALLEL SAFE
AS $$
    SELECT v.entidad_id, v.candidatura_id, v.partido_id, v.votos, v.escanos
      FROM elections.v_resultado_entidad v
     WHERE v.eleccion_id = p_eleccion
       AND v.entidad_id = ANY (p_entidades)
       AND v.vuelta = p_vuelta
       AND v.tier = p_tier
$$;

COMMENT ON FUNCTION elections.resultado_de(text, bigint[], integer, integer) IS
    'Votos y escanos de una eleccion (vuelta y tier) en una lista de entidades de cualquier nivel, '
    'por candidatura y con el partido canonico (179). Las filas de v_resultado_entidad; sin orden. '
    'Una entidad sin datos no sale.';

CREATE OR REPLACE FUNCTION elections.participacion_de(p_eleccion text, p_entidades bigint[],
                                           p_vuelta integer DEFAULT 1, p_tier integer DEFAULT 1)
RETURNS TABLE (entidad_id bigint, censo bigint, votantes bigint, votos_validos bigint,
               votos_blancos bigint, votos_nulos bigint)
LANGUAGE sql STABLE PARALLEL SAFE
AS $$
    SELECT v.entidad_id, v.censo, v.votantes, v.votos_validos, v.votos_blancos, v.votos_nulos
      FROM elections.v_participacion_entidad v
     WHERE v.eleccion_id = p_eleccion
       AND v.entidad_id = ANY (p_entidades)
       AND v.vuelta = p_vuelta
       AND v.tier = p_tier
$$;

COMMENT ON FUNCTION elections.participacion_de(text, bigint[], integer, integer) IS
    'Censo, votantes, validos, blancos y nulos de una eleccion (vuelta y tier) en una lista de '
    'entidades de cualquier nivel (179). Las filas de v_participacion_entidad; sin orden. Una '
    'entidad sin datos no sale.';

GRANT EXECUTE ON FUNCTION elections.resultado_de(text, bigint[], integer, integer),
                          elections.participacion_de(text, bigint[], integer, integer) TO app_web;
