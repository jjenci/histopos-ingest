-- Revisión de la clasificación "del sistema" izquierda/centro/derecha (ver
-- 015_espectro_sistema): UPYD pasa a izquierda; CS, PNV, CIU, CC y CDS pasan a
-- derecha; centro queda reducido a PRC y PA.

UPDATE elections.espectro SET bloque_id = 'izquierda' WHERE familia = 'UPYD';
UPDATE elections.espectro SET bloque_id = 'derecha' WHERE familia IN ('CS', 'PNV', 'CIU', 'CC', 'CDS');
