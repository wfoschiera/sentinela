import json

import pytest

from sentinela.geometria import carregar_geojson

POLIGONO = {"type": "Polygon", "coordinates": [[[-55.5, -11.9], [-55.49, -11.9], [-55.49, -11.89], [-55.5, -11.9]]]}


def test_reads_feature_collection_with_one_field(tmp_path):
    arq = tmp_path / "t.geojson"
    arq.write_text(
        json.dumps(
            {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {}, "geometry": POLIGONO}]}
        )
    )
    assert carregar_geojson(arq) == POLIGONO


def test_rejects_collection_with_many_fields(tmp_path):
    feicao = {"type": "Feature", "properties": {}, "geometry": POLIGONO}
    arq = tmp_path / "t.geojson"
    arq.write_text(json.dumps({"type": "FeatureCollection", "features": [feicao, feicao]}))
    with pytest.raises(ValueError):
        carregar_geojson(arq)


KML = b"""<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document>
  <Placemark><name>Talhao Norte</name><Polygon><outerBoundaryIs><LinearRing><coordinates>
    -55.5,-11.9,0 -55.49,-11.9,0 -55.49,-11.89,0
  </coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>
  <Placemark><name>sede</name><Point><coordinates>-55.5,-11.9,0</coordinates></Point></Placemark>
</Document></kml>"""


def test_kml_reads_polygons_closes_rings_and_skips_points():
    from sentinela.geometria import carregar_kml

    [(nome, geom)] = carregar_kml(KML)
    assert nome == "Talhao Norte"
    assert geom["type"] == "Polygon"
    anel = geom["coordinates"][0]
    assert anel[0] == anel[-1] == [-55.5, -11.9]


def test_kmz_is_unzipped(tmp_path):
    import zipfile

    from sentinela.geometria import carregar_arquivo

    arq = tmp_path / "fazenda.kmz"
    with zipfile.ZipFile(arq, "w") as z:
        z.writestr("doc.kml", KML)
    assert carregar_arquivo(arq)[0][0] == "Talhao Norte"


def test_unknown_format_is_rejected(tmp_path):
    from sentinela.geometria import carregar_arquivo

    with pytest.raises(ValueError):
        carregar_arquivo(tmp_path / "x.shp")
