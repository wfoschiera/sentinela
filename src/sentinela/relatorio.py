"""/relatorio: one field or one farm → the season chart, a position chart and a short summary.

All numbers are computed here (Earth Engine via the talhao lib). The LLM is called once, with no tools, only to turn
them into prose; if it fails (quota), a fixed template writes the summary instead.
References: the area's surroundings (10 km), its municipality (IBGE) and the reference box (config.REGIAO).
"""

import hashlib
from concurrent.futures import ThreadPoolExecutor

import ee
import geopandas as gpd
import pandas as pd
from shapely.ops import unary_union

from sentinela import cache, campo, config, regiao, sentinel2
from sentinela.agente import Fazenda, Registro, Talhao, safra_de
from sentinela.comparacao import comparar_safras
from sentinela.fenologia import fenologia, verificar
from sentinela.grafico import grafico_posicao, grafico_safra
from sentinela.suavizacao import suavizar

BANDAS = {"pico_soja": "soja (pico nov–jan)", "pico_segunda": "segunda safra (pico mar–mai)"}


def ultima_safra_completa(hoje: pd.Timestamp | None = None) -> str:
    hoje = hoje or pd.Timestamp.now()
    ano = (hoje.year if hoje.month >= 8 else hoje.year - 1) - 1
    return f"{ano}/{str(ano + 1)[-2:]}"


def referencias(forma, safra: str) -> dict[str, tuple[str, dict]]:
    """{"entorno": (label, distribution), "municipio": ..., "regiao": ...}, the three computed in parallel."""
    metrico = gpd.GeoSeries([forma], crs=4326).to_crs(campo.CRS_METRICO)
    entorno = metrico.buffer(regiao.RAIO_ENTORNO_KM * 1000).to_crs(4326).iloc[0].simplify(0.001)
    chave_entorno = "entorno-" + hashlib.sha1(entorno.wkt.encode()).hexdigest()[:12]
    mun = regiao.municipio_de(forma)
    tarefas = {
        "entorno": (
            f"entorno de {regiao.RAIO_ENTORNO_KM} km",
            lambda: regiao.distribuicao(safra, ee.Geometry(entorno.__geo_interface__), chave_entorno),
        ),
        "regiao": (f"região de referência ({config.REGIAO_NOME})", lambda: regiao.distribuicao(safra)),
    }
    if mun:
        tarefas["municipio"] = (
            f"município de {mun['nome']}",
            lambda: regiao.distribuicao(
                safra, ee.Geometry(mun["geom"].__geo_interface__), f"municipio-{mun['codigo']}"
            ),
        )
    with ThreadPoolExecutor(3) as pool:
        futuros = {k: pool.submit(f) for k, (_, f) in tarefas.items()}
    return {k: (tarefas[k][0], futuros[k].result()) for k in ("entorno", "municipio", "regiao") if k in futuros}


def _posicoes(valores: dict, refs: dict) -> dict:
    return {
        banda: {
            k: {"referencia": rotulo, **regiao.posicao(valores.get(banda), dist, banda)}
            for k, (rotulo, dist) in refs.items()
        }
        for banda in BANDAS
    }


def _historia(curva, safra: str) -> dict:
    ciclos = fenologia(curva, safra)
    comp = comparar_safras(curva, safra)
    return {
        "ciclos": [c.para_dict() for c in ciclos],
        "avisos": verificar(ciclos),
        "vs_proprio_historico": {k: comp.get(k) for k in ("safras_historico", "fases")} if "erro" not in comp else comp,
    }


def _agora(curva) -> dict:
    atual = safra_de(pd.Timestamp.now())
    comp = comparar_safras(curva, atual)
    ciclos = fenologia(curva, atual)
    return {
        "safra": atual,
        "ciclos": [c.para_dict() for c in ciclos],
        **(
            {k: comp.get(k) for k in ("data", "valor_atual", "normal_na_data", "diferenca_pct", "situacao")}
            if "erro" not in comp
            else comp
        ),
    }


def dados_talhao(reg: Registro, t: Talhao, safra: str) -> tuple[dict, object]:
    curva, _ = reg.curva(t.nome)
    valores = regiao.valores_talhoes({t.nome: t.geom}, safra)[t.nome]
    refs = referencias(t.forma, safra)
    d = {
        "tipo": "talhão",
        "nome": t.nome,
        "fazenda": t.fazenda,
        "area_ha": t.area_ha,
        "safra": safra,
        **_historia(curva, safra),
        "posicao": _posicoes(valores, refs),
        "agora": _agora(curva),
    }
    return d, curva


def dados_fazenda(reg: Registro, f: Fazenda, safra: str) -> tuple[dict, object]:
    talhoes = reg.talhoes_da_fazenda(f)
    if not talhoes:
        raise KeyError(f"{f.nome} não tem talhões cadastrados")
    forma = unary_union([t.forma for t in talhoes])
    geom = ee.Geometry(forma.__geo_interface__)
    hoje = pd.Timestamp.now().normalize().date().isoformat()
    curva = suavizar(sentinel2.para_dataframe(cache.serie(geom, "2019-08-01", hoje)))
    valores_area = regiao.valores_talhoes({f.nome: geom}, safra)[f.nome]
    refs = referencias(forma, safra)
    por_talhao = regiao.valores_talhoes({t.nome: t.geom for t in talhoes}, safra)
    dist_reg = refs["regiao"][1]
    ranking = []
    for t in talhoes:
        p = regiao.posicao(por_talhao[t.nome]["pico_soja"], dist_reg, "pico_soja")
        ranking.append(
            {"talhao": t.nome, "area_ha": t.area_ha, **{k: p.get(k) for k in ("ndvi", "percentil", "situacao")}}
        )
    com_soja = [r for r in ranking if r.get("percentil") is not None]
    com_soja.sort(key=lambda r: r["percentil"])
    d = {
        "tipo": "fazenda",
        "nome": f.nome,
        "id": f.id,
        "municipio": f.municipio,
        "area_ha": round(f.area_ha),
        "safra": safra,
        "talhoes": len(talhoes),
        "area_lavoura_ha": round(sum(t.area_ha or 0 for t in talhoes)),
        **_historia(curva, safra),
        "posicao": _posicoes(valores_area, refs),
        "talhoes_abaixo_da_regiao_na_soja": [r["talhao"] for r in com_soja if r["situacao"] == "abaixo do esperado"],
        "talhoes_mais_fracos_soja": com_soja[:3],
        "talhoes_mais_fortes_soja": com_soja[-3:][::-1],
        "talhoes_sem_soja_na_janela": [r["talhao"] for r in ranking if r.get("situacao") == "sem cultura nessa janela"],
        "agora": _agora(curva),
    }
    return d, curva


def resumo_padrao(d: dict) -> str:
    """Fixed template, used when the LLM is unavailable. Only numbers from `d`."""
    linhas = [f"*Relatório · {d['nome']} · safra {d['safra']}*"]
    for banda, rotulo in BANDAS.items():
        partes = []
        for p in d["posicao"][banda].values():
            if "percentil" in p:
                partes.append(f"{p['referencia']}: percentil {p['percentil']} ({p['situacao']})")
            elif "situacao" in p:
                partes.append(f"{p['referencia']}: {p['situacao']}")
        if partes:
            linhas.append(f"• {rotulo}: " + "; ".join(partes))
    for c in d.get("ciclos", []):
        datas = ", ".join(f"{k} {c[k]['data']} ({c[k]['confianca']})" for k in ("inicio", "pico", "fim") if c.get(k))
        linhas.append(f"• {c['posicao']}: {datas}")
    for a in d.get("avisos", []):
        linhas.append(f"⚠ {a}")
    if d.get("talhoes_abaixo_da_regiao_na_soja"):
        linhas.append("• Talhões com soja abaixo da região: " + ", ".join(d["talhoes_abaixo_da_regiao_na_soja"]))
    ag = d.get("agora", {})
    if ag.get("situacao"):
        linhas.append(
            f"• Agora ({ag['data']}, safra {ag['safra']}): NDVI {ag['valor_atual']} vs. normal {ag['normal_na_data']} → {ag['situacao']}"
        )
    return "\n".join(linhas)


def relatorio(
    reg: Registro, alvo: str, safra: str | None = None, agente=None
) -> tuple[str, list[tuple[str, bytes]], dict]:
    """alvo = farm id ("F1") or field name (tolerant). Returns (summary, [(caption, png)], data)."""
    safra = safra or ultima_safra_completa()
    eh_fazenda = (
        alvo.strip().upper().startswith("F") and alvo.strip()[1:].isdigit() or alvo.lower().startswith("fazenda")
    )
    if eh_fazenda:
        alvo_obj = reg.fazenda(alvo)
        d, curva = dados_fazenda(reg, alvo_obj, safra)
        titulo = f"Lavouras da {alvo_obj.nome}"
    else:
        alvo_obj = reg.get(alvo)
        d, curva = dados_talhao(reg, alvo_obj, safra)
        titulo = alvo_obj.nome
    anexos = [
        (f"{titulo} · safra {safra}", grafico_safra(curva, safra, titulo)),
        (f"{titulo} · posição na safra {safra}", grafico_posicao(d["posicao"], titulo, safra)),
    ]
    texto = None
    if agente is not None:
        try:
            texto, _ = agente.resumir(
                d,
                f"Relatório da área '{titulo}' na safra {safra}: o que aconteceu, como ela se compara com o entorno, "
                "o município e a região, e como está agora.",
            )
        except Exception:  # noqa: BLE001 - without Gemini, fall back to the fixed summary
            texto = None
    return texto or resumo_padrao(d), anexos, d
