-- Comando de la cola para Senado, europeas y municipales de Espana (157).
--
-- `ingest-mir` carga una eleccion del Ministerio del Interior (infoelectoral) que no
-- es el Congreso: `--tipo senado|europeas|municipales`, `--anio` y `--mes`. Lee los
-- DAT del mirror JaimeObregon/infoelectoral (commit fijado en sources/mir.py), que
-- llega hasta 2019. `--zip` (ZIP oficial bajado a mano con
-- scripts/download_infoelectoral.py, para 2023 y 2024) es de terminal y no se expone,
-- como el `--zip` del Nomenclator.
--
-- La evidencia de licencia NO se siembra aqui: su texto tiene que ser la cita literal
-- del aviso legal cotejada a mano. La plantilla esta en docs/ingesta-elecciones.md.
-- Sin evidencia verificada, el cargador deja la eleccion en borrador (deleted_at).
--
-- La contrapartida es `worker.COMANDOS`. `tests/test_worker.py` exige que coincidan.

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('ingest-mir', 'Ingerir Senado, europeas o municipales de Espana',
     'Resultados del Ministerio del Interior por municipio, provincia y circunscripcion '
     '(Senado con sus islas, europeas en circunscripcion unica, municipales hasta municipio). '
     'Valida los escanos contra los del fichero oficial. Sin evidencia de licencia verificada '
     'la eleccion queda en borrador.',
     'elecciones',
     '[{"nombre":"tipo","flag":"--tipo","tipo":"str","requerido":true,'
       '"opciones":["senado","europeas","municipales"]},'
      '{"nombre":"anio","flag":"--anio","tipo":"int","requerido":true},'
      '{"nombre":"mes","flag":"--mes","tipo":"int","requerido":true}]',
     true, 7200, false, 65)
ON CONFLICT (clave) DO NOTHING;
