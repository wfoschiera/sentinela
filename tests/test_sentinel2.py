from sentinela.sentinel2 import para_dataframe

DIA = 86_400_000


def test_merges_same_day_scenes_weighted_by_valid_pixels():
    bruto = {"total": 100, "linhas": [[0, 0.8, 60], [3600_000, 0.2, 20], [DIA, 0.5, 10]]}
    df = para_dataframe(bruto)
    assert len(df) == 2
    assert df.iloc[0]["valor"] == 0.65  # (0.8*60 + 0.2*20) / 80
    assert df.iloc[0]["frac_validos"] == 0.8


def test_filters_by_minimum_valid_fraction():
    bruto = {"total": 100, "linhas": [[0, 0.8, 90], [DIA, 0.5, 10]]}
    assert len(para_dataframe(bruto, frac_minima=0.5)) == 1


def test_empty_series():
    assert para_dataframe({"total": 100, "linhas": []}).empty
