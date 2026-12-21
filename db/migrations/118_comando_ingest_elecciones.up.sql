-- Comandos de la cola para las elecciones genericas (118).
--
-- `ingest-elecciones` carga las elecciones generales de un pais (DE, PT, IT, FR, CZ)
-- desde su fuente primaria oficial a las tablas de la 117. `--anio` acota a una
-- eleccion; sin el se recorren todas las conocidas. `--archivo` (fichero bajado a
-- mano) es de terminal y no se expone, como el `--zip` del Nomenclator.
-- `elecciones-fuentes-load` vuelca el indice de procedencia (119) desde el CSV del
-- repo; `--path` no se expone, misma regla que `catalog-load`.
--
-- La contrapartida es `worker.COMANDOS`; `tests/test_worker.py` exige que coincidan.

INSERT INTO ops.comando (clave, label, descripcion, categoria, params, escribe, timeout_s, concurrente, orden) VALUES
    ('ingest-elecciones', 'Ingerir elecciones generales de un pais',
     'Resultados por circunscripcion (votos y escanos por partido) desde la fuente '
     'primaria oficial. Paises: DE PT IT FR CZ. Sin --anio carga todas las elecciones '
     'conocidas del pais. Con --no-geometrias omite las fronteras de circunscripcion.',
     'elecciones',
     '[{"nombre":"pais","flag":"--pais","tipo":"str","requerido":true,'
       '"opciones":["DE","PT","IT","FR","CZ"]},'
      '{"nombre":"anio","flag":"--anio","tipo":"int","requerido":false},'
      '{"nombre":"geometrias","flag":"--geometrias","tipo":"bool","requerido":false,"default":true}]',
     true, 7200, false, 63),
    ('elecciones-fuentes-load', 'Cargar el indice de fuentes electorales',
     'Vuelca ingest/catalogs/elecciones_fuentes_indice.csv en elections.jurisdiccion_fuente: '
     'el indice de procedencia de Poliwave (solo enlaces a fuentes primarias).',
     'catalogo', '[]', true, 300, false, 64)
ON CONFLICT (clave) DO NOTHING;
