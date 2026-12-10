"""Your field data: one GeoPackage drawn in QGIS (see data/README.md).

- talhoes: Polygon, one per field, with `nome` (required, unique) and `uso_esperado` (recommended)
- amostras (optional): Point, labeled land use, for land-use experiments with AlphaEarth embeddings

Check it while drawing: uv run sentinela campo [file.gpkg]   (default: SENTINELA_CAMPO)
"""

import sys
from pathlib import Path

import ee
import geopandas as gpd

from sentinela import config

CAMPO = config.CAMPO
CRS_METRICO = config.CRS_METRICO

CLASSES = {0: "lavoura", 1: "pastagem", 2: "floresta", 3: "urbano", 4: "agua"}
USOS = {"soja+milho", "soja+algodao", "soja", "lavoura", "pivo", "pastagem", "floresta", "outro"}
# (lon_min, lat_min, lon_max, lat_max): the reference region box (SENTINELA_REGIAO)
REGIAO = config.REGIAO
AREA_MIN_HA, AREA_MAX_HA = 10, 500


def ler(camada: str, caminho: str | Path = CAMPO) -> gpd.GeoDataFrame:
    """Read a layer reprojected to EPSG:4326 (draw in any CRS in QGIS)."""
    return gpd.read_file(caminho, layer=camada).to_crs(4326)


def talhao(nome: str, caminho: str | Path = CAMPO) -> ee.Geometry:
    gdf = ler("talhoes", caminho)
    linha = gdf[gdf["nome"] == nome]
    if linha.empty:
        raise KeyError(f"talhão {nome!r} não encontrado; existem: {sorted(gdf['nome'])}")
    return ee.Geometry(linha.geometry.iloc[0].__geo_interface__)


def amostras_ee(caminho: str | Path = CAMPO) -> ee.FeatureCollection:
    gdf = ler("amostras", caminho)[["classe", "geometry"]]
    return ee.FeatureCollection(gdf.__geo_interface__)


def _dentro_da_regiao(gdf: gpd.GeoDataFrame) -> gpd.GeoSeries:
    x0, y0, x1, y1 = REGIAO
    p = gdf.geometry.representative_point()
    return p.x.between(x0, x1) & p.y.between(y0, y1)


def validar(caminho: str | Path = CAMPO) -> list[tuple[str, str]]:
    """[(level, message)], level = ERRO (the bot can't use it) / AVISO (worth a look) / OK. Messages in Portuguese."""
    caminho = Path(caminho)
    if not caminho.exists():
        return [("ERRO", f"{caminho} não encontrado")]
    camadas = set(gpd.list_layers(caminho)["name"])
    if "talhoes" not in camadas:
        return [("ERRO", f"{caminho.name}: falta a camada de polígonos 'talhoes' (veja data/README.md)")]
    msgs = _validar_talhoes(gpd.read_file(caminho, layer="talhoes"))
    if "amostras" in camadas:
        msgs += _validar_amostras(gpd.read_file(caminho, layer="amostras"))
    return msgs


def _validar_talhoes(gdf: gpd.GeoDataFrame) -> list[tuple[str, str]]:
    if "nome" not in gdf.columns:
        return [("ERRO", "talhoes: falta o campo de texto 'nome'")]
    msgs = []
    if not gdf.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        msgs.append(("ERRO", "talhoes: toda feição precisa ser um polígono"))
    if (~gdf.is_valid).any():
        invalidos = list(gdf.loc[~gdf.is_valid, "nome"])
        msgs.append(
            ("ERRO", f"talhoes: geometria inválida em {invalidos} (no QGIS: Vetor → Geometria → Corrigir geometrias)")
        )
    if gdf["nome"].isna().any() or gdf["nome"].duplicated().any():
        msgs.append(("ERRO", "talhoes: 'nome' precisa estar preenchido e ser único"))
    if "uso_esperado" not in gdf.columns:
        msgs.append(("AVISO", "talhoes: sem o campo 'uso_esperado', o bot não sabe o que cada talhão deveria ter"))
    else:
        ruins = sorted(set(gdf["uso_esperado"].dropna()) - USOS)
        if ruins:
            msgs.append(("AVISO", f"talhoes: uso_esperado desconhecido {ruins}; use um destes: {sorted(USOS)}"))
    ha = gdf.to_crs(CRS_METRICO).area / 10_000
    for nome, area in zip(gdf["nome"], ha, strict=True):
        if area < AREA_MIN_HA:
            msgs.append(("AVISO", f"talhão {nome}: {area:.1f} ha, pequeno (os pixels da borda pesam muito)"))
        elif area > AREA_MAX_HA:
            msgs.append(
                ("AVISO", f"talhão {nome}: {area:.0f} ha, parece uma fazenda inteira; desenhe um talhão por polígono")
            )
    fora = gdf.loc[~_dentro_da_regiao(gdf.to_crs(4326)), "nome"]
    if len(fora):
        msgs.append(("AVISO", f"talhoes fora da região de referência (confira SENTINELA_REGIAO no .env): {list(fora)}"))
    msgs.append(("OK", f"talhoes: {len(gdf)} talhões, {ha.sum():.0f} ha no total"))
    return msgs


def _validar_amostras(gdf: gpd.GeoDataFrame) -> list[tuple[str, str]]:
    if "classe" not in gdf.columns:
        return [("ERRO", "amostras: falta o campo inteiro 'classe'")]
    msgs = []
    if not gdf.geom_type.isin(["Point"]).all():
        msgs.append(("ERRO", "amostras: toda feição precisa ser um ponto simples (não polígono nem multiponto)"))
    ruins = sorted(set(gdf["classe"].dropna()) - set(CLASSES))
    if ruins or gdf["classe"].isna().any():
        msgs.append(("ERRO", f"amostras: 'classe' precisa ser um de {CLASSES}; achei {ruins or 'valores vazios'}"))
    fora = int((~_dentro_da_regiao(gdf.to_crs(4326))).sum())
    if fora:
        msgs.append(("AVISO", f"amostras: {fora} ponto(s) fora da região de referência {REGIAO}"))
    m = gdf.to_crs(CRS_METRICO)
    perto = m.sjoin_nearest(m, distance_col="d", exclusive=True)
    juntos = int((perto["d"] < 100).sum() // 2)
    if juntos:
        msgs.append(("AVISO", f"amostras: {juntos} par(es) a menos de 100 m (acrescentam pouco; espalhe os pontos)"))
    contagem = gdf["classe"].value_counts()
    resumo = ", ".join(f"{nome} {int(contagem.get(k, 0))}" for k, nome in CLASSES.items())
    msgs.append(("OK", f"amostras: {len(gdf)} pontos ({resumo})"))
    return msgs


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    msgs = validar(argv[0] if argv else CAMPO)
    for nivel, msg in msgs:
        print(f"{nivel:5} {msg}")
    return 1 if any(nivel == "ERRO" for nivel, _ in msgs) else 0


if __name__ == "__main__":
    sys.exit(main())
