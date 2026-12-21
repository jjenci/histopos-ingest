-- Vuelve a calcular el catalogo desde `observacion` en cada peticion.
--
-- NO DESTRUYE NINGUN DATO: todo lo que se retira aqui es derivado de
-- `indicadores.observacion`, que no se toca. Reaplicar la 050 lo reconstruye entero sin
-- reingerir nada. Lo que si vuelve es la portada de 25 s.

-- Los jobs ya ejecutados apuntan a la clave por FK, asi que primero se van ellos: son
-- bitacora de un comando que deja de existir, no datos que nadie vaya a echar de menos.
DELETE FROM ops.job WHERE comando = 'catalogo-refrescar';
DELETE FROM ops.comando WHERE clave = 'catalogo-refrescar';

DROP FUNCTION IF EXISTS indicadores.refrescar_catalogo(boolean);
DROP TABLE IF EXISTS indicadores.catalogo_refresco;
DROP MATERIALIZED VIEW IF EXISTS indicadores.catalogo_serie_nivel;
DROP MATERIALIZED VIEW IF EXISTS indicadores.catalogo_variante;
