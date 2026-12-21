-- Vacía el metamodelo sin tirar el esquema (de eso se encarga la 040).
--
-- Borra en orden inverso a las FK. Si alguien ha creado objetos nativos con
-- registros, el ON DELETE RESTRICT de `meta.registro.objeto_id` hará fallar este
-- down a propósito: perder datos que solo viven aquí tiene que ser una decisión
-- explícita (borrar esos registros a mano), no un efecto secundario.

DELETE FROM meta.tipo_relacion;
DELETE FROM meta.campo;
DELETE FROM meta.objeto;
