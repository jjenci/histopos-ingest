-- Deshace la 185: fuera meta.campo.publico (con su comentario). ACCESS EXCLUSIVE sobre
-- meta.campo, solo catálogo (DROP COLUMN no reescribe la tabla). Lo marcado a mano se pierde.
ALTER TABLE meta.campo DROP COLUMN publico;
