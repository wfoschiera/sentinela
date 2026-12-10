"""The satellite draws the fields: candidate fields inside a farm boundary, for you to review in QGIS.

1. Annual-crop mask from the season curve: NDVI p90 in Nov 15–Feb 1 ≥ 0.78 (soy peak) and p10 in Jul–Sep ≤ 0.35
   (bare soil/straw). Calibrated on the hand-drawn example fields: 14/14 fields and 32/32 points right; pasture
   peaks stay ≤ 0.73.
2. Erode 1 pixel to break thin links across roads, then group pixels by AlphaEarth embedding (k-means): fields with
   different management fall into different groups.
3. Vectorize each contiguous patch, close (+15/−15 m), shrink 20 m inside, fill holes < 3 ha, keep ≥ 15 ha.
Known limit: neighboring fields with the same crop and sowing date merge; split them by hand.

The boundary can be any polygon file: drawn by hand in QGIS, a KML from Google Earth, or a CAR boundary downloaded
from SICAR (see data/README.md). One polygon per farm, named by its `nome` attribute (or "Fazenda N").

uv run sentinela delinear contorno.gpkg [--saida data/minhas/fazendas.gpkg] [--ano 2025]
"""

import argparse
import sys
from pathlib import Path

import ee
import geopandas as gpd
import pandas as pd
from shapely.geometry import MultiPolygon, Polygon, shape

from sentinela import config, sentinel2

CRS_METRICO = config.CRS_METRICO
PICO_MIN, SECO_MAX = 0.78, 0.35
EMBEDDING = "GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL"


def mascara_lavoura(geom: ee.Geometry, ano_safra: int = 2025) -> ee.Image:
    def nd(a, b, p):
        return sentinel2.colecao(geom, a, b).map(sentinel2.ndvi).reduce(ee.Reducer.percentile([p]))

    pico = nd(f"{ano_safra}-11-15", f"{ano_safra + 1}-02-01", 90)
    seco = nd(f"{ano_safra}-07-01", f"{ano_safra}-10-01", 10)
    return pico.gte(PICO_MIN).And(seco.lte(SECO_MAX)).clip(geom)


def _sem_buracos(g, min_m2=30_000):
    def limpar(p: Polygon):
        return Polygon(p.exterior, [r for r in p.interiors if Polygon(r).area >= min_m2])

    if isinstance(g, Polygon):
        return limpar(g)
    if isinstance(g, MultiPolygon):
        return MultiPolygon([limpar(p) for p in g.geoms])
    return g


def delinear(fazenda_geom: dict, grupos: int = 6, ano_embedding: int = 2025) -> gpd.GeoDataFrame:
    G = ee.Geometry(fazenda_geom)
    lav = mascara_lavoura(G, ano_embedding).focalMin(radius=15, units="meters").selfMask()
    emb = (
        ee.ImageCollection(EMBEDDING)
        .filterDate(f"{ano_embedding}-01-01", f"{ano_embedding + 1}-01-01")
        .filterBounds(G)
        .mosaic()
    )
    amostra = emb.updateMask(lav).sample(region=G, scale=10, numPixels=4000, seed=1)
    rotulos = emb.cluster(ee.Clusterer.wekaKMeans(grupos, seed=1).train(amostra)).updateMask(lav).rename("grupo")
    vet = rotulos.reduceToVectors(
        geometry=G, scale=10, geometryType="polygon", eightConnected=False, labelProperty="grupo", maxPixels=1e9
    )
    v = gpd.GeoDataFrame.from_features(vet.getInfo()["features"], crs=4326).to_crs(CRS_METRICO)
    v["geometry"] = v.buffer(15).buffer(-15).buffer(-20).buffer(0)
    v = v[~v.is_empty].explode(index_parts=False)
    v["geometry"] = v.geometry.map(_sem_buracos).simplify(10)
    v["area_ha"] = (v.area / 1e4).round(1)
    v = v[v["area_ha"] >= 15].copy()
    c = v.geometry.representative_point()
    v["_ordem_y"], v["_ordem_x"] = (-c.y // 1500), c.x  # 1.5 km rows, north first, then west → east
    return (
        v.sort_values(["_ordem_y", "_ordem_x"])
        .drop(columns=["_ordem_y", "_ordem_x", "grupo"], errors="ignore")
        .reset_index(drop=True)
    )


def main():
    import sentinela
    from sentinela import geometria, regiao

    p = argparse.ArgumentParser(
        prog="sentinela delinear", description="Desenha os talhões de lavoura dentro do contorno de cada fazenda."
    )
    p.add_argument("contorno", help="KML, KMZ, GeoJSON ou GeoPackage com um polígono por fazenda")
    p.add_argument(
        "--saida", default=str(config.FAZENDAS), help="GeoPackage de saída (camadas fazendas e talhoes_fazendas)"
    )
    p.add_argument(
        "--ano", type=int, default=2025, help="ano de início da safra usada na máscara e nos embeddings (padrão: 2025)"
    )
    p.add_argument("--grupos", type=int, default=6, help="grupos do k-means (padrão: 6)")
    a = p.parse_args()
    saida = Path(a.saida)
    if saida.exists():
        sys.exit(f"{saida} already exists (it may hold your edits). Delete it or pass --saida.")
    sentinela.iniciar()
    fazendas, talhoes = [], []
    for i, (nome, geom) in enumerate(geometria.carregar_arquivo(a.contorno), 1):
        nome_faz = f"Fazenda {i}" if nome.startswith("talhao-") else nome
        v = delinear(geom, grupos=a.grupos, ano_embedding=a.ano)
        v["nome"] = [f"Talhão {j + 1} - {nome_faz}" for j in range(len(v))]
        v["fazenda"] = nome_faz
        v["uso_esperado"] = "lavoura"
        v["origem"] = "delineado automaticamente"
        v["revisado"] = 0
        talhoes.append(v[["nome", "fazenda", "uso_esperado", "area_ha", "origem", "revisado", "geometry"]])
        forma = shape(geom)
        area = gpd.GeoSeries([forma], crs=4326).to_crs(CRS_METRICO).area.iloc[0] / 1e4
        mun = regiao.municipio_de(forma)
        fazendas.append(
            {
                "nome": nome_faz,
                "area_ha": round(float(area), 1),
                "municipio": mun["nome"] if mun else None,
                "geometry": forma,
            }
        )
        print(f"{nome_faz}: {len(v)} fields, {v['area_ha'].sum():.0f} ha (median {v['area_ha'].median():.0f} ha)")
    saida.parent.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame(fazendas, crs=4326).to_crs(CRS_METRICO).to_file(saida, layer="fazendas", driver="GPKG")
    gpd.GeoDataFrame(pd.concat(talhoes, ignore_index=True), crs=CRS_METRICO).to_file(
        saida, layer="talhoes_fazendas", driver="GPKG"
    )
    print("→", saida)


if __name__ == "__main__":
    main()
