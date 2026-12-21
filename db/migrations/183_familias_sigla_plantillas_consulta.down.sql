-- Deshace la 183: solo lo que la 183 creó.
--   · v_partido vuelve a la de la 181 (sin `familia`: un CREATE OR REPLACE no quita columnas, así que
--     se borra y se crea de nuevo, con su comentario y su permiso);
--   · fuera v_consulta_defecto, consulta_defecto (con sus filas), familia_sigla (con sus filas) y las
--     funciones familia_de_sigla y sigla_compacta.
-- Locks: ACCESS EXCLUSIVE sobre v_partido y las tablas nuevas (la web no las lee todavía).

DROP VIEW elections.v_consulta_defecto;
DROP TABLE elections.consulta_defecto;

DROP VIEW elections.v_partido;
CREATE VIEW elections.v_partido AS
WITH pares AS (
    SELECT e.jurisdiccion_id, p.canonico_id AS partido_id
      FROM elections.candidatura c
      JOIN elections.eleccion e ON e.id = c.eleccion_id
      JOIN elections.partido p  ON p.id = c.partido_id
    UNION
    SELECT p.jurisdiccion_id, p.canonico_id
      FROM elections.partido p
     WHERE p.jurisdiccion_id IS NOT NULL
), colores AS (
    SELECT pa.jurisdiccion_id,
           p.id                  AS partido_id,
           p.sigla,
           p.nombre,
           p.color_hex::text     AS color_bd,
           CASE WHEN lower(btrim(p.color_hex)) IN ('#888888', '#888', '#e5e7eb') THEN NULL
                ELSE p.color_hex::text END AS color_propio,
           cc.color_hex          AS color_curado,
           j.color_partido       AS regla_color
      FROM pares pa
      JOIN elections.jurisdiccion j ON j.id = pa.jurisdiccion_id
      JOIN elections.partido p      ON p.id = pa.partido_id
      LEFT JOIN elections.color_partido_curado cc
        ON cc.jurisdiccion_id = pa.jurisdiccion_id AND cc.sigla = p.sigla
)
SELECT jurisdiccion_id, partido_id, sigla, nombre, color_bd, color_propio, color_curado, regla_color,
       CASE WHEN regla_color = 'bd' THEN color_bd
            ELSE COALESCE(color_propio, color_curado) END AS color,
       CASE WHEN regla_color = 'bd'      THEN 'bd'
            WHEN color_propio IS NOT NULL THEN 'propio'
            WHEN color_curado IS NOT NULL THEN 'curado'
            ELSE 'determinista' END                       AS origen_color
  FROM colores;

COMMENT ON VIEW elections.v_partido IS
    'Partidos canonicos de cada jurisdiccion (los de las candidaturas de sus elecciones y los suyos) '
    'con el color que pinta la app (181). color_bd = color_hex; color_propio = color_hex salvo los '
    'rellenos grises; color_curado = elections.color_partido_curado; color = el que se pinta segun '
    'jurisdiccion.color_partido (NULL = el determinista de la app); origen_color = de donde sale.';
GRANT SELECT ON elections.v_partido TO app_web;

DROP FUNCTION elections.familia_de_sigla(text, text);
DROP TABLE elections.familia_sigla;
DROP FUNCTION elections.sigla_compacta(text);
