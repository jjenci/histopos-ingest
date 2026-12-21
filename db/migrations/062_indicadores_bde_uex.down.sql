-- Revierte la 062: solo quita las preferencias de dato de los cuatro
-- códigos. Los propios códigos (`indicador`) y su `preferencia_dato` previa
-- ya los borra la 061 al bajar; esta migración no crea nada más.
DELETE FROM indicadores.preferencia_dato
 WHERE indicador IN ('tipo_cambio', 'deuda_externa', 'reservas_internacionales', 'competitividad');
