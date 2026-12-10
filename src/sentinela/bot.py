"""Telegram bot: text questions, field files (KML/KMZ/GeoJSON/GeoPackage) and location pins → the Gemini agent.

uv run sentinela bot          (long polling: laptop or homelab; Cloud Run would use a webhook)
Only chats in ALLOWED_CHAT_IDS are served. With the list empty, the bot replies with the chat id to add, and nothing else.
"""

import asyncio
import json
import logging
import os
import re
import tempfile
from pathlib import Path

from telegram import BotCommand, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

import sentinela
from sentinela import config, geometria
from sentinela.agente import Agente, Talhao
from sentinela.relatorio import relatorio, ultima_safra_completa

log = logging.getLogger("sentinela.bot")
# chats authorized with /autorizar (no .env edit, no restart); the first id in ALLOWED_CHAT_IDS is the admin
AUTORIZADOS = config.AUTORIZADOS
RAIO_PINO_M = 150
MAX_ARQUIVO = 5 * 1024 * 1024
AJUDA = (
    "🛰️ *SentinelaBot* · monitor de talhão\n"
    "Acompanho lavouras pelo satélite Sentinel-2.\n\n"
    "• Pergunte em português: _como está o talhão sm1?_\n"
    "• Envie um arquivo KML, KMZ, GeoJSON ou GeoPackage com o contorno do talhão\n"
    "• Ou envie uma localização (📎 → Localização): uso um círculo de 150 m em volta\n"
    "• /listar\\_fazendas · /listar\\_talhoes F1 · /relatorio F1 ou /relatorio T20 F1 (opcional: safra, ex. 2024/25)\n\n"
    "Os números vêm do Google Earth Engine; eu só explico."
)


def _ids(texto: str) -> list[int]:
    return [int(x) for x in re.split(r"[,\s]+", texto.strip()) if x]


def admin() -> int | None:
    ids = _ids(os.environ.get("ALLOWED_CHAT_IDS", ""))
    return ids[0] if ids else None


def _salvos() -> dict:
    try:
        return json.loads(AUTORIZADOS.read_text())
    except (OSError, ValueError):
        return {"autorizados": {}, "pedidos": {}}


def _salvar(d: dict):
    AUTORIZADOS.parent.mkdir(parents=True, exist_ok=True)
    AUTORIZADOS.write_text(json.dumps(d, ensure_ascii=False, indent=2))


def permitidos() -> set[int]:
    return set(_ids(os.environ.get("ALLOWED_CHAT_IDS", ""))) | {int(k) for k in _salvos()["autorizados"]}


def para_telegram(texto: str) -> str:
    """Gemini writes CommonMark (**bold**, '* ' bullets); Telegram's Markdown wants *bold* and has no bullets."""
    texto = re.sub(r"^\s*[\*\-]\s+", "• ", texto, flags=re.MULTILINE)
    return texto.replace("**", "*")


async def responder_texto(update: Update, texto: str):
    try:
        await update.effective_message.reply_text(para_telegram(texto), parse_mode=ParseMode.MARKDOWN)
    except BadRequest:  # unbalanced markdown: send it plain rather than lose the answer
        await update.effective_message.reply_text(texto)


async def autorizado(update: Update, ctx: ContextTypes.DEFAULT_TYPE | None = None) -> bool:
    chat = update.effective_chat.id
    if chat in permitidos():
        return True
    u = update.effective_user
    quem = f"{u.full_name} (@{u.username})" if u and u.username else (u.full_name if u else "?")
    log.warning("chat %s not allowed (%s)", chat, quem)
    if admin() is None:
        await update.effective_message.reply_text(
            f"Bot em configuração. Seu chat id é {chat}: coloque em ALLOWED_CHAT_IDS no .env e reinicie."
        )
        return False
    d = _salvos()
    novo = str(chat) not in d["pedidos"]
    if novo:  # tell the admin once per person, never spam
        d["pedidos"][str(chat)] = quem
        _salvar(d)
        if ctx is not None:
            await ctx.bot.send_message(
                admin(), f"🔔 Pedido de acesso: {quem}, chat id {chat}.\nPara liberar: /autorizar {chat}"
            )
    await update.effective_message.reply_text(
        f"🔒 Este bot é de acesso restrito. Seu ID é {chat}."
        + (" Já avisei o administrador." if novo else " O administrador já foi avisado.")
    )
    return False


async def cmd_autorizar(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.id != admin():
        return
    if not ctx.args or not ctx.args[0].lstrip("-").isdigit():
        await update.effective_message.reply_text("Uso: /autorizar <chat id>")
        return
    d = _salvos()
    chat = ctx.args[0]
    d["autorizados"][chat] = d["pedidos"].get(chat, "?")
    _salvar(d)
    await update.effective_message.reply_text(f"✅ {d['autorizados'][chat]} ({chat}) liberado.")
    try:
        await ctx.bot.send_message(int(chat), "✅ Acesso liberado! Mande /start para ver o que eu faço.")
    except TelegramError:
        log.warning("could not notify %s", chat)


async def cmd_revogar(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.id != admin():
        return
    if not ctx.args:
        lista = _salvos()["autorizados"]
        await update.effective_message.reply_text(
            "Liberados: "
            + (", ".join(f"{v} ({k})" for k, v in lista.items()) or "nenhum")
            + "\nUso: /revogar <chat id>"
        )
        return
    d = _salvos()
    removido = d["autorizados"].pop(ctx.args[0], None)
    _salvar(d)
    await update.effective_message.reply_text(
        f"🚫 {removido} ({ctx.args[0]}) removido."
        if removido
        else "Esse ID não estava liberado (os do .env só saem editando o .env)."
    )


async def digitando(update: Update, ctx: ContextTypes.DEFAULT_TYPE, fim: asyncio.Event):
    while not fim.is_set():
        await ctx.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)
        try:
            await asyncio.wait_for(fim.wait(), timeout=4)
        except TimeoutError:
            pass


async def perguntar(update: Update, ctx: ContextTypes.DEFAULT_TYPE, pergunta: str):
    agente: Agente = ctx.application.bot_data["agente"]
    aviso = await update.effective_message.reply_text("⏳ consultando o satélite…")
    fim = asyncio.Event()
    tarefa = asyncio.create_task(digitando(update, ctx, fim))
    try:
        r = await asyncio.to_thread(agente.perguntar, pergunta, ctx.chat_data.get("anterior"))
    except Exception:
        log.exception("agent failed")
        await aviso.edit_text(
            "⚠️ Não consegui consultar agora (satélite ou IA indisponível). Tente de novo em instantes."
        )
        return
    finally:
        fim.set()
        await tarefa
    ctx.chat_data["anterior"] = r.interaction_id
    log.info("answered in %ss with %s: %s", r.segundos, r.modelo, [c["ferramenta"] for c in r.chamadas])
    await aviso.delete()
    for legenda, png in r.anexos:
        await update.effective_message.reply_photo(png, caption=legenda)
    await responder_texto(update, r.texto)


async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await autorizado(update, ctx):
        await responder_texto(update, AJUDA)


async def cmd_novo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await autorizado(update, ctx):
        ctx.chat_data.pop("anterior", None)
        await update.effective_message.reply_text("🧹 Conversa reiniciada.")


async def ao_texto(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if await autorizado(update, ctx):
        await perguntar(update, ctx, update.effective_message.text)


async def ao_arquivo(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await autorizado(update, ctx):
        return
    doc = update.effective_message.document
    sufixo = Path(doc.file_name or "").suffix.lower()
    if sufixo not in (".kml", ".kmz", ".geojson", ".json", ".gpkg"):
        await update.effective_message.reply_text("Envie o contorno em KML, KMZ, GeoJSON ou GeoPackage.")
        return
    if (doc.file_size or 0) > MAX_ARQUIVO:
        await update.effective_message.reply_text("Arquivo grande demais (máx. 5 MB).")
        return
    with tempfile.TemporaryDirectory() as tmp:
        caminho = Path(tmp) / f"talhao{sufixo}"
        await (await doc.get_file()).download_to_drive(caminho)
        try:
            lidos = geometria.carregar_arquivo(caminho)
        except Exception as e:  # noqa: BLE001 - any parse error goes back to the user
            await update.effective_message.reply_text(f"Não consegui ler o arquivo: {e}")
            return
    if not lidos:
        await update.effective_message.reply_text("Não achei nenhum polígono no arquivo.")
        return
    import ee

    registro = ctx.application.bot_data["agente"].registro
    nomes = []
    for nome, geom in lidos[:10]:
        registro.adicionar(Talhao(nome, ee.Geometry(geom), "telegram"))
        nomes.append(nome)
    await update.effective_message.reply_text(f"📥 Recebi {len(nomes)} talhão(ões): {', '.join(nomes)}")
    await perguntar(update, ctx, f"Acabei de enviar o talhão {nomes[0]}. Como ele está na safra atual?")


async def ao_local(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await autorizado(update, ctx):
        return
    loc = update.effective_message.location
    registro = ctx.application.bot_data["agente"].registro
    n = 1 + sum(1 for t in registro.talhoes.values() if t.origem == "pino")
    nome = f"pino-{n}"
    registro.adicionar(Talhao(nome, geometria.de_ponto(loc.longitude, loc.latitude, RAIO_PINO_M), "pino", area_ha=7.1))
    await update.effective_message.reply_text(
        f"📍 Usando um círculo de {RAIO_PINO_M} m em volta do ponto, como talhão “{nome}”."
    )
    await perguntar(
        update, ctx, f"Acabei de enviar a localização {nome}. O que dá para dizer dessa área na safra atual?"
    )


async def cmd_listar_fazendas(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await autorizado(update, ctx):
        return
    reg = ctx.application.bot_data["agente"].registro
    reg.todos()  # reload if the files changed
    if not reg.fazendas:
        await update.effective_message.reply_text("Nenhuma fazenda cadastrada.")
        return
    linhas = ["🏡 *Fazendas cadastradas*"]
    for f in reg.fazendas.values():
        n = len(reg.talhoes_da_fazenda(f))
        linhas.append(
            f"• *{f.id}* · {f.nome} · {f.area_ha:,.0f} ha · {f.municipio or '?'} · {n} talhões".replace(",", ".")
        )
    avulsos = [t for t in reg.todos() if not t.fazenda]
    if avulsos:
        linhas.append(
            f"• _sem fazenda_: {len(avulsos)} talhões ({', '.join(t.nome for t in avulsos[:8])}{'…' if len(avulsos) > 8 else ''})"
        )
    linhas.append("\nUse /listar\\_talhoes F1 ou /relatorio F1")
    await responder_texto(update, "\n".join(linhas))


async def cmd_listar_talhoes(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await autorizado(update, ctx):
        return
    reg = ctx.application.bot_data["agente"].registro
    if not ctx.args:
        await responder_texto(
            update, "Uso: /listar\\_talhoes <id da fazenda>, ex. /listar\\_talhoes F1 (veja /listar\\_fazendas)"
        )
        return
    try:
        f = reg.fazenda(" ".join(ctx.args))
    except KeyError as e:
        await update.effective_message.reply_text(str(e).strip("'\""))
        return
    talhoes = reg.talhoes_da_fazenda(f)
    linhas = [f"🌱 *{f.nome}* ({f.id}) · {len(talhoes)} talhões"]
    for t in talhoes:
        n = re.findall(r"\d+", t.nome)
        curto = f"T{n[0]}" if n else t.nome
        linhas.append(f"• {curto} · {t.area_ha:.0f} ha · {t.uso_esperado or '?'}")
    linhas.append(f"\nRelatório de um talhão: /relatorio T1 {f.id}")
    for i in range(0, len(linhas), 40):  # Telegram caps messages at 4096 chars
        await responder_texto(update, "\n".join(linhas[i : i + 40]))


async def cmd_relatorio(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if not await autorizado(update, ctx):
        return
    args = list(ctx.args or [])
    if not args:
        await responder_texto(
            update,
            "Uso: /relatorio F1 (fazenda) ou /relatorio T20 F1 (talhão). Opcional: safra, ex. /relatorio F1 2024/25",
        )
        return
    safra = args.pop() if re.fullmatch(r"\d{4}/\d{2}", args[-1]) else ultima_safra_completa()
    alvo = " ".join(args)
    agente = ctx.application.bot_data["agente"]
    aviso = await update.effective_message.reply_text(
        f"⏳ montando o relatório de {alvo} (safra {safra})… a primeira vez de uma área leva até ~1 min"
    )
    fim = asyncio.Event()
    tarefa = asyncio.create_task(digitando(update, ctx, fim))
    try:
        texto, anexos, _ = await asyncio.to_thread(relatorio, agente.registro, alvo, safra, agente)
    except KeyError as e:
        await aviso.edit_text(str(e).strip("'\""))
        return
    except Exception:
        log.exception("report failed")
        await aviso.edit_text("⚠️ Não consegui montar o relatório agora. Tente de novo em instantes.")
        return
    finally:
        fim.set()
        await tarefa
    await aviso.delete()
    for legenda, png in anexos:
        await update.effective_message.reply_photo(png, caption=legenda)
    await responder_texto(update, texto)


COMANDOS = [
    BotCommand("start", "o que o bot faz"),
    BotCommand("listar_fazendas", "fazendas cadastradas e seus IDs"),
    BotCommand("listar_talhoes", "talhões de uma fazenda: /listar_talhoes F1"),
    BotCommand("relatorio", "relatório: /relatorio F1 ou /relatorio T20 F1 [safra]"),
    BotCommand("novo", "começar uma conversa nova"),
]


async def ao_iniciar(app: Application):
    await app.bot.set_my_commands(COMANDOS)  # the "/" menu in Telegram


def main():
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines include the bot token in the URL
    sentinela.iniciar()
    agente = Agente()
    agente.registro.carregar_campo()
    log.info(
        "fields loaded: %s; allowed chats: %s", sorted(agente.registro.talhoes), permitidos() or "none (setup mode)"
    )

    # connecting to api.telegram.org took 7–10 s from home (2026-10-17); the 5 s defaults abort at startup
    app = (
        Application.builder()
        .token(os.environ["TELEGRAM_BOT_TOKEN"].strip())
        .concurrent_updates(True)
        .connect_timeout(30)
        .read_timeout(30)
        .write_timeout(60)
        .pool_timeout(30)
        .get_updates_connect_timeout(30)
        .get_updates_read_timeout(40)
        .post_init(ao_iniciar)
        .build()
    )
    app.bot_data["agente"] = agente
    app.add_handler(CommandHandler(["start", "ajuda"], cmd_start))
    app.add_handler(CommandHandler("novo", cmd_novo))
    app.add_handler(CommandHandler("listar_fazendas", cmd_listar_fazendas))
    app.add_handler(CommandHandler("listar_talhoes", cmd_listar_talhoes))
    app.add_handler(CommandHandler("relatorio", cmd_relatorio))
    app.add_handler(CommandHandler("autorizar", cmd_autorizar))
    app.add_handler(CommandHandler("revogar", cmd_revogar))
    app.add_handler(MessageHandler(filters.Document.ALL, ao_arquivo))
    app.add_handler(MessageHandler(filters.LOCATION, ao_local))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, ao_texto))
    app.run_polling(allowed_updates=Update.ALL_TYPES, bootstrap_retries=5)


if __name__ == "__main__":
    main()
