"""Magnitud VIGENTE de cada provincia en el Congreso: la de las generales de 2023
(RD 400/2023 de convocatoria; Valencia 16 y Badajoz 5, que en 2019 eran 15 y 6).

Solo alimenta `geo.provincia.escanos_congreso` (el reparto de hoy). NO sirve para una
elección pasada: la magnitud la fija el Real Decreto de cada convocatoria (art. 162
LOREG) y cambia (Madrid 34 en 1996, 37 desde 2019; Asturias 9 → 7). La de cada
elección sale del fichero 07 del MIR y se guarda en `elections.escanos_circunscripcion`
(ver `congreso_es`); `tests/test_congreso_es.py` comprueba que esta tabla es la del 07
de 2023. Al convocar unas generales con otro reparto, hay que actualizarla.

Total: 350 escaños (348 de provincias + 1 Ceuta + 1 Melilla). Códigos INE de provincia.
"""

ESCANOS_CONGRESO_POR_PROVINCIA: dict[str, int] = {
    "01": 4,   # Álava
    "02": 4,   # Albacete
    "03": 12,  # Alicante
    "04": 6,   # Almería
    "05": 3,   # Ávila
    "06": 5,   # Badajoz
    "07": 8,   # Baleares
    "08": 32,  # Barcelona
    "09": 4,   # Burgos
    "10": 4,   # Cáceres
    "11": 9,   # Cádiz
    "12": 5,   # Castellón
    "13": 5,   # Ciudad Real
    "14": 6,   # Córdoba
    "15": 8,   # A Coruña
    "16": 3,   # Cuenca
    "17": 6,   # Girona
    "18": 7,   # Granada
    "19": 3,   # Guadalajara
    "20": 6,   # Gipuzkoa
    "21": 5,   # Huelva
    "22": 3,   # Huesca
    "23": 5,   # Jaén
    "24": 4,   # León
    "25": 4,   # Lleida
    "26": 4,   # La Rioja
    "27": 4,   # Lugo
    "28": 37,  # Madrid
    "29": 11,  # Málaga
    "30": 10,  # Murcia
    "31": 5,   # Navarra
    "32": 4,   # Ourense
    "33": 7,   # Asturias
    "34": 3,   # Palencia
    "35": 8,   # Las Palmas
    "36": 7,   # Pontevedra
    "37": 4,   # Salamanca
    "38": 7,   # Sta. Cruz Tenerife
    "39": 5,   # Cantabria
    "40": 3,   # Segovia
    "41": 12,  # Sevilla
    "42": 2,   # Soria
    "43": 6,   # Tarragona
    "44": 3,   # Teruel
    "45": 6,   # Toledo
    "46": 16,  # Valencia
    "47": 5,   # Valladolid
    "48": 8,   # Bizkaia
    "49": 3,   # Zamora
    "50": 7,   # Zaragoza
    "51": 1,   # Ceuta
    "52": 1,   # Melilla
}

TOTAL_ESCANOS_CONGRESO = 350

assert sum(ESCANOS_CONGRESO_POR_PROVINCIA.values()) == TOTAL_ESCANOS_CONGRESO, (
    "La tabla de escaños no suma 350. Verifica contra el archivo 08 del MIR "
    "(elections.resultado_provincia.escanos a nivel total provincial)."
)
