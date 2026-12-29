"""Bot Japa Ofertas.

- Recebe ofertas no privado (só do admin), mostra prévia e coloca na fila (SQLite).
- A cada INTERVALO_MINUTOS posta a próxima oferta pendente no canal.

Rodar:  .venv\\Scripts\\python.exe bot.py
Parar:  Ctrl+C
"""

import logging
import sqlite3
import sys
import uuid
from dataclasses import replace
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import db
from cadastro import (
    AJUDA_CORRECAO,
    INSTRUCOES,
    ErroCadastro,
    ajuda_manual,
    aplicar_correcao,
    extrair_link,
    ler_campos,
    montar_ia,
    montar_manual,
    preparar,
)
from config import ADMIN_ID, CANAL_ID, FUSO, IA_CONFIGURADA, INTERVALO_MINUTOS, MAX_TENTATIVAS, TOKEN
from verificador import EXPIRADA, verificar

sys.stdout.reconfigure(encoding="utf-8")  # emojis no terminal do Windows
sys.stderr.reconfigure(encoding="utf-8")
logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("japaofertas")

ESTADO_FILA_VAZIA = "fila_vazia_avisada"


def _data_local(iso_utc: str | None) -> str:
    if not iso_utc:
        return "-"
    return datetime.fromisoformat(iso_utc).astimezone(FUSO).strftime("%d/%m %H:%M")


def _eh_admin(update: Update) -> bool:
    return bool(ADMIN_ID) and update.effective_user is not None and update.effective_user.id == ADMIN_ID


async def avisar_admin(context: ContextTypes.DEFAULT_TYPE, texto: str) -> bool:
    """Manda mensagem no seu privado. Devolve True se conseguiu."""
    if not ADMIN_ID:
        return False
    try:
        await context.bot.send_message(ADMIN_ID, texto, parse_mode=ParseMode.HTML)
        return True
    except TelegramError as e:
        log.warning("Não consegui avisar o admin: %s", e)
        return False


async def enviar_instrucoes(bot, chat_id: int, cabecalho: str = ""):
    """Manda como cadastrar uma oferta."""
    texto = f"{cabecalho}\n\n{INSTRUCOES}" if cabecalho else INSTRUCOES
    await bot.send_message(chat_id, texto, parse_mode=ParseMode.HTML)


async def ao_iniciar(app: Application):
    """Roda uma vez quando o bot liga: manda a mensagem base no seu privado."""
    if not ADMIN_ID:
        return
    pendentes = db.contagem_por_status().get(db.PENDENTE, 0)
    cabecalho = (
        f"🤖 <b>Japa Ofertas ligado!</b>\n"
        f"Postando 1 oferta a cada {INTERVALO_MINUTOS} min em {CANAL_ID}.\n"
        f"⏳ Ofertas pendentes na fila: {pendentes}"
    )
    if not IA_CONFIGURADA:
        cabecalho += "\n⚠️ IA desligada: falta ANTHROPIC_API_KEY no .env (vou montar os anúncios sem ela)."
    try:
        await enviar_instrucoes(app.bot, ADMIN_ID, cabecalho)
    except TelegramError as e:
        log.warning("Não consegui mandar a mensagem inicial: %s", e)


# ---------------------------------------------------------------- comandos

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if _eh_admin(update):
        await enviar_instrucoes(context.bot, uid)
    else:
        await update.message.reply_text(
            f"Seu ID do Telegram é: <code>{uid}</code>\n\n"
            "Se você é o dono do bot, coloque esse número em TELEGRAM_ADMIN_ID no .env "
            "e reinicie o bot.",
            parse_mode=ParseMode.HTML,
        )


async def cmd_fila(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _eh_admin(update):
        return
    cont = db.contagem_por_status()
    linhas = [
        "<b>Fila de ofertas</b>",
        f"⏳ Pendentes: {cont.get(db.PENDENTE, 0)}",
        f"✅ Postadas: {cont.get(db.POSTADA, 0)}",
        f"⌛ Expiradas: {cont.get(db.EXPIRADA, 0)}",
        f"❗ Com erro: {cont.get(db.ERRO, 0)}",
    ]
    proximas = db.listar_pendentes(5)
    if proximas:
        linhas += ["", "<b>Próximas:</b>"]
        for i, o in enumerate(proximas, 1):
            estrela = "⭐ " if o.prioridade else ""
            linhas.append(f"{i}. {estrela}{o.emoji} {o.titulo} (#{o.id})")
    await update.message.reply_text("\n".join(linhas), parse_mode=ParseMode.HTML)


# ---------------------------------------------------------------- cadastro

def _aviso_duplicada(link: str) -> str | None:
    existente = db.buscar_por_link(link)
    if not existente:
        return None
    if existente["status"] == db.POSTADA:
        quando = f"foi postado em {_data_local(existente['postada_em'])}"
    else:
        quando = f"já está cadastrado como <b>{existente['status']}</b> (desde {_data_local(existente['criada_em'])})"
    return f"⚠️ Esse link {quando}. Oferta #{existente['id']}. Não cadastrei de novo."


def _rascunhos(context: ContextTypes.DEFAULT_TYPE) -> dict:
    """Prévias prontas, esperando ✅/✏️/❌."""
    return context.bot_data.setdefault("rascunhos", {})


def _pedidos(context: ContextTypes.DEFAULT_TYPE) -> dict:
    """Ofertas já lidas, esperando você escolher manual ou IA (e, no manual, o seu texto)."""
    return context.bot_data.setdefault("pedidos", {})


VENCIDA = "Essa oferta não vale mais (o bot foi reiniciado?). Mande de novo."


async def _mostrar_previa(msg, context: ContextTypes.DEFAULT_TYPE, oferta, chave: str, aviso: str = ""):
    """Manda a prévia com os botões e guarda o rascunho.
    Se a foto veio da página (URL), passa a usar a cópia que o Telegram guardou (file_id)."""
    cabecalho = "👀 <b>Prévia</b>: é assim que vai sair no canal" + (" (⭐ prioritária)" if oferta.prioridade else "")
    if aviso:
        cabecalho = f"{aviso}\n\n{cabecalho}"
    botoes = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Confirmar", callback_data=f"ok:{chave}"),
        InlineKeyboardButton("✏️ Corrigir", callback_data=f"ed:{chave}"),
        InlineKeyboardButton("❌ Cancelar", callback_data=f"no:{chave}"),
    ]])
    await msg.reply_text(cabecalho, parse_mode=ParseMode.HTML)
    enviada = await msg.reply_photo(oferta.foto, caption=oferta.mensagem(), parse_mode=ParseMode.HTML, reply_markup=botoes)
    _rascunhos(context)[chave] = replace(oferta, foto=enviada.photo[-1].file_id)


async def _previa_ou_erro(msg, context: ContextTypes.DEFAULT_TYPE, oferta, aviso: str = ""):
    try:
        await _mostrar_previa(msg, context, oferta, uuid.uuid4().hex[:12], aviso)
    except TelegramError as e:
        log.warning("Prévia falhou: %s", e)
        await msg.reply_text(f"❌ Não consegui mostrar a foto do produto ({e}).\nMande a foto junto com o link.")


async def cadastrar(update: Update, context: ContextTypes.DEFAULT_TYPE, texto: str, foto_id: str = ""):
    """Lê a oferta e pergunta: manual ou IA?"""
    msg = update.message
    context.user_data.pop("corrigindo", None)
    context.user_data.pop("escrevendo", None)

    link = extrair_link(texto)
    if not link:
        await msg.reply_text("❌ Não achei o link da oferta na mensagem.\n\n" + INSTRUCOES, parse_mode=ParseMode.HTML)
        return
    aviso = _aviso_duplicada(link)  # checa antes de gastar com a IA
    if aviso:
        await msg.reply_text(aviso, parse_mode=ParseMode.HTML)
        return

    await context.bot.send_chat_action(msg.chat_id, ChatAction.TYPING)
    aguarde = await msg.reply_text("⏳ Lendo a oferta...")
    try:
        pedido = await preparar(texto, foto_id)
    except ErroCadastro as e:
        await aguarde.edit_text(f"❌ {e}")
        return

    chave = uuid.uuid4().hex[:12]
    _pedidos(context)[chave] = pedido
    botoes = InlineKeyboardMarkup([[
        InlineKeyboardButton("✍️ Manual", callback_data=f"mn:{chave}"),
        InlineKeyboardButton("🤖 Pela IA", callback_data=f"ia:{chave}"),
    ]])
    pergunta = "Anúncio <b>manual</b> ou <b>pela IA</b>?"
    if not IA_CONFIGURADA:
        pergunta += "\n(⚠️ IA desligada: pela IA, monto sem ela, com o nome do produto como título.)"
    await aguarde.edit_text(pergunta, parse_mode=ParseMode.HTML, reply_markup=botoes)


async def escolher_modo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Botões ✍️ Manual / 🤖 Pela IA."""
    query = update.callback_query
    if not _eh_admin(update):
        await query.answer()
        return
    await query.answer()
    acao, chave = query.data.split(":", 1)
    pedido = _pedidos(context).get(chave)
    if pedido is None:
        await query.edit_message_text(VENCIDA)
        return

    if acao == "mn":
        context.user_data.pop("corrigindo", None)
        context.user_data["escrevendo"] = chave
        await query.edit_message_text(ajuda_manual(pedido), parse_mode=ParseMode.HTML)
        return

    # IA
    _pedidos(context).pop(chave, None)
    if context.user_data.get("escrevendo") == chave:
        context.user_data.pop("escrevendo", None)
    await query.edit_message_text("🤖 Montando o anúncio com a IA...")
    await context.bot.send_chat_action(query.message.chat_id, ChatAction.TYPING)
    try:
        montagem = await montar_ia(pedido)
    except ErroCadastro as e:
        await query.edit_message_text(f"❌ {e}")
        return
    await query.edit_message_text("🤖 Anúncio montado pela IA:")
    await _previa_ou_erro(query.message, context, montagem.oferta, montagem.aviso)


async def receber_foto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    await cadastrar(update, context, msg.caption or "", msg.photo[-1].file_id)  # maior resolução


async def receber_texto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    texto = msg.text or ""
    chave = context.user_data.get("corrigindo")
    escrevendo = context.user_data.get("escrevendo")
    tem_campos = bool(ler_campos(texto)) and not extrair_link(texto)

    # Resposta ao ✍️ Manual: linhas "campo: valor" sem link novo.
    if escrevendo and tem_campos:
        pedido = _pedidos(context).get(escrevendo)
        if pedido is None:
            context.user_data.pop("escrevendo", None)
            await msg.reply_text(VENCIDA)
            return
        try:
            oferta = montar_manual(pedido, texto)
        except ErroCadastro as e:
            await msg.reply_text(f"❌ {e}")
            return
        context.user_data.pop("escrevendo", None)
        _pedidos(context).pop(escrevendo, None)
        await _previa_ou_erro(msg, context, oferta)
        return

    # Resposta a um ✏️ Corrigir: linhas "campo: valor" sem link novo.
    if chave and tem_campos:
        oferta = _rascunhos(context).get(chave)
        if oferta is None:
            context.user_data.pop("corrigindo", None)
            await msg.reply_text(VENCIDA)
            return
        try:
            nova = aplicar_correcao(oferta, texto)
        except ErroCadastro as e:
            await msg.reply_text(f"❌ {e}")
            return
        context.user_data.pop("corrigindo", None)
        await _mostrar_previa(msg, context, nova, chave)
        return

    if extrair_link(texto):
        await cadastrar(update, context, texto)
    elif escrevendo and escrevendo in _pedidos(context):
        await msg.reply_text(ajuda_manual(_pedidos(context)[escrevendo]), parse_mode=ParseMode.HTML)
    elif chave:
        await msg.reply_text(AJUDA_CORRECAO, parse_mode=ParseMode.HTML)
    else:
        await enviar_instrucoes(context.bot, msg.chat_id)


async def botao_confirmacao(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not _eh_admin(update):
        await query.answer()
        return

    acao, chave = query.data.split(":", 1)
    await query.edit_message_reply_markup(reply_markup=None)

    if acao == "ed":
        await query.answer()
        if chave not in _rascunhos(context):
            await query.message.reply_text(VENCIDA)
            return
        context.user_data.pop("escrevendo", None)
        context.user_data["corrigindo"] = chave
        await query.message.reply_text(AJUDA_CORRECAO, parse_mode=ParseMode.HTML)
        return

    if context.user_data.get("corrigindo") == chave:
        context.user_data.pop("corrigindo", None)
    oferta = _rascunhos(context).pop(chave, None)

    if oferta is None:
        await query.answer()
        await query.message.reply_text(VENCIDA)
        return

    if acao == "no":
        await query.answer("Cancelado")
        await query.message.reply_text("❌ Cancelado. Nada foi para a fila.")
        return

    aviso = _aviso_duplicada(oferta.link)
    if aviso:
        await query.answer()
        await query.message.reply_text(aviso, parse_mode=ParseMode.HTML)
        return

    try:
        oferta_id = db.adicionar(oferta)
    except sqlite3.IntegrityError:
        await query.answer()
        await query.message.reply_text("⚠️ Esse link já está cadastrado. Não cadastrei de novo.")
        return

    db.gravar_estado(ESTADO_FILA_VAZIA, "0")
    posicao = db.posicao_na_fila(oferta_id)
    await query.answer("Na fila!")
    await query.message.reply_text(f"✅ Na fila! Oferta #{oferta_id}, posição {posicao}.")
    log.info("Oferta #%s cadastrada (posição %s)", oferta_id, posicao)


# ---------------------------------------------------------------- loop de postagem

async def ciclo_postagem(context: ContextTypes.DEFAULT_TYPE):
    """Roda a cada INTERVALO_MINUTOS. Posta no máximo UMA oferta por ciclo.
    Ofertas expiradas são puladas no mesmo ciclo (não contam como postagem)."""
    for _ in range(50):
        oferta = db.proxima_pendente()

        if oferta is None:
            if db.ler_estado(ESTADO_FILA_VAZIA) != "1":
                if await avisar_admin(context, "📭 A fila de ofertas acabou. Mande novas ofertas para eu continuar postando."):
                    db.gravar_estado(ESTADO_FILA_VAZIA, "1")
            log.info("Fila vazia")
            return

        checagem = await verificar(oferta.link)
        if checagem.status == EXPIRADA:
            db.marcar_expirada(oferta.id, checagem.motivo)
            log.info("Oferta #%s expirada: %s", oferta.id, checagem.motivo)
            await avisar_admin(
                context,
                f"⌛ Oferta #{oferta.id} <b>{oferta.titulo}</b> expirou e não foi postada.\n"
                f"Motivo: {checagem.motivo}\n{oferta.link}",
            )
            continue
        if checagem.motivo:
            log.info("Oferta #%s: checagem inconclusiva (%s). Postando mesmo assim.", oferta.id, checagem.motivo)

        try:
            enviada = await context.bot.send_photo(
                CANAL_ID, oferta.foto, caption=oferta.mensagem(), parse_mode=ParseMode.HTML
            )
        except TelegramError as e:
            virou_erro = db.registrar_falha(oferta.id, str(e), MAX_TENTATIVAS)
            if virou_erro:
                log.error("Oferta #%s marcada como ERRO após %s falhas: %s", oferta.id, MAX_TENTATIVAS, e)
                await avisar_admin(
                    context,
                    f"❗ Oferta #{oferta.id} <b>{oferta.titulo}</b> falhou {MAX_TENTATIVAS}x e foi marcada como erro.\n"
                    f"Último erro: {e}",
                )
            else:
                log.warning("Falha ao postar oferta #%s (tento de novo no próximo ciclo): %s", oferta.id, e)
            return

        db.marcar_postada(oferta.id, enviada.message_id)
        log.info("Oferta #%s postada: %s", oferta.id, oferta.titulo)
        return


# ---------------------------------------------------------------- inicialização

def main():
    faltando = [n for n, v in [("TELEGRAM_BOT_TOKEN", TOKEN), ("TELEGRAM_CHAT_ID", CANAL_ID)] if not v]
    if faltando:
        sys.exit(f"Preencha no .env: {', '.join(faltando)}")
    if not ADMIN_ID:
        log.warning("TELEGRAM_ADMIN_ID vazio: ninguém consegue cadastrar ofertas. "
                    "Mande /start para o bot para descobrir seu ID.")

    db.iniciar()

    app = Application.builder().token(TOKEN).post_init(ao_iniciar).build()
    privado = filters.ChatType.PRIVATE
    admin = filters.User(user_id=ADMIN_ID) if ADMIN_ID else filters.User(user_id=[])

    app.add_handler(CommandHandler(["start", "ajuda", "formato"], cmd_start, filters=privado))
    app.add_handler(CommandHandler("fila", cmd_fila, filters=privado))
    app.add_handler(MessageHandler(privado & admin & filters.PHOTO, receber_foto))
    app.add_handler(MessageHandler(privado & admin & filters.TEXT & ~filters.COMMAND, receber_texto))
    app.add_handler(CallbackQueryHandler(escolher_modo, pattern=r"^(mn|ia):"))
    app.add_handler(CallbackQueryHandler(botao_confirmacao, pattern=r"^(ok|no|ed):"))

    # "Posta já ao ligar": um ciclo imediato + repetição a cada INTERVALO_MINUTOS.
    # (São dois agendamentos porque o APScheduler pula o 1º disparo de um agendamento
    # repetitivo se ele "venceu" enquanto o bot ainda estava conectando.)
    # misfire_grace_time=None: ciclo atrasado (PC ocupado etc.) roda mesmo assim em vez de
    # ser descartado. coalesce: vários atrasados viram um só.
    opcoes = {"misfire_grace_time": None, "coalesce": True}
    intervalo = INTERVALO_MINUTOS * 60
    app.job_queue.run_once(ciclo_postagem, when=1, name="postagem-inicial", job_kwargs=opcoes)
    app.job_queue.run_repeating(ciclo_postagem, interval=intervalo, first=intervalo, name="postagem", job_kwargs=opcoes)

    log.info("Bot rodando. Postando 1 oferta a cada %s min no %s. Ctrl+C para parar.", INTERVALO_MINUTOS, CANAL_ID)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
