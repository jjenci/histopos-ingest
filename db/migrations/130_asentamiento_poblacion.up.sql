-- Población de un asentamiento por año (130).
--
-- POR QUE. `geo.asentamiento.poblacion_ref` es UNA cifra: la última que da la fuente.
-- El mapa por puntos la pintaba igual en 1950 que en 2020. Wikidata da varias cifras
-- fechadas por lugar (P1082 con P585: los censos de Madrid desde 1842) y la ingesta ya
-- las descargaba, pero se quedaba con la más reciente.
--
-- QUE HACE. `geo.asentamiento_poblacion`: una cifra por lugar, año y fuente. La API
-- toma la del año más reciente que no pase del año del mapa; sin serie, sigue con
-- `poblacion_ref`. `poblacion_ref` no cambia: decide a qué zoom aparece el punto, y eso
-- no se mueve con el año.
--
-- La rellena `ingest-asentamientos --fuente wikidata` (relanzarla tras aplicar esto).
-- Una fusión de asentamientos pasa la serie de la absorbida a la superviviente.

CREATE TABLE IF NOT EXISTS geo.asentamiento_poblacion (
    entidad_id  bigint   NOT NULL REFERENCES geo.entidad(id) ON DELETE CASCADE,
    anyo        smallint NOT NULL,
    valor       integer  NOT NULL CONSTRAINT asentamiento_poblacion_valor_check CHECK (valor >= 0),
    fuente_id   text     NOT NULL,
    -- (entidad_id, anyo) primero: es el índice de «la última cifra hasta tal año».
    PRIMARY KEY (entidad_id, anyo, fuente_id)
);

COMMENT ON TABLE geo.asentamiento_poblacion IS
    'Serie de población de un asentamiento: una cifra por año y fuente (130).';
