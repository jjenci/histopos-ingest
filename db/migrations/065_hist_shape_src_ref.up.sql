-- El índice sin el cual reprocesar OHM es inviable.
--
-- `src_ref` (`ohm:relation/<id>`) es la CLAVE NATURAL con la que el cargador vuelve a
-- encontrar cada linde: es lo único que hace idempotente el modo `--reprocesar` que
-- introdujo el Bloque 4. Y no tenía índice.
--
-- Con pocas filas modificadas el seq scan pasa desapercibido —el primer reprocesado, que
-- solo cambió 36 geometrías, tardó 25 minutos—. Con muchas, no: dentro de una transacción
-- larga las versiones muertas de las filas ya actualizadas no se pueden limpiar, así que
-- la tabla que hay que recorrer CRECE con cada update y el trabajo entero se vuelve
-- cuadrático. Medido el 2026-09-13, al reprocesar también las fechas: **25 lindes
-- corregidas en 18 minutos**, unas 3 horas proyectadas para las 3.965 relaciones. Con el
-- índice, cada update es una búsqueda directa.
--
-- Va aparte de la 063 (que crea `hist.cobertura_anual`) y no dentro porque la 063 ya
-- estaba aplicada en la BD de dev cuando se midió esto, y revertirla para reescribirla
-- habría tirado los ~35 minutos de `REFRESH` de la matview.

CREATE INDEX IF NOT EXISTS ix_shape_src_ref ON hist.territory_shape (src_ref);
