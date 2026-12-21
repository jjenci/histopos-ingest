-- Revierte 052. Tabla aditiva dentro de `hist`; nada fuera depende de ella.
DROP VIEW  IF EXISTS hist.v_entity_code;
DROP TABLE IF EXISTS hist.entity_code;
