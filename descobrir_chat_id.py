"""Confere o token e lista os chats que já falaram com o bot (para achar o CHAT_ID).

Antes de rodar: mande /start para o seu bot no Telegram
(ou adicione o bot num grupo e mande qualquer mensagem lá).
"""

from telegram_api import TelegramError, info_do_bot, ultimas_atualizacoes


def main():
    try:
        bot = info_do_bot()
    except TelegramError as e:
        print(f"❌ Token inválido ou ausente: {e}")
        return

    print(f"✅ Token OK — bot: {bot['first_name']} (@{bot['username']})\n")

    chats = {}
    for upd in ultimas_atualizacoes():
        msg = upd.get("message") or upd.get("channel_post") or upd.get("my_chat_member") or {}
        chat = msg.get("chat")
        if chat:
            nome = chat.get("title") or chat.get("first_name") or chat.get("username")
            chats[chat["id"]] = (chat["type"], nome)

    if not chats:
        print("Nenhum chat encontrado ainda.")
        print(f"→ Abra t.me/{bot['username']}, toque em INICIAR (/start) e rode este script de novo.")
        return

    print("Chats encontrados (copie o ID para TELEGRAM_CHAT_ID no .env):")
    for chat_id, (tipo, nome) in chats.items():
        print(f"  {chat_id:>16}  [{tipo}]  {nome}")


if __name__ == "__main__":
    main()
