-- 159 · Traducciones de los textos del catálogo: la versión en inglés de la web.
--
-- El español sigue en cada tabla y no se toca. Aquí va el otro idioma, una fila por texto:
--
--   ambito + clave + campo  qué texto traduce (la clave es polimórfica, por eso no hay FK;
--                           formato por ámbito en `datamaps_ingest/traducciones.py`)
--   hash_origen             md5 del español al traducirlo: si `md5(español) <> hash_origen`,
--                           alguien cambió el español y la traducción está obsoleta
--
-- Tabla derivada: su dueño es `ingest/catalogs/traducciones_en.csv`, que carga
-- `traduccion-load`. `traduccion-cobertura` informa de lo que falta y de lo obsoleto.
-- No lee datos de la ingesta: pasa sobre el baseline vacío (db/baseline/README.md).

CREATE TABLE meta.traduccion (
    ambito       text NOT NULL,
    clave        text NOT NULL,
    campo        text NOT NULL,
    idioma       text NOT NULL,
    texto        text NOT NULL,
    hash_origen  text NOT NULL,
    actualizado  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ambito, clave, campo, idioma),
    -- Lista cerrada: el español no entra porque es el origen, y un idioma nuevo es una decisión.
    CONSTRAINT traduccion_idioma_check CHECK (idioma IN ('en')),
    CONSTRAINT traduccion_hash_origen_check CHECK (hash_origen ~ '^[0-9a-f]{32}$')
);

COMMENT ON TABLE meta.traduccion IS
    'Textos del catálogo en otros idiomas. Dueño: ingest/catalogs/traducciones_en.csv (traduccion-load). '
    'Sin fila, la web cae al español de la tabla de origen.';
COMMENT ON COLUMN meta.traduccion.hash_origen IS
    'md5 del texto en español al traducirlo. Distinto del md5 actual = traducción obsoleta (traduccion-cobertura).';

-- Las DEFAULT PRIVILEGES de la 148 valen solo si migra el mismo rol: mejor explícito.
GRANT SELECT ON meta.traduccion TO app_web;
