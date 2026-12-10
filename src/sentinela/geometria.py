"""Field geometry input: GeoJSON, KML/KMZ, GeoPackage, or point + radius."""

import io
import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import ee


def carregar_geojson(caminho: str | Path) -> dict:
    """Return the GeoJSON geometry dict of a file (Feature, FeatureCollection or bare geometry).

    A FeatureCollection must hold exactly one field: one file per field keeps things simple.
    """
    dado = json.loads(Path(caminho).read_text())
    tipo = dado.get("type")
    if tipo == "FeatureCollection":
        feicoes = dado["features"]
        if len(feicoes) != 1:
            raise ValueError(f"{caminho}: expected 1 feature, found {len(feicoes)}")
        return feicoes[0]["geometry"]
    if tipo == "Feature":
        return dado["geometry"]
    if tipo in ("Polygon", "MultiPolygon"):
        return dado
    raise ValueError(f"{caminho}: unsupported GeoJSON type {tipo!r}")


def de_geojson(caminho: str | Path) -> ee.Geometry:
    return ee.Geometry(carregar_geojson(caminho))


def de_ponto(lon: float, lat: float, raio_m: float = 100) -> ee.Geometry:
    return ee.Geometry.Point([lon, lat]).buffer(raio_m)


# --- KML / KMZ (Google Earth, files sent on Telegram) and a single reader for every format ---

KML_NS = "{http://www.opengis.net/kml/2.2}"


def _anel(elem) -> list[list[float]]:
    texto = elem.find(f".//{KML_NS}coordinates").text
    pontos = [[float(v) for v in tripla.split(",")[:2]] for tripla in texto.split()]
    if pontos[0] != pontos[-1]:
        pontos.append(pontos[0])
    return pontos


def _poligono_kml(pol) -> list[list[list[float]]]:
    externo = _anel(pol.find(f"{KML_NS}outerBoundaryIs"))
    internos = [_anel(b) for b in pol.findall(f"{KML_NS}innerBoundaryIs")]
    return [externo, *internos]


def carregar_kml(dado: bytes) -> list[tuple[str, dict]]:
    """[(name, GeoJSON geometry)] for every Placemark with a polygon. Accepts KML or KMZ bytes."""
    if dado[:2] == b"PK":  # KMZ = zip with a .kml inside
        with zipfile.ZipFile(io.BytesIO(dado)) as z:
            dado = z.read(next(n for n in z.namelist() if n.lower().endswith(".kml")))
    raiz = ET.fromstring(dado)
    saida = []
    for i, pm in enumerate(raiz.iter(f"{KML_NS}Placemark")):
        poligonos = [_poligono_kml(p) for p in pm.iter(f"{KML_NS}Polygon")]
        if not poligonos:
            continue
        nome = (pm.findtext(f"{KML_NS}name") or f"talhao-{i + 1}").strip()
        geom = (
            {"type": "Polygon", "coordinates": poligonos[0]}
            if len(poligonos) == 1
            else {"type": "MultiPolygon", "coordinates": poligonos}
        )
        saida.append((nome, geom))
    return saida


def carregar_arquivo(caminho: str | Path) -> list[tuple[str, dict]]:
    """Any field file → [(name, GeoJSON geometry in EPSG:4326)]: .geojson/.json, .kml, .kmz, .gpkg."""
    caminho = Path(caminho)
    sufixo = caminho.suffix.lower()
    if sufixo in (".kml", ".kmz"):
        return carregar_kml(caminho.read_bytes())
    if sufixo in (".geojson", ".json"):
        return [(caminho.stem, carregar_geojson(caminho))]
    if sufixo == ".gpkg":
        import geopandas as gpd

        camadas = gpd.list_layers(caminho)
        camada = "talhoes" if "talhoes" in set(camadas["name"]) else camadas["name"].iloc[0]
        gdf = gpd.read_file(caminho, layer=camada).to_crs(4326)
        gdf = gdf[gdf.geom_type.isin(["Polygon", "MultiPolygon"])]
        nomes = gdf["nome"] if "nome" in gdf.columns else [f"talhao-{i + 1}" for i in range(len(gdf))]
        return [(str(n), g.__geo_interface__) for n, g in zip(nomes, gdf.geometry)]
    raise ValueError(f"unsupported file type {sufixo!r}: use GeoJSON, KML, KMZ or GeoPackage")
