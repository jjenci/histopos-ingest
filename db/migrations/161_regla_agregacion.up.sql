-- 161 · Regla de agregación y tipo de magnitud como dato del catálogo (fase 1, I1).
--
-- POR QUÉ. Cómo se combina un indicador entre ubicaciones (sumar, promediar ponderado por
-- otra medida o no combinar) vive hoy en tablas de la app (`INDICADOR_AGG`, `PCT_PIB`,
-- `PESO_DE_NORMALIZACION`, `AGG_POR_EXPRESION`, el prefijo de precios y un «suma» por
-- defecto en web/lib/core/indicadores.ts). Un indicador nuevo dado de alta en /admin no
-- tiene regla y cae a «suma», que con una tasa da una cifra falsa sin aviso. Aquí solo va
-- la ESTRUCTURA, aditiva y anulable: los valores llegan en la 162 y el NOT NULL en la 164.
--
-- EL MODELO. Dos metadatos independientes:
--   magnitud     extensiva | intensiva | indice   (qué es el número)
--   agregacion   suma | media_ponderada | no_agregable   (cómo se combina)
-- y, si la regla es media ponderada, su peso:
--   peso_indicador    la medida por la que se pondera (otro indicador)
--   peso_dimensiones  la expresión de esa medida ({"normalizacion":"total"}, …)
--   peso_hereda       ejes de la expresión PEDIDA que se copian a la del peso
--                     (un % del PIB trimestral se pondera por el PIB del mismo trimestre:
--                     peso_hereda = {frecuencia})
--
-- TRES NIVELES (precedencia en la app, de más a menos específico):
--   1. por expresión   tabla `regla_agregacion_expresion`: primera regla, por `orden`,
--                      cuyo `cuando` está contenido en las dimensiones pedidas
--   2. por valor de eje columnas en `dimension_valor` (NULL = el valor no implica regla);
--                      `no_agregable` en un eje pedido veta (moneda=LCU)
--   3. por indicador   columnas en `indicador`
-- Un código sin regla no se agrega (nunca suma). La magnitud sigue la misma cascada sin el
-- nivel por expresión.
--
-- LAS RESTRICCIONES pasan con todo NULL (el estado de cada fila tras esta migración):
--   * valores cerrados de `magnitud` y `agregacion`;
--   * hay peso si y solo si la regla es media ponderada; sin ella, peso_dimensiones y
--     peso_hereda vacíos (un peso suelto, sin regla, también se rechaza);
--   * media ponderada ⇒ intensiva; índice ⇒ no agregable.
-- Lo que un CHECK no puede mirar (el vocabulario) lo miran triggers, como en la 084 y la 097:
-- `peso_dimensiones` y `cuando` contra `dimension_valor` con `validar_expresion`, que
-- factoriza la validación de la `expresion_defecto` de la 097 (su trigger sigue igual, con
-- los mismos mensajes), y `peso_hereda` ⊆ `dimension.clave`.
--
-- No lee datos de la ingesta: pasa sobre el baseline vacío (db/baseline/README.md).

-- ── 1. Validación de una expresión, factorizada de la 097 ───────────────────────────
-- Una expresión es un objeto jsonb eje → valor; un valor `null` = el eje tiene que estar
-- AUSENTE (basta con que el eje exista). `contexto` completa el mensaje de error.
CREATE FUNCTION indicadores.validar_expresion(expresion jsonb, contexto text) RETURNS void
LANGUAGE plpgsql STABLE AS $fn$
DECLARE k text; v text;
BEGIN
    IF jsonb_typeof(expresion) <> 'object' THEN
        RAISE EXCEPTION '% debe ser un objeto jsonb', contexto;
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each_text(expresion) LOOP
        IF v IS NULL THEN
            PERFORM 1 FROM indicadores.dimension d WHERE d.clave = k;
        ELSE
            PERFORM 1 FROM indicadores.dimension_valor dv
              WHERE dv.dimension = k AND dv.valor = v;
        END IF;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'dimension desconocida %=% en %', k, v, contexto;
        END IF;
    END LOOP;
END $fn$;

COMMENT ON FUNCTION indicadores.validar_expresion(jsonb, text) IS
    'Valida una expresión (objeto eje → valor; null = eje ausente) contra el vocabulario de '
    'dimension/dimension_valor (161). La usan los triggers de expresion_defecto (097), '
    'peso_dimensiones y regla_agregacion_expresion.cuando.';

-- La 097, ahora sobre la función común. Mismo comportamiento y mismos mensajes: el
-- chequeo de tipo se queda aquí porque su texto nombra la columna.
CREATE OR REPLACE FUNCTION indicadores.validar_expresion_defecto() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    IF jsonb_typeof(NEW.expresion_defecto) <> 'object' THEN
        RAISE EXCEPTION 'indicador.expresion_defecto debe ser un objeto jsonb (indicador %)',
              NEW.codigo;
    END IF;
    PERFORM indicadores.validar_expresion(NEW.expresion_defecto,
                                          'la expresion por defecto de ' || NEW.codigo);
    RETURN NEW;
END $fn$;

-- ── 2. Regla por indicador ──────────────────────────────────────────────────────────
ALTER TABLE indicadores.indicador
    ADD COLUMN magnitud         text,
    ADD COLUMN agregacion       text,
    ADD COLUMN peso_indicador   text REFERENCES indicadores.indicador(codigo) ON UPDATE CASCADE,
    ADD COLUMN peso_dimensiones jsonb  NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN peso_hereda      text[] NOT NULL DEFAULT '{}',
    ADD CONSTRAINT indicador_magnitud_check
        CHECK (magnitud IN ('extensiva', 'intensiva', 'indice')),
    ADD CONSTRAINT indicador_agregacion_check
        CHECK (agregacion IN ('suma', 'media_ponderada', 'no_agregable')),
    ADD CONSTRAINT indicador_peso_check
        CHECK ((agregacion IS NOT DISTINCT FROM 'media_ponderada') = (peso_indicador IS NOT NULL)),
    ADD CONSTRAINT indicador_peso_vacio_check
        CHECK (agregacion IS NOT DISTINCT FROM 'media_ponderada'
               OR (peso_dimensiones = '{}'::jsonb AND peso_hereda = '{}')),
    ADD CONSTRAINT indicador_peso_dimensiones_check
        CHECK (jsonb_typeof(peso_dimensiones) = 'object'),
    ADD CONSTRAINT indicador_peso_propio_check
        CHECK (peso_indicador <> codigo),
    ADD CONSTRAINT indicador_media_ponderada_intensiva_check
        CHECK (agregacion <> 'media_ponderada' OR magnitud = 'intensiva'),
    ADD CONSTRAINT indicador_indice_no_agregable_check
        CHECK (magnitud <> 'indice' OR agregacion = 'no_agregable');

COMMENT ON COLUMN indicadores.indicador.magnitud IS
    'Tipo de magnitud (161): extensiva (se suma: personas, euros), intensiva (tasa, ratio, '
    'per cápita) o indice (adimensional, sin agregado). NULL hasta la 162; NOT NULL desde la 164.';
COMMENT ON COLUMN indicadores.indicador.agregacion IS
    'Regla de agregación entre ubicaciones (161): suma, media_ponderada (por peso_indicador) o '
    'no_agregable. Las reglas de dimension_valor y regla_agregacion_expresion mandan sobre esta.';
COMMENT ON COLUMN indicadores.indicador.peso_indicador IS
    'Con media_ponderada, la medida por la que se pondera (161).';
COMMENT ON COLUMN indicadores.indicador.peso_dimensiones IS
    'Con media_ponderada, la expresión del peso (161); validada contra dimension_valor.';
COMMENT ON COLUMN indicadores.indicador.peso_hereda IS
    'Con media_ponderada, ejes de la expresión pedida que se copian a la del peso (161).';

-- ── 3. Regla por valor de eje ───────────────────────────────────────────────────────
-- NULL = el valor no implica regla (la decide el indicador). Lo mismo para la magnitud.
ALTER TABLE indicadores.dimension_valor
    ADD COLUMN magnitud         text,
    ADD COLUMN agregacion       text,
    ADD COLUMN peso_indicador   text REFERENCES indicadores.indicador(codigo) ON UPDATE CASCADE,
    ADD COLUMN peso_dimensiones jsonb  NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN peso_hereda      text[] NOT NULL DEFAULT '{}',
    ADD CONSTRAINT dimension_valor_magnitud_check
        CHECK (magnitud IN ('extensiva', 'intensiva', 'indice')),
    ADD CONSTRAINT dimension_valor_agregacion_check
        CHECK (agregacion IN ('suma', 'media_ponderada', 'no_agregable')),
    ADD CONSTRAINT dimension_valor_peso_check
        CHECK ((agregacion IS NOT DISTINCT FROM 'media_ponderada') = (peso_indicador IS NOT NULL)),
    ADD CONSTRAINT dimension_valor_peso_vacio_check
        CHECK (agregacion IS NOT DISTINCT FROM 'media_ponderada'
               OR (peso_dimensiones = '{}'::jsonb AND peso_hereda = '{}')),
    ADD CONSTRAINT dimension_valor_peso_dimensiones_check
        CHECK (jsonb_typeof(peso_dimensiones) = 'object'),
    ADD CONSTRAINT dimension_valor_media_ponderada_intensiva_check
        CHECK (agregacion <> 'media_ponderada' OR magnitud = 'intensiva'),
    ADD CONSTRAINT dimension_valor_indice_no_agregable_check
        CHECK (magnitud <> 'indice' OR agregacion = 'no_agregable');

COMMENT ON COLUMN indicadores.dimension_valor.agregacion IS
    'Regla que implica este valor de eje en cualquier indicador (161): normalizacion=per_capita '
    '⇒ media ponderada por población; moneda=LCU ⇒ no_agregable (veto). NULL = no implica regla.';
COMMENT ON COLUMN indicadores.dimension_valor.magnitud IS
    'Tipo de magnitud que implica este valor de eje (161). NULL = no lo implica.';

-- ── 4. Regla por expresión ──────────────────────────────────────────────────────────
-- Las excepciones que ningún eje genérico expresa (el PIB per cápita de Maddison
-- ponderado por la población histórica, la pobreza a líneas nacionales…). Se aplica la
-- primera por `orden` cuyo `cuando` esté contenido en las dimensiones pedidas.
CREATE TABLE indicadores.regla_agregacion_expresion (
    indicador        text NOT NULL
                     REFERENCES indicadores.indicador(codigo) ON UPDATE CASCADE ON DELETE CASCADE,
    cuando           jsonb NOT NULL,
    orden            smallint NOT NULL,
    agregacion       text NOT NULL,
    peso_indicador   text REFERENCES indicadores.indicador(codigo) ON UPDATE CASCADE,
    peso_dimensiones jsonb  NOT NULL DEFAULT '{}'::jsonb,
    peso_hereda      text[] NOT NULL DEFAULT '{}',
    PRIMARY KEY (indicador, cuando),
    -- La primera que casa gana: dos reglas del mismo indicador no comparten orden.
    CONSTRAINT regla_agregacion_expresion_orden_key UNIQUE (indicador, orden),
    -- `cuando` es un subconjunto de la expresión pedida: ni vacío (sería la regla del
    -- indicador) ni con `null` (la contención no sabe de ejes ausentes).
    CONSTRAINT regla_agregacion_expresion_cuando_check
        CHECK (jsonb_typeof(cuando) = 'object' AND cuando <> '{}'::jsonb
               AND NOT jsonb_path_exists(cuando, '$.* ? (@ == null)')),
    CONSTRAINT regla_agregacion_expresion_agregacion_check
        CHECK (agregacion IN ('suma', 'media_ponderada', 'no_agregable')),
    CONSTRAINT regla_agregacion_expresion_peso_check
        CHECK ((agregacion = 'media_ponderada') = (peso_indicador IS NOT NULL)),
    CONSTRAINT regla_agregacion_expresion_peso_vacio_check
        CHECK (agregacion = 'media_ponderada'
               OR (peso_dimensiones = '{}'::jsonb AND peso_hereda = '{}')),
    CONSTRAINT regla_agregacion_expresion_peso_dimensiones_check
        CHECK (jsonb_typeof(peso_dimensiones) = 'object'),
    -- Como en `indicador`: una medida no se pondera por sí misma.
    CONSTRAINT regla_agregacion_expresion_peso_propio_check
        CHECK (peso_indicador IS DISTINCT FROM indicador)
);

COMMENT ON TABLE indicadores.regla_agregacion_expresion IS
    'Regla de agregación de un indicador en una expresión concreta (161). Manda sobre la del '
    'eje y la del indicador; gana la primera por orden cuyo cuando esté contenido en la '
    'expresión pedida.';

-- ── 5. Vocabulario de la regla ──────────────────────────────────────────────────────
CREATE FUNCTION indicadores.validar_regla_agregacion() RETURNS trigger
LANGUAGE plpgsql AS $fn$
DECLARE fila jsonb := to_jsonb(NEW); quien text; eje text;
BEGIN
    quien := CASE TG_TABLE_NAME
        WHEN 'indicador'       THEN 'indicador ' || (fila ->> 'codigo')
        WHEN 'dimension_valor' THEN 'valor ' || (fila ->> 'dimension') || '=' || (fila ->> 'valor')
        ELSE 'regla de ' || (fila ->> 'indicador') || ', orden ' || (fila ->> 'orden')
    END;
    IF TG_TABLE_NAME = 'regla_agregacion_expresion' THEN
        PERFORM indicadores.validar_expresion(fila -> 'cuando', 'el cuando (' || quien || ')');
    END IF;
    PERFORM indicadores.validar_expresion(fila -> 'peso_dimensiones',
                                          'el peso_dimensiones (' || quien || ')');
    SELECT h INTO eje
      FROM unnest(NEW.peso_hereda) AS h
     WHERE h IS NULL OR NOT EXISTS (SELECT 1 FROM indicadores.dimension d WHERE d.clave = h)
     LIMIT 1;
    IF FOUND THEN
        RAISE EXCEPTION 'eje desconocido % en el peso_hereda (%)', coalesce(eje, 'NULL'), quien;
    END IF;
    RETURN NEW;
END $fn$;

CREATE TRIGGER trg_indicador_regla_agregacion
    BEFORE INSERT OR UPDATE OF peso_dimensiones, peso_hereda ON indicadores.indicador
    FOR EACH ROW EXECUTE FUNCTION indicadores.validar_regla_agregacion();
CREATE TRIGGER trg_dimension_valor_regla_agregacion
    BEFORE INSERT OR UPDATE OF peso_dimensiones, peso_hereda ON indicadores.dimension_valor
    FOR EACH ROW EXECUTE FUNCTION indicadores.validar_regla_agregacion();
CREATE TRIGGER trg_regla_agregacion_expresion
    BEFORE INSERT OR UPDATE ON indicadores.regla_agregacion_expresion
    FOR EACH ROW EXECUTE FUNCTION indicadores.validar_regla_agregacion();

-- ── 6. Permisos de la web (148) ─────────────────────────────────────────────────────
-- Las DEFAULT PRIVILEGES de la 148 valen solo si migra el mismo rol: mejor explícito.
-- /admin escribirá la regla del indicador (paso A5); las otras dos tablas solo se leen.
GRANT SELECT ON indicadores.regla_agregacion_expresion TO app_web;
GRANT INSERT (magnitud, agregacion, peso_indicador, peso_dimensiones, peso_hereda)
    ON indicadores.indicador TO app_web;
GRANT UPDATE (magnitud, agregacion, peso_indicador, peso_dimensiones, peso_hereda)
    ON indicadores.indicador TO app_web;
