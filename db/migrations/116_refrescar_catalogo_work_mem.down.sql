-- Revierte la 116: la funcion vuelve a correr con el work_mem de la sesion.
ALTER FUNCTION indicadores.refrescar_catalogo(boolean) RESET work_mem;
