"""Phenology checked statistically over many synthetic cloud patterns: the clouds decide what is knowable."""

import pandas as pd
import pytest
from sintetico import curva_verdadeira, observacoes

from sentinela.fenologia import fenologia, verificar
from sentinela.suavizacao import Curva, suavizar

SAFRAS = ["2024/25", "2025/26"]
SEMENTES = range(40)


def curva_ideal() -> Curva:
    v = curva_verdadeira()
    return Curva(suave=v, obs=v, lacuna_dias=pd.Series(0.0, index=v.index))


@pytest.fixture(scope="module")
def resultados():
    """(expected cycles, estimated cycles) for every seed × season."""
    esperado = {s: fenologia(curva_ideal(), s) for s in SAFRAS}
    pares = []
    for semente in SEMENTES:
        curva = suavizar(observacoes(semente))
        pares += [(esperado[s], fenologia(curva, s)) for s in SAFRAS]
    return pares


def erros_por_confianca(resultados) -> pd.DataFrame:
    linhas = []
    for esperado, obtido in resultados:
        if [c.posicao for c in obtido] != [c.posicao for c in esperado]:
            continue
        for e, o in zip(esperado, obtido):
            for fase in ("inicio", "pico", "fim"):
                d = getattr(o, fase)
                linhas.append((d.confianca, abs((d.data - getattr(e, fase).data).days)))
    return pd.DataFrame(linhas, columns=["confianca", "erro"])


def test_noiseless_curve_has_soy_then_second_crop():
    for s in SAFRAS:
        assert [c.posicao for c in fenologia(curva_ideal(), s)] == ["primeira safra", "segunda safra"]


def test_high_confidence_dates_are_within_two_weeks(resultados):
    alta = erros_por_confianca(resultados).query("confianca == 'alta'")["erro"]
    assert len(alta) > 100
    assert alta.median() <= 4
    assert alta.quantile(0.9) <= 15


def test_confidence_levels_are_ordered_by_error(resultados):
    mediana = erros_por_confianca(resultados).groupby("confianca")["erro"].median()
    assert mediana["alta"] < mediana["media"] <= mediana["baixa"]


def test_every_wrong_cycle_count_is_flagged(resultados):
    errados = [obtido for esperado, obtido in resultados if len(obtido) != len(esperado)]
    assert all(verificar(o) for o in errados)


def test_cloud_contamination_is_removed_before_smoothing():
    obs = observacoes()
    assert len(suavizar(obs).obs) < len(obs)


def test_lone_point_in_a_cloud_gap_is_kept():
    datas = pd.to_datetime(["2025-01-01", "2025-02-15", "2025-03-30"])
    obs = pd.DataFrame({"valor": [0.85, 0.40, 0.80], "n": 100, "frac_validos": 1.0}, index=datas)
    assert len(suavizar(obs, janela_dias=5).obs) == 3


def test_flat_curve_has_no_cycles_and_warns():
    plana = pd.Series(0.8, index=pd.date_range("2024-08-01", "2025-08-31"))
    ciclos = fenologia(Curva(plana, plana, pd.Series(0.0, index=plana.index)), "2024/25")
    assert ciclos == []
    assert verificar(ciclos)


def test_soy_in_november_is_reported_in_progress():
    v = curva_verdadeira()[:"2025-11-20"]
    ciclos = fenologia(Curva(v, v, pd.Series(0.0, index=v.index)), "2025/26")
    assert len(ciclos) == 1 and ciclos[0].em_andamento
    assert ciclos[0].posicao == "primeira safra"
    assert ciclos[0].para_dict()["pico"] is None
    assert verificar(ciclos) == []


def test_bare_soil_in_september_has_no_cycle():
    v = curva_verdadeira()[:"2025-09-20"]
    assert fenologia(Curva(v, v, pd.Series(0.0, index=v.index)), "2025/26") == []


def _curva(dias, *ciclos, base=0.2):
    """Sum of double logistics: ciclos = (greenup date, senescence date, amplitude)."""
    import numpy as np

    idx = pd.date_range(*dias)
    t = idx.to_numpy().astype("datetime64[D]").astype(float)
    v = np.full(len(idx), base)
    for a, b, amp in ciclos:
        a, b = (np.datetime64(x).astype(float) for x in (a, b))
        v += amp * (1 / (1 + np.exp(-(t - a) / 8)) - 1 / (1 + np.exp(-(t - b) / 8)))
    s = pd.Series(v, index=idx)
    return Curva(s, s, pd.Series(0.0, index=idx))


def test_pasture_long_hump_is_called_pasture_not_merged_crops():
    # greening Oct → Jun with a 0.72 peak, like p1–p3
    curva = _curva(("2025-08-01", "2026-10-10"), ("2025-10-15", "2026-06-20", 0.5), base=0.22)
    avisos = verificar(fenologia(curva, "2025/26"))
    assert len(avisos) == 1 and "pastagem" in avisos[0]
    assert "fundiram" not in avisos[0]


def test_irrigated_pivot_has_three_named_cycles():
    curva = _curva(
        ("2025-08-01", "2026-10-10"),
        ("2025-10-05", "2025-12-15", 0.65),
        ("2026-02-01", "2026-05-01", 0.62),
        ("2026-06-15", "2026-08-10", 0.7),
    )
    ciclos = fenologia(curva, "2025/26")
    assert [c.posicao for c in ciclos] == ["primeira safra", "segunda safra", "terceira safra"]
    assert any("pivô" in a for a in verificar(ciclos))


def test_short_current_season_still_shows_crop_in_progress():
    # pivot in October: only ~70 days of the 2026/27 window exist, like pv1
    curva = _curva(("2026-03-01", "2026-10-12"), ("2026-06-15", "2026-08-05", 0.6), ("2026-09-20", "2027-01-01", 0.6))
    ciclos = fenologia(curva, "2026/27")
    assert len(ciclos) == 1 and ciclos[0].em_andamento


def test_finished_season_never_has_a_cycle_in_progress():
    # data goes past the 2025/26 window: a rise at its end belongs to the next season
    curva = _curva(("2025-08-01", "2026-10-12"), ("2026-07-20", "2026-12-01", 0.6), base=0.2)
    assert all(not c.em_andamento for c in fenologia(curva, "2025/26"))
