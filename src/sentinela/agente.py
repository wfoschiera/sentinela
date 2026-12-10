"""Gemini agent: picks tools and explains. "The LLM is the interpreter, not the calculator."

Every number in an answer comes from a tool result (Earth Engine via the talhao lib). Uses the Interactions API:
the conversation lives on the server, one previous_interaction_id per chat.

uv run sentinela perguntar "como está o talhão sm1?"
"""

import json
import os
import re
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import ee
import pandas as pd

from sentinela import cache, campo, config, imagem, regiao, sentinel2
from sentinela.comparacao import comparar_safras
from sentinela.fenologia import fenologia, verificar
from sentinela.grafico import grafico_safra
from sentinela.suavizacao import Curva, suavizar

INICIO_HISTORICO = "2019-08-01"
# Measured 2026-10-17 on the same question: Flash-Lite 3.9 s vs. 3.6 Flash 41 s, same tools and numbers; 3.8 Flash erratic
# on the free tier. Flash-Lite first, 3.6 Flash as fallback on 429/503/timeout. Override with GEMINI_MODELOS.
MODELOS_PADRAO = "gemini-3.5-flash-lite,gemini-3.6-flash"
# Max wait for one model call before trying the next model (after the last one, the bot says it couldn't answer).
# Healthy calls take 1–5 s on Flash-Lite and up to ~25 s on 3.6 Flash. Without a deadline, an overloaded 3.6 Flash took
# ~100 s to return its 503 on 2026-11-29: the SDK retries 408/429/5xx and timeouts by itself. Override with GEMINI_TIMEOUT_S.
PRAZO_PADRAO_S = 30
MAX_RODADAS = 6
LOG = config.LOG_AGENTE

INSTRUCOES = """Você é o SentinelaBot, um monitor de talhão que acompanha lavouras do {regiao} por imagens do satélite Sentinel-2.
Hoje é {hoje}. A safra atual é {safra_atual} (a safra vai de 1º de agosto a 31 de agosto do ano seguinte: soja de set–fev, segunda safra de fev–ago).

Regras:
- Você NÃO calcula nada. Todo número, data ou porcentagem da sua resposta tem que ter vindo de uma ferramenta nesta conversa. Se não veio, chame a ferramenta ou diga que não sabe.
- Cite as datas e a confiança que as ferramentas devolvem (alta/média/baixa) e explique em uma frase o que limita a confiança (nuvens, poucas imagens).
- Datas de início/fim são estimativas a partir do NDVI: início ≈ emergência (alguns dias depois do plantio), fim ≈ dessecação/colheita. Nunca diga que é a data exata de plantio.
- Se uma ferramenta devolver "erro" ou avisos, conte isso ao usuário em linguagem simples.
- Fora de escopo: produtividade, pragas, doenças, preço. Diga que o monitor não estima isso.
- Responda em português do Brasil, curto (é Telegram): no máximo 6 frases ou alguns tópicos. Sem tabelas.
- Quando o usuário pedir "como está" um talhão, chame comparar_safras e, se ajudar, grafico_safra.
- Para comparar com a REGIÃO ou com os vizinhos ("está abaixo do esperado?", "como está em relação à região?"), chame comparar_regiao: ela compara o pico da soja (nov–jan) e da segunda safra (mar–mai) com todas as lavouras da região de referência ({regiao}) e devolve o percentil.
- Se a fenologia avisar que soja e segunda safra se fundiram, NÃO use o pico do ciclo fundido como pico da soja; para a soja, prefira comparar_regiao (que mede por janela).
- "Sem cultura nessa janela" (pousio, pivô fora de época) não é lavoura ruim: diga isso com essas palavras.
- Quando não souber de qual talhão se trata, chame listar_talhoes e pergunte."""


def safra_de(data: pd.Timestamp) -> str:
    ano = data.year if data.month >= 8 else data.year - 1
    return f"{ano}/{str(ano + 1)[-2:]}"


# --- fields known to the agent: the GeoPackage + whatever the user sends (KML, pin) ---


@dataclass
class Talhao:
    nome: str
    geom: ee.Geometry
    origem: str
    uso_esperado: str | None = None
    area_ha: float | None = None
    fazenda: str | None = None
    forma: object | None = None  # shapely geometry, EPSG:4326 (municipality lookup, farm union)


@dataclass
class Fazenda:
    id: str  # "F1", "F2"... (never the CAR code: it identifies the property)
    nome: str
    area_ha: float
    municipio: str | None
    forma: object  # shapely, EPSG:4326


class Registro:
    """Fields known to the agent. Each GeoPackage source is re-read whenever it changes (QGIS saves into the -wal
    file first, so both are watched): rename, redraw or delete fields in QGIS and the next question sees it, no restart."""

    def __init__(self):
        self.talhoes: dict[str, Talhao] = {}
        self._curvas: dict[str, Curva] = {}
        self._fontes: dict[str, tuple[Path, str]] = {}  # origem → (file, layer)
        self._versoes: dict[str, tuple] = {}
        self.fazendas: dict[str, Fazenda] = {}

    @staticmethod
    def _assinatura(caminho: Path) -> tuple:
        return tuple(
            (p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None
            for p in (caminho, caminho.with_name(caminho.name + "-wal"))
        )

    def carregar(self, caminho, camada: str, origem: str):
        self._fontes[origem] = (Path(caminho), camada)
        self._recarregar()

    def carregar_campo(self, caminho=campo.CAMPO):
        """My hand-digitized fields + the fields delineated inside the demo farms (data/fazendas.gpkg)."""
        self.carregar(caminho, "talhoes", "campo.gpkg")
        self.carregar(Path(caminho).with_name("fazendas.gpkg"), "talhoes_fazendas", "fazendas.gpkg")

    def _recarregar(self):
        for origem, (caminho, camada) in self._fontes.items():
            if not caminho.exists():
                continue
            versao = self._assinatura(caminho)
            if versao == self._versoes.get(origem):
                continue
            gdf = campo.ler(camada, caminho)
            areas = gdf.to_crs(campo.CRS_METRICO).area / 10_000
            novos = {}
            for (_, linha), area in zip(gdf.iterrows(), areas):
                if linha.geometry is None or not linha.get("nome"):
                    continue  # a feature still being drawn in QGIS
                fazenda = linha.get("fazenda") if "fazenda" in gdf.columns else None
                novos[str(linha["nome"])] = Talhao(
                    str(linha["nome"]),
                    ee.Geometry(linha.geometry.__geo_interface__),
                    origem,
                    linha.get("uso_esperado"),
                    round(float(area), 1),
                    fazenda if isinstance(fazenda, str) and fazenda else None,
                    forma=linha.geometry,
                )
            # replace everything that came from this source; keep the rest (other files, fields sent on Telegram)
            self.talhoes = {n: t for n, t in self.talhoes.items() if t.origem != origem} | novos
            self._curvas.clear()  # a redrawn field must not reuse the old curve (the disk cache is keyed by geometry, so it is safe)
            self._versoes[origem] = versao
            if camada == "talhoes_fazendas":
                self._carregar_fazendas(caminho)

    def _carregar_fazendas(self, caminho: Path):
        import geopandas as gpd

        if "fazendas" not in set(gpd.list_layers(caminho)["name"]):
            return
        gdf = gpd.read_file(caminho, layer="fazendas").to_crs(4326)
        self.fazendas = {}
        for _, f in gdf.iterrows():
            numero = re.findall(r"\d+", str(f["nome"]))
            fid = f"F{numero[0]}" if numero else f"F{len(self.fazendas) + 1}"
            self.fazendas[fid] = Fazenda(fid, str(f["nome"]), float(f["area_ha"]), f.get("municipio"), f.geometry)

    def fazenda(self, ref: str) -> Fazenda:
        """ "F1", "f1", "1", "Fazenda 1"."""
        self._recarregar()
        numero = re.findall(r"\d+", ref)
        fid = f"F{numero[0]}" if numero else ref.upper()
        if fid not in self.fazendas:
            raise KeyError(
                f"fazenda '{ref}' não encontrada; cadastradas: {', '.join(sorted(self.fazendas)) or 'nenhuma'}"
            )
        return self.fazendas[fid]

    def talhoes_da_fazenda(self, fazenda: Fazenda) -> list[Talhao]:
        self._recarregar()

        def ordem(t):
            n = re.findall(r"\d+", t.nome)
            return int(n[0]) if n else 0

        return sorted((t for t in self.talhoes.values() if t.fazenda == fazenda.nome), key=ordem)

    def adicionar(self, t: Talhao):
        self.talhoes[t.nome] = t
        self._curvas.pop(t.nome, None)

    def get(self, nome: str) -> Talhao:
        """Exact name, or a tolerant match: "talhão 22 da fazenda 1", "T22 F1", "talhao 22 - fazenda 1", "SM1"."""
        self._recarregar()
        if nome in self.talhoes:
            return self.talhoes[nome]
        chave = _normalizar(nome)
        iguais = [t for n, t in self.talhoes.items() if _normalizar(n) == chave]
        if len(iguais) == 1:
            return iguais[0]
        numeros = re.findall(r"\d+", chave)
        candidatos = [
            t
            for n, t in self.talhoes.items()
            if numeros and re.findall(r"\d+", _normalizar(n)) == numeros and _letras(n)[:1] == _letras(nome)[:1]
        ]
        if len(candidatos) == 1:
            return candidatos[0]
        if not candidatos and len(numeros) == 1:  # "talhão 22" alone: every farm that has a field 22
            candidatos = [t for n, t in self.talhoes.items() if re.findall(r"\d+", _normalizar(n))[:1] == numeros]
        if len(candidatos) == 1:
            return candidatos[0]
        if candidatos:
            raise KeyError(f"'{nome}' é ambíguo: {', '.join(sorted(t.nome for t in candidatos))}")
        raise KeyError(f"talhão '{nome}' não encontrado ({len(self.talhoes)} talhões; use listar_talhoes)")

    def todos(self) -> list[Talhao]:
        self._recarregar()
        return list(self.talhoes.values())

    def curva(self, nome: str) -> tuple[Curva, dict]:
        t = self.get(nome)
        hoje = pd.Timestamp.now().normalize().date().isoformat()
        bruto = cache.serie(t.geom, INICIO_HISTORICO, hoje)
        if nome not in self._curvas:
            self._curvas[nome] = suavizar(sentinel2.para_dataframe(bruto))
        return self._curvas[nome], {"cache": bruto["_cache"], "segundos": bruto["_segundos"]}


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode().lower()
    sem_acento = re.sub(r"\b(da|do|de|na|no)\b", " ", sem_acento)
    sem_acento = re.sub(r"\bt(\d)", r"talhao \1", re.sub(r"\bf(\d)", r"fazenda \1", sem_acento))
    return " ".join(re.findall(r"[a-z]+|\d+", sem_acento))


def _letras(texto: str) -> str:
    return re.sub(r"[^a-z]", "", _normalizar(texto))


# --- tools: plain dicts in, plain dicts out; images go to `anexos` for the bot to send ---


@dataclass
class Contexto:
    registro: Registro
    anexos: list[tuple[str, bytes]] = field(default_factory=list)  # (caption, png)


def _safra(args) -> str:
    return args.get("safra") or safra_de(pd.Timestamp.now())


def t_listar_talhoes(ctx: Contexto, args: dict) -> dict:
    return {
        "talhoes": [
            {
                "nome": t.nome,
                "fazenda": t.fazenda,
                "uso_esperado": t.uso_esperado,
                "area_ha": t.area_ha,
                "origem": t.origem,
            }
            for t in ctx.registro.todos()
        ]
    }


def t_serie_temporal(ctx: Contexto, args: dict) -> dict:
    curva, consulta = ctx.registro.curva(args["talhao"])
    inicio = pd.Timestamp(args.get("inicio") or pd.Timestamp.now() - pd.Timedelta(days=365))
    fim = pd.Timestamp(args.get("fim") or pd.Timestamp.now())
    trecho = curva.suave[inicio:fim]
    obs = curva.obs[inicio:fim]
    if trecho.empty:
        return {"erro": "sem dados no período pedido"}
    mensal = trecho.resample("MS").mean().round(2)
    return {
        "talhao": args["talhao"],
        "indice": "NDVI",
        "periodo": [trecho.index[0].date().isoformat(), trecho.index[-1].date().isoformat()],
        "media_mensal": {d.strftime("%Y-%m"): v for d, v in mensal.items()},
        "ultimo_valor": {"data": trecho.index[-1].date().isoformat(), "ndvi": round(float(trecho.iloc[-1]), 2)},
        "imagens_limpas_usadas": len(obs),
        "consulta": consulta,
    }


def t_fenologia(ctx: Contexto, args: dict) -> dict:
    curva, _ = ctx.registro.curva(args["talhao"])
    ciclos = fenologia(curva, _safra(args))
    return {
        "talhao": args["talhao"],
        "safra": _safra(args),
        "ciclos": [c.para_dict() for c in ciclos],
        "avisos": verificar(ciclos),
    }


def t_comparar_safras(ctx: Contexto, args: dict) -> dict:
    curva, _ = ctx.registro.curva(args["talhao"])
    return {"talhao": args["talhao"], **comparar_safras(curva, _safra(args), ate=args.get("data"))}


def t_comparar_regiao(ctx: Contexto, args: dict) -> dict:
    t = ctx.registro.get(args["talhao"])
    return regiao.comparar_regiao(t.nome, t.geom, _safra(args))


def t_grafico_safra(ctx: Contexto, args: dict) -> dict:
    curva, _ = ctx.registro.curva(args["talhao"])
    safra = _safra(args)
    ctx.anexos.append((f"{args['talhao']} · safra {safra}", grafico_safra(curva, safra, args["talhao"])))
    return {
        "enviado": True,
        "descricao": f"gráfico da safra {safra} (curva atual, faixa histórica e fases estimadas) enviado ao usuário",
    }


def t_imagem(ctx: Contexto, args: dict) -> dict:
    t = ctx.registro.get(args["talhao"])
    tipo = "falsa cor" if args.get("falsa_cor") else "cor verdadeira"
    [cena] = imagem.cenas_mais_proximas(t.geom, [args["data"]], janela_dias=20)
    if not cena:
        return {"erro": f"nenhuma imagem com o talhão ≥ 90% sem nuvens em ±20 dias de {args['data']}"}
    ctx.anexos.append((f"{t.nome} · {cena['data']} · {tipo}", imagem.miniatura(t.geom, cena["data"], tipo)))
    return {"enviado": True, "data_pedida": args["data"], "data_da_imagem": cena["data"], "tipo": tipo}


def _decl(nome, descricao, props=None, obrigatorios=()):
    return {
        "type": "function",
        "name": nome,
        "description": descricao,
        "parameters": {"type": "object", "properties": props or {}, "required": list(obrigatorios)},
    }


TALHAO = {"type": "string", "description": "nome do talhão (veja listar_talhoes)"}
SAFRA = {"type": "string", "description": "safra no formato 2025/26; omita para a safra atual"}
FERRAMENTAS = {
    "listar_talhoes": (
        t_listar_talhoes,
        _decl("listar_talhoes", "Lista os talhões conhecidos, com fazenda, uso esperado e área."),
    ),
    "serie_temporal": (
        t_serie_temporal,
        _decl(
            "serie_temporal",
            "NDVI do talhão no período (médias mensais e último valor). Padrão: últimos 12 meses.",
            {
                "talhao": TALHAO,
                "inicio": {"type": "string", "description": "AAAA-MM-DD"},
                "fim": {"type": "string", "description": "AAAA-MM-DD"},
            },
            ["talhao"],
        ),
    ),
    "fenologia": (
        t_fenologia,
        _decl(
            "fenologia",
            "Ciclos de cultura da safra: início (≈emergência), pico e fim (≈colheita), com confiança e avisos.",
            {"talhao": TALHAO, "safra": SAFRA},
            ["talhao"],
        ),
    ),
    "comparar_safras": (
        t_comparar_safras,
        _decl(
            "comparar_safras",
            "Compara a safra com o histórico do próprio talhão: situação (abaixo/dentro/acima do normal), diferença %, atraso do plantio, pico vs. normal.",
            {
                "talhao": TALHAO,
                "safra": SAFRA,
                "data": {
                    "type": "string",
                    "description": "AAAA-MM-DD, para comparar numa data passada; omita para hoje",
                },
            },
            ["talhao"],
        ),
    ),
    "comparar_regiao": (
        t_comparar_regiao,
        _decl(
            "comparar_regiao",
            "Compara o talhão com as lavouras da região de referência: pico da soja e da segunda safra, percentil na região e situação (abaixo/dentro/acima do esperado para a região).",
            {"talhao": TALHAO, "safra": SAFRA},
            ["talhao"],
        ),
    ),
    "grafico_safra": (
        t_grafico_safra,
        _decl(
            "grafico_safra",
            "Envia ao usuário o gráfico PNG da safra (curva atual vs. histórico, fases marcadas).",
            {"talhao": TALHAO, "safra": SAFRA},
            ["talhao"],
        ),
    ),
    "imagem": (
        t_imagem,
        _decl(
            "imagem",
            "Envia ao usuário a imagem de satélite do talhão na data limpa mais próxima da pedida.",
            {
                "talhao": TALHAO,
                "data": {"type": "string", "description": "AAAA-MM-DD"},
                "falsa_cor": {"type": "boolean", "description": "true = falsa cor (vegetação em vermelho)"},
            },
            ["talhao", "data"],
        ),
    ),
}


def executar(ctx: Contexto, nome: str, args: dict) -> dict:
    if nome not in FERRAMENTAS:
        return {"erro": f"ferramenta desconhecida: {nome}"}
    try:
        return FERRAMENTAS[nome][0](ctx, args or {})
    except KeyError as e:
        return {"erro": str(e).strip("'\"")}
    except Exception as e:  # noqa: BLE001 - the agent should explain a failure, not crash the bot
        return {"erro": f"{type(e).__name__}: {e}"[:300]}


# --- the loop ---


def _transitorio(e: Exception) -> bool:
    codigo = getattr(e, "status_code", None) or getattr(e, "code", None)
    nome = type(e).__name__
    return codigo in (429, 500, 503, 504, "too_many_requests") or any(
        k in nome for k in ("RateLimit", "Timeout", "ServerError", "Unavailable", "InternalServer")
    )


@dataclass
class Resposta:
    texto: str
    anexos: list[tuple[str, bytes]]
    chamadas: list[dict]
    modelo: str
    interaction_id: str | None
    segundos: float


class Agente:
    def __init__(
        self,
        cliente=None,
        registro: Registro | None = None,
        modelos: list[str] | None = None,
        prazo_s: float | None = None,
    ):
        self.prazo_s = prazo_s or float(os.environ.get("GEMINI_TIMEOUT_S", PRAZO_PADRAO_S))
        if cliente is None:
            from google import genai
            from google.genai import types

            # each HTTP request times out too, with at most one SDK retry (the minimum it allows), so a call that
            # _chamar gave up on also ends soon instead of lingering in the background
            http = types.HttpOptions(timeout=int(self.prazo_s * 1000), retry_options=types.HttpRetryOptions(attempts=1))
            cliente = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=http)
        self.cliente = cliente
        self.registro = registro or Registro()
        self.modelos = modelos or os.environ.get("GEMINI_MODELOS", MODELOS_PADRAO).split(",")

    def _chamar(self, modelo: str, kw: dict):
        """One model call with a hard deadline (the SDK's own retries stretch a call past its HTTP timeout).
        A late call is left on a daemon thread; the HTTP timeout ends it shortly after."""
        saida = {}

        def chamar():
            try:
                saida["resposta"] = self.cliente.interactions.create(model=modelo, **kw)
            except Exception as e:  # noqa: BLE001 - re-raised in the caller's thread
                saida["erro"] = e

        fio = threading.Thread(target=chamar, daemon=True)
        fio.start()
        fio.join(self.prazo_s)
        if fio.is_alive():
            raise TimeoutError(f"{modelo}: no answer in {self.prazo_s:g} s")  # _transitorio → next model
        if "erro" in saida:
            raise saida["erro"]
        return saida["resposta"]

    def _criar(self, **kw):
        ultimo = None
        for modelo in self.modelos:
            try:
                return modelo, self._chamar(modelo, kw)
            except Exception as e:
                if not _transitorio(e):
                    raise
                ultimo = e
        raise ultimo

    def perguntar(self, pergunta: str, anterior: str | None = None) -> Resposta:
        t0 = time.perf_counter()
        hoje = pd.Timestamp.now()
        comum = {
            "system_instruction": INSTRUCOES.format(
                hoje=hoje.date().isoformat(), safra_atual=safra_de(hoje), regiao=config.REGIAO_NOME
            ),
            "tools": [decl for _, decl in FERRAMENTAS.values()],
        }
        ctx = Contexto(self.registro)
        chamadas = []
        modelo, inter = self._criar(input=pergunta, previous_interaction_id=anterior, **comum)
        for _ in range(MAX_RODADAS):
            pedidas = [s for s in inter.steps if s.type == "function_call"]
            if not pedidas:
                break
            resultados = []
            for s in pedidas:
                t = time.perf_counter()
                r = executar(ctx, s.name, s.arguments)
                chamadas.append(
                    {
                        "ferramenta": s.name,
                        "args": s.arguments,
                        "segundos": round(time.perf_counter() - t, 1),
                        "erro": r.get("erro"),
                    }
                )
                resultados.append(
                    {
                        "type": "function_result",
                        "name": s.name,
                        "call_id": s.id,
                        "result": [{"type": "text", "text": json.dumps(r, ensure_ascii=False, default=str)}],
                    }
                )
            modelo, inter = self._criar(input=resultados, previous_interaction_id=inter.id, **comum)
        texto = (
            inter.output_text or ""
        ).strip() or "Não consegui montar uma resposta agora. Tente de novo em instantes."
        resp = Resposta(texto, ctx.anexos, chamadas, modelo, inter.id, round(time.perf_counter() - t0, 1))
        self._registrar(pergunta, resp)
        return resp

    def resumir(self, dados: dict, instrucao: str) -> tuple[str, str]:
        """One call, no tools: turn the numbers in `dados` into a short Portuguese summary. Returns (text, model)."""
        hoje = pd.Timestamp.now()
        sistema = INSTRUCOES.format(
            hoje=hoje.date().isoformat(), safra_atual=safra_de(hoje), regiao=config.REGIAO_NOME
        ) + (
            "\n\nAgora você escreve um RELATÓRIO a partir do JSON abaixo, sem chamar ferramentas. Use só os números do JSON. "
            "5 a 8 frases ou tópicos curtos; comece pela conclusão. Sempre mencione a comparação com o entorno, o município e a região."
        )
        modelo, inter = self._criar(
            input=f"{instrucao}\n\nDADOS:\n{json.dumps(dados, ensure_ascii=False, default=str)}",
            system_instruction=sistema,
        )
        return (inter.output_text or "").strip(), modelo

    def _registrar(self, pergunta: str, r: Resposta):
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with LOG.open("a") as f:
                f.write(
                    json.dumps(
                        {
                            "quando": pd.Timestamp.now().isoformat(timespec="seconds"),
                            "pergunta": pergunta,
                            "modelo": r.modelo,
                            "chamadas": r.chamadas,
                            "resposta": r.texto,
                            "segundos": r.segundos,
                            "anexos": len(r.anexos),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
        except OSError:
            pass


def main():
    import sentinela

    sentinela.iniciar()
    agente = Agente()
    agente.registro.carregar_campo()
    r = agente.perguntar(" ".join(sys.argv[1:]) or "Quais talhões eu tenho?")
    for c in r.chamadas:
        print(
            f"  🔧 {c['ferramenta']}({json.dumps(c['args'], ensure_ascii=False)}) {c['segundos']}s"
            + (f" ⚠ {c['erro']}" if c["erro"] else "")
        )
    print(f"\n[{r.modelo}, {r.segundos}s]\n{r.texto}")
    for legenda, png in r.anexos:
        destino = config.SAIDA / f"agente_{legenda.replace(' · ', '_').replace('/', '-').replace(' ', '_')}.png"
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(png)
        print(f"  📎 {destino}")


if __name__ == "__main__":
    main()
