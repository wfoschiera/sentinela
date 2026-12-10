import json

import pytest

from sentinela import cache, sentinel2

BRUTO = {"total": 10, "linhas": [[0, 0.5, 10]]}


class GeomFalsa:
    """Stands in for ee.Geometry: only serialize() is used for the key, so no EE login needed."""

    def __init__(self, nome):
        self.nome = nome

    def serialize(self):
        return self.nome


@pytest.fixture
def chamadas(monkeypatch):
    feitas = []
    monkeypatch.setattr(sentinel2, "serie_bruta", lambda *a, **k: feitas.append(a) or BRUTO)
    return feitas


def test_second_call_is_a_hit(tmp_path, chamadas):
    g = GeomFalsa("a")
    assert cache.serie(g, "2023-01-01", "2024-01-01", pasta=tmp_path)["_cache"] == "miss"
    r = cache.serie(g, "2023-01-01", "2024-01-01", pasta=tmp_path)
    assert r["_cache"] == "hit" and r["linhas"] == BRUTO["linhas"]
    assert len(chamadas) == 1


def test_different_geometry_or_range_is_a_miss(tmp_path, chamadas):
    cache.serie(GeomFalsa("a"), "2023-01-01", "2024-01-01", pasta=tmp_path)
    cache.serie(GeomFalsa("b"), "2023-01-01", "2024-01-01", pasta=tmp_path)
    cache.serie(GeomFalsa("a"), "2023-01-01", "2024-06-01", pasta=tmp_path)
    assert len(chamadas) == 3


def test_recent_range_expires_but_closed_range_does_not(tmp_path, chamadas):
    hoje = __import__("pandas").Timestamp.now().date().isoformat()
    for fim in ("2024-01-01", hoje):
        cache.serie(GeomFalsa("a"), "2023-01-01", fim, pasta=tmp_path)
    for arq in tmp_path.glob("*.json"):  # pretend both were saved a day ago
        salvo = json.loads(arq.read_text())
        salvo["criado"] -= 86_400
        arq.write_text(json.dumps(salvo))
    assert cache.serie(GeomFalsa("a"), "2023-01-01", "2024-01-01", pasta=tmp_path)["_cache"] == "hit"
    assert cache.serie(GeomFalsa("a"), "2023-01-01", hoje, pasta=tmp_path)["_cache"] == "miss"
