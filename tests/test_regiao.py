from sentinela.regiao import PCTS, percentil


def test_percentile_interpolates_and_clips():
    q = [0.5 + 0.02 * i for i in range(len(PCTS))]  # p5 = 0.50 … p95 = 0.86
    assert percentil(q[PCTS.index(50)], q) == 50
    assert 5 < percentil(0.51, q) < 10
    assert percentil(0.1, q) == 1 and percentil(0.99, q) == 99
