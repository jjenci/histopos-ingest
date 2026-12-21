-- Revierte la activacion de ARA y FPP.
--
-- DESTRUCTIVO, igual que el `down` de la 036, la 044 y la 045: `fuente_serie.indicador`
-- tiene FK contra `indicador.codigo`, asi que retirar los codigos exige retirar antes las
-- series publicadas bajo ellos y sus observaciones.
--
-- Se retiran DOS conjuntos: las series de los 8 codigos nuevos, y TODAS las series de
-- `imf_ara_2026_05` e `imf_fpp_2025_12`, incluidas las cuatro del FPP que entran por
-- codigos ajenos (`deuda_publica_bruta`, `gasto_publico`, `ingresos_publicos`,
-- `saldo_primario`). Esos cuatro codigos NO se borran: los creo otra migracion y los
-- comparten el Fiscal Monitor y la Global Debt Database.
--
-- El raw lake NO se toca, de modo que volver a aplicar la 046 y reingerir reconstruye el
-- estado sin descargar de nuevo.
--
-- AFRREO no aparece aqui: la 046 no lo tocaba en BD (nunca tuvo series ni dataset_version).
-- Su retirada vive en el CSV y en `indicadores.py`, y se deshace con git, no con SQL.

DELETE FROM indicadores.observacion o
 USING indicadores.fuente_serie fs
 WHERE o.serie_id = fs.id
   AND (fs.source_id IN ('imf_ara_2026_05', 'imf_fpp_2025_12')
        OR fs.indicador IN (
           'gasto_publico_primario', 'intereses_deuda_publica', 'crecimiento_pib_real',
           'tipo_interes_real_deuda', 'reservas_metrica_ara',
           'reservas_meses_importaciones', 'reservas_sobre_m2',
           'reservas_sobre_deuda_corto_plazo'));

DELETE FROM indicadores.fuente_serie
 WHERE source_id IN ('imf_ara_2026_05', 'imf_fpp_2025_12')
    OR indicador IN (
       'gasto_publico_primario', 'intereses_deuda_publica', 'crecimiento_pib_real',
       'tipo_interes_real_deuda', 'reservas_metrica_ara',
       'reservas_meses_importaciones', 'reservas_sobre_m2',
       'reservas_sobre_deuda_corto_plazo');

-- La politica: fuera antes que el indicador y el dataset, que tienen FK. Se borran tanto
-- las filas que apuntan a los datasets nuevos como las tres de nivel `pais` que la 046
-- escribio apuntando al Fiscal Monitor. La regla ('deuda_publica_bruta','*') de la 043
-- sigue en pie y no se toca.
DELETE FROM indicadores.preferencia_dato
 WHERE dataset IN ('imf_ara', 'imf_fpp')
    OR indicador IN (
       'gasto_publico_primario', 'intereses_deuda_publica', 'crecimiento_pib_real',
       'tipo_interes_real_deuda', 'reservas_metrica_ara',
       'reservas_meses_importaciones', 'reservas_sobre_m2',
       'reservas_sobre_deuda_corto_plazo')
    OR (indicador, nivel) IN (('gasto_publico', 'pais'),
                              ('ingresos_publicos', 'pais'),
                              ('saldo_primario', 'pais'));

-- Alta en el Gestor: edicion primero, dataset despues (FK).
DELETE FROM indicadores.dataset_version WHERE dataset IN ('imf_ara', 'imf_fpp');
DELETE FROM indicadores.dataset         WHERE codigo  IN ('imf_ara', 'imf_fpp');

DELETE FROM indicadores.indicador
 WHERE codigo IN (
       'gasto_publico_primario', 'intereses_deuda_publica', 'crecimiento_pib_real',
       'tipo_interes_real_deuda', 'reservas_metrica_ara',
       'reservas_meses_importaciones', 'reservas_sobre_m2',
       'reservas_sobre_deuda_corto_plazo');
