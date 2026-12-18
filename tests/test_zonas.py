from etl.transform import kargatu_sentsore_katalogoa
from sentsoreak.sentsoren_ubikazioa import estimar_zona


def test_zonas_conocidas():
    assert estimar_zona(-1415, 521) == "Antigua / Ibaeta"      # Pio Baroja
    assert estimar_zona(948, 366) == "Gros / Egia"             # Egia Kalea
    assert estimar_zona(143, 532) == "Amara / Loiolako Erriberak"


def test_el_catalogo_coincide_con_la_funcion():
    catalogo = kargatu_sentsore_katalogoa()
    for s in catalogo["trafikoa"] + catalogo["oinezkoak"]:
        assert s["barrio"] == estimar_zona(s["x"], s["z"]), s["id"]
