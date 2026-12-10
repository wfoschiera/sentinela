import geopandas as gpd
from shapely.geometry import Point, box

from sentinela.campo import validar


def _salvar(tmp_path, talhoes=None, amostras=None):
    arq = tmp_path / "campo.gpkg"
    if talhoes is not None:
        talhoes.to_file(arq, layer="talhoes")
    if amostras is not None:
        amostras.to_file(arq, layer="amostras")
    return arq


def _niveis(msgs, nivel):
    return [m for n, m in msgs if n == nivel]


def test_good_file_in_utm_has_no_errors(tmp_path):
    # drawn in UTM 21S, like a QGIS project in a metric CRS
    talhoes = gpd.GeoDataFrame(
        {"nome": ["a", "b"], "uso_esperado": ["soja+milho", "pastagem"]},
        geometry=[box(650_000, 8_685_000, 651_000, 8_686_000), box(660_000, 8_685_000, 660_800, 8_685_800)],
        crs="EPSG:31981",
    )
    amostras = gpd.GeoDataFrame(
        {"classe": [0, 1, 2]},
        geometry=[Point(-55.5, -11.9), Point(-55.4, -11.8), Point(-55.3, -11.7)],
        crs="EPSG:4326",
    )
    msgs = validar(_salvar(tmp_path, talhoes, amostras))
    assert _niveis(msgs, "ERRO") == []
    assert any("ha no total" in m for m in _niveis(msgs, "OK"))


def test_flags_bad_class_and_whole_farm(tmp_path):
    talhoes = gpd.GeoDataFrame(
        {"nome": ["fazenda"], "uso_esperado": ["soja"]},
        geometry=[box(650_000, 8_685_000, 654_000, 8_689_000)],  # 1,600 ha
        crs="EPSG:31981",
    )
    amostras = gpd.GeoDataFrame({"classe": [7]}, geometry=[Point(-55.5, -11.9)], crs="EPSG:4326")
    msgs = validar(_salvar(tmp_path, talhoes, amostras))
    assert any("fazenda inteira" in m for m in _niveis(msgs, "AVISO"))
    assert any("classe" in m for m in _niveis(msgs, "ERRO"))


def test_missing_file(tmp_path):
    assert _niveis(validar(tmp_path / "nada.gpkg"), "ERRO")


def test_missing_fields_layer_is_an_error(tmp_path):
    amostras = gpd.GeoDataFrame({"classe": [0]}, geometry=[Point(-55.5, -11.9)], crs="EPSG:4326")
    msgs = validar(_salvar(tmp_path, amostras=amostras))
    assert any("talhoes" in m for m in _niveis(msgs, "ERRO"))


def test_samples_layer_is_optional(tmp_path):
    talhoes = gpd.GeoDataFrame(
        {"nome": ["a"]}, geometry=[box(650_000, 8_685_000, 651_000, 8_686_000)], crs="EPSG:31981"
    )
    msgs = validar(_salvar(tmp_path, talhoes))
    assert _niveis(msgs, "ERRO") == []
    assert any("uso_esperado" in m for m in _niveis(msgs, "AVISO"))
