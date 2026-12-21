-- Fase 7 (A4): qué campos de un objeto se pueden enseñar fuera del panel de operador.
--
-- meta.campo.publico: un campo es público si la ficha pública de un agente puede leerlo. La app
-- (paso A5) deja de hacer `SELECT *` en la ficha y lee solo los públicos, así que una columna
-- nueva ya no se publica sola: meta-sync da de alta cada columna nueva (meta_sync._insertar) sin
-- nombrar `publico`, y el DEFAULT false la deja PRIVADA hasta que alguien la marque (casilla
-- «Público» del admin). Antes, el próximo meta-sync habría publicado descarte_motivo y
-- licencia_evidencia_id de raw.raw_sources.
--
-- Backfill: públicos los campos activos de los objetos con alguna faceta activa (los que tienen
-- ficha de agente: hoy dataset, entidad, indicador y raw_source), SALVO los internos de las
-- fuentes (notes, ingestion_status y, si llegan a ser campo, descarte_motivo y
-- licencia_evidencia_id). Los demás objetos no tienen ficha pública: quedan privados.
--
-- Permisos: app_web tiene SELECT, INSERT, UPDATE y DELETE sobre la tabla (148): la columna los
-- hereda, sin GRANT nuevo.
--
-- LOCKS. ADD COLUMN con DEFAULT constante no reescribe la tabla (solo catálogo); ACCESS
-- EXCLUSIVE sobre meta.campo (≈ 200 filas) hasta el COMMIT. El UPDATE toca unas decenas de filas
-- (con su fila de auditoría cada una). Milisegundos.

ALTER TABLE meta.campo ADD COLUMN publico boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN meta.campo.publico IS
    'Se enseña en la ficha pública del agente. Nace false: meta-sync da de alta las columnas nuevas privadas (185).';

UPDATE meta.campo c
   SET publico = true
  FROM meta.objeto o
 WHERE o.id = c.objeto_id
   AND c.activo
   AND EXISTS (SELECT 1 FROM meta.faceta f WHERE f.objeto_id = o.id AND f.activo)
   AND NOT (o.clave = 'raw_source'
            AND c.clave IN ('notes', 'ingestion_status', 'descarte_motivo', 'licencia_evidencia_id'));
