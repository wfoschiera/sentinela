"""Guards for a public repo: the example data must never carry CAR identifiers (cod_imovel)."""

import sqlite3
from pathlib import Path

import pytest

DADOS = Path(__file__).resolve().parents[1] / "data"
GPKGS = sorted(DADOS.rglob("*.gpkg"))


def test_there_is_example_data():
    assert GPKGS, f"no .gpkg under {DADOS}"


@pytest.mark.parametrize("arquivo", GPKGS, ids=lambda p: str(p.relative_to(DADOS)))
def test_no_car_identifiers(arquivo):
    with sqlite3.connect(arquivo) as con:
        tabelas = [r[0] for r in con.execute("select name from sqlite_master where type = 'table'")]
        colunas = {(t, c[1].lower()) for t in tabelas for c in con.execute(f'pragma table_info("{t}")')}
    assert not [t for t, c in colunas if c in {"cod_imovel", "cod_car", "car"}], f"{arquivo}: CAR column found"
    assert b"cod_imovel" not in arquivo.read_bytes(), f"{arquivo}: mentions cod_imovel (e.g. in a QGIS style)"
