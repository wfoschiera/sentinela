import pandas as pd
from sintetico import curva_verdadeira

from sentinela.comparacao import comparar_safras, historico
from sentinela.suavizacao import Curva

INICIO, FIM = "2021-08-01", "2026-08-31"


def curva_ideal(**kw) -> Curva:
    v = curva_verdadeira(INICIO, FIM, **kw)
    return Curva(suave=v, obs=v, lacuna_dias=pd.Series(0.0, index=v.index))


def test_history_uses_only_previous_complete_seasons():
    assert list(historico(curva_ideal(), "2025/26").columns) == ["2021/22", "2022/23", "2023/24", "2024/25"]


def test_normal_season_is_within_normal():
    r = comparar_safras(curva_ideal(), "2025/26", ate="2025-12-20")
    assert r["situacao"] == "dentro do normal"
    assert abs(r["diferenca_pct"]) < 3


def test_drought_is_below_normal_while_soy_is_still_growing():
    r = comparar_safras(curva_ideal(quebra={2025: 0.6}), "2025/26", ate="2025-12-20")
    assert r["situacao"] == "abaixo do normal"
    assert r["diferenca_pct"] < -20
    soja = next(f for f in r["fases"] if f["posicao"] == "primeira safra")
    assert soja["estado"] == "em andamento"
    assert "pico_atual" not in soja  # no peak yet: never invent one
    assert soja["maior_valor_diferenca_pct"] < -20  # but the highest value so far is already well below the normal peak
    assert abs(soja["inicio_atraso_dias"]) <= 5


def test_drought_peak_is_compared_once_soy_is_done():
    r = comparar_safras(curva_ideal(quebra={2025: 0.6}), "2025/26", ate="2026-03-15")
    soja = next(f for f in r["fases"] if f["posicao"] == "primeira safra")
    assert soja["estado"] == "concluído"
    assert soja["pico_diferenca_pct"] < -20


def test_before_crop_emerges_everything_is_normal_bare_soil():
    r = comparar_safras(curva_ideal(quebra={2025: 0.6}), "2025/26", ate="2025-09-15")
    assert r["situacao"] == "dentro do normal"
    assert r["fases"] == []  # no cycle yet on Sep 15: the December peak must not leak in


def test_no_history_returns_an_error_message_not_an_exception():
    v = curva_verdadeira("2025-08-01", "2026-08-31")
    r = comparar_safras(Curva(v, v, pd.Series(0.0, index=v.index)), "2025/26")
    assert "erro" in r


def test_chart_is_a_png():
    from sentinela.grafico import grafico_safra

    png = grafico_safra(curva_ideal(quebra={2025: 0.6}), "2025/26", "teste", ate="2025-12-20")
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 20_000
