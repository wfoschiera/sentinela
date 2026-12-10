"""The agent loop with a fake Gemini client: no network, no quota."""

import threading
import time
from types import SimpleNamespace as NS

import pytest

from sentinela import agente
from sentinela.agente import Agente, Registro


class Limite(Exception):
    status_code = 429


class ClienteFalso:
    """Replays scripted interactions; records what the agent sent."""

    def __init__(self, roteiro, falhar_modelos=()):
        self.roteiro = list(roteiro)
        self.falhar = set(falhar_modelos)
        self.enviados = []
        self.interactions = self

    def create(self, model, **kw):
        if model in self.falhar:
            raise Limite("quota")
        self.enviados.append((model, kw))
        passos, texto = self.roteiro.pop(0)
        return NS(id=f"i{len(self.enviados)}", steps=passos, output_text=texto)


def chamada(nome, args, id_="c1"):
    return NS(type="function_call", name=nome, arguments=args, id=id_)


@pytest.fixture(autouse=True)
def sem_log(tmp_path, monkeypatch):
    monkeypatch.setattr(agente, "LOG", tmp_path / "log.jsonl")


def test_tool_result_goes_back_and_final_text_is_returned():
    cli = ClienteFalso([([chamada("listar_talhoes", {})], None), ([], "Você tem o talhão sm1.")])
    reg = Registro()
    reg.talhoes["sm1"] = agente.Talhao("sm1", geom=None, origem="teste", uso_esperado="soja+milho", area_ha=96.6)
    r = Agente(cli, reg, ["m1"]).perguntar("quais talhões?")
    assert r.texto == "Você tem o talhão sm1."
    resultado = cli.enviados[1][1]["input"][0]
    assert resultado["type"] == "function_result" and resultado["call_id"] == "c1"
    assert "96.6" in resultado["result"][0]["text"]  # the number reaches the model from the tool
    assert cli.enviados[1][1]["previous_interaction_id"] == "i1"
    assert [c["ferramenta"] for c in r.chamadas] == ["listar_talhoes"]


def test_unknown_field_becomes_an_error_for_the_model_not_a_crash():
    cli = ClienteFalso([([chamada("fenologia", {"talhao": "xyz"})], None), ([], "Não achei esse talhão.")])
    r = Agente(cli, Registro(), ["m1"]).perguntar("como está o xyz?")
    assert r.chamadas[0]["erro"] and "não encontrado" in r.chamadas[0]["erro"]
    assert "não encontrado" in cli.enviados[1][1]["input"][0]["result"][0]["text"]


def test_falls_back_to_next_model_on_quota():
    cli = ClienteFalso([([], "ok")], falhar_modelos={"m1"})
    r = Agente(cli, Registro(), ["m1", "m2"]).perguntar("oi")
    assert r.modelo == "m2" and r.texto == "ok"


class ClienteLento(ClienteFalso):
    """Models in `lentos` hang (like an overloaded model the SDK keeps retrying) until `soltar` is set."""

    def __init__(self, roteiro, lentos):
        super().__init__(roteiro)
        self.lentos = set(lentos)
        self.soltar = threading.Event()

    def create(self, model, **kw):
        if model in self.lentos:
            self.soltar.wait(5)
            raise Limite("answered too late")
        return super().create(model, **kw)


def test_slow_model_times_out_and_falls_back():
    cli = ClienteLento([([], "ok")], lentos={"m1"})
    t0 = time.perf_counter()
    r = Agente(cli, Registro(), ["m1", "m2"], prazo_s=0.2).perguntar("oi")
    segundos = time.perf_counter() - t0
    cli.soltar.set()
    assert r.modelo == "m2" and r.texto == "ok"
    assert segundos < 2  # the deadline, not the hanging call, sets the wait


def test_gives_up_fast_when_every_model_hangs():
    cli = ClienteLento([], lentos={"m1", "m2"})
    t0 = time.perf_counter()
    with pytest.raises(TimeoutError, match="m2"):
        Agente(cli, Registro(), ["m1", "m2"], prazo_s=0.1).perguntar("oi")
    segundos = time.perf_counter() - t0
    cli.soltar.set()
    assert segundos < 2


def test_real_client_gets_the_deadline_and_one_retry(monkeypatch):
    from google import genai

    criados = []
    monkeypatch.setattr(genai, "Client", lambda **kw: criados.append(kw) or NS(interactions=None))
    monkeypatch.setenv("GEMINI_API_KEY", "teste")
    monkeypatch.setenv("GEMINI_TIMEOUT_S", "12")
    a = Agente(registro=Registro())
    assert a.prazo_s == 12
    http = criados[0]["http_options"]
    assert http.timeout == 12_000 and http.retry_options.attempts == 1


def test_loop_stops_after_max_rounds():
    roteiro = [([chamada("listar_talhoes", {}, f"c{i}")], None) for i in range(agente.MAX_RODADAS + 1)]
    r = Agente(ClienteFalso(roteiro), Registro(), ["m1"]).perguntar("loop")
    assert len(r.chamadas) == agente.MAX_RODADAS
    assert r.texto  # a fallback message instead of an empty answer


def test_every_tool_declaration_is_well_formed():
    for nome, (fn, decl) in agente.FERRAMENTAS.items():
        assert decl["name"] == nome and decl["type"] == "function"
        assert set(decl["parameters"]["required"]) <= set(decl["parameters"]["properties"])


def test_registry_reloads_when_the_geopackage_changes(tmp_path, monkeypatch):
    import geopandas as gpd
    from shapely.geometry import box

    monkeypatch.setattr(agente.ee, "Geometry", lambda g: g)  # no EE login needed
    arq = tmp_path / "campo.gpkg"

    def salvar(nomes, fazenda=False):
        dados = {"nome": nomes, "uso_esperado": ["soja+milho"] * len(nomes)}
        if fazenda:
            dados["fazenda"] = ["Fazenda A"] * len(nomes)
        gpd.GeoDataFrame(
            dados,
            geometry=[box(650_000 + i * 2000, 8_685_000, 651_000 + i * 2000, 8_686_000) for i in range(len(nomes))],
            crs="EPSG:31981",
        ).to_file(arq, layer="talhoes")

    salvar(["a", "b"])
    reg = Registro()
    reg.carregar(arq, "talhoes", "campo.gpkg")
    reg.adicionar(agente.Talhao("pino-1", geom=None, origem="pino"))
    assert {t.nome for t in reg.todos()} == {"a", "b", "pino-1"}

    import os
    import time

    time.sleep(0.01)
    salvar(["a-renomeado"], fazenda=True)  # rename + delete + new column, as if edited in QGIS
    os.utime(arq)
    nomes = {t.nome: t for t in reg.todos()}
    assert set(nomes) == {"a-renomeado", "pino-1"}  # the pin sent on Telegram survives the reload
    assert nomes["a-renomeado"].fazenda == "Fazenda A"


def test_field_names_are_matched_tolerantly():
    reg = Registro()
    for n in ("Talhão 22 - Fazenda 1", "Talhão 2 - Fazenda 1", "Talhão 22 - Fazenda 3", "sm1"):
        reg.talhoes[n] = agente.Talhao(n, geom=None, origem="teste")
    for pedido in ("talhão 22 da fazenda 1", "Talhao 22 - fazenda 1", "T22 F1", "talhao 22 fazenda 1"):
        assert reg.get(pedido).nome == "Talhão 22 - Fazenda 1", pedido
    assert reg.get("SM1").nome == "sm1"
    with pytest.raises(KeyError, match="ambíguo"):
        reg.get("Talhão 22")  # exists in two farms: ask, don't guess
    with pytest.raises(KeyError, match="não encontrado") as e:
        reg.get("talhão 99")
    assert "Fazenda 3" not in str(e.value)  # the error no longer dumps every name
