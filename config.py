"""Configurações do bot. Valores sensíveis ficam no .env."""

import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CANAL_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
# Seu ID de usuário no Telegram: só ele pode cadastrar ofertas e recebe os avisos.
ADMIN_ID = int(os.getenv("TELEGRAM_ADMIN_ID", "0").strip() or 0)
# Chave da API da Anthropic (IA que escreve título/subtítulo). O SDK lê direto do ambiente.
IA_CONFIGURADA = bool(os.getenv("ANTHROPIC_API_KEY", "").strip())

DB_PATH = BASE_DIR / "ofertas.db"
FUSO = ZoneInfo("America/Sao_Paulo")

INTERVALO_MINUTOS = 15   # de quanto em quanto tempo posta uma oferta
MAX_TENTATIVAS = 3       # falhas de envio seguidas até marcar a oferta como 'erro'

# Categoria -> emoji que vai na frente do título.
# Para criar/alterar categorias, edite aqui e reinicie o bot.
CATEGORIAS = {
    "moda": "👕",
    "casa": "🏠",
    "tech": "📱",
    "beleza": "💄",
    "games": "🎮",
    "mercado": "🛒",
    "outros": "🔥",
}

EMOJI_PRECO = "🔥"  # emoji ao lado do preço "Por"
