"""Funções básicas para conversar com a API de Bots do Telegram."""

import os

import requests
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()


class TelegramError(Exception):
    pass


def _chamar(metodo: str, **params) -> dict:
    """Chama um método da Bot API (ex.: sendMessage) e devolve o 'result'."""
    if not TOKEN:
        raise TelegramError("TELEGRAM_BOT_TOKEN não definido no arquivo .env")

    url = f"https://api.telegram.org/bot{TOKEN}/{metodo}"
    resp = requests.post(url, data=params, timeout=30)
    dados = resp.json()
    if not dados.get("ok"):
        raise TelegramError(f"{metodo} falhou: {dados.get('description')}")
    return dados["result"]


def info_do_bot() -> dict:
    return _chamar("getMe")


def ultimas_atualizacoes() -> list:
    return _chamar("getUpdates")


def enviar_texto(texto: str, chat_id: str | None = None) -> dict:
    return _chamar(
        "sendMessage",
        chat_id=chat_id or CHAT_ID,
        text=texto,
        parse_mode="HTML",
        link_preview_options='{"is_disabled": true}',
    )


def enviar_foto(foto_url: str, legenda: str, chat_id: str | None = None) -> dict:
    # Legenda de foto no Telegram tem limite de 1024 caracteres.
    return _chamar(
        "sendPhoto",
        chat_id=chat_id or CHAT_ID,
        photo=foto_url,
        caption=legenda,
        parse_mode="HTML",
    )
