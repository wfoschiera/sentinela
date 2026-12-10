"""XYZ tile URLs of the same Sentinel-2 imagery the model sees, to use as basemaps in QGIS.

uv run sentinela mapa-base
QGIS: Browser → XYZ Tiles → New Connection → paste the URL. Map IDs expire after a while: rerun to refresh.
"""

import ee

import sentinela
from sentinela import campo, sentinel2

COMPOSICOES = {
    # dry season: fields are straw/bare after the second crop, pasture is dull green, forest stays green
    "S2 2025 seca cor verdadeira": ("2025-06-01", "2025-09-01", ["B4", "B3", "B2"]),
    "S2 2025 seca falsa cor (NIR-R-G)": ("2025-06-01", "2025-09-01", ["B8", "B4", "B3"]),
    # rainy season: soy at peak is bright red in false color; expect cloud holes
    "S2 2024/25 chuva falsa cor (NIR-R-G)": ("2024-12-01", "2025-02-28", ["B8", "B4", "B3"]),
}


def urls() -> dict[str, str]:
    x0, y0, x1, y1 = campo.REGIAO
    regiao = ee.Geometry.Rectangle([x0 - 0.2, y0 - 0.2, x1 + 0.2, y1 + 0.2])
    saida = {}
    for nome, (inicio, fim, bandas) in COMPOSICOES.items():
        mediana = sentinel2.colecao(regiao, inicio, fim).median()
        vis = {"bands": bandas, "min": 0, "max": 0.3 if bandas[0] == "B4" else 0.45, "gamma": 1.3}
        saida[nome] = mediana.getMapId(vis)["tile_fetcher"].url_format
    return saida


def main():
    sentinela.iniciar()
    for nome, url in urls().items():
        print(f"{nome}\n  {url}\n")


if __name__ == "__main__":
    main()
