"""Envia ofertas de exemplo para o TELEGRAM_CHAT_ID configurado no .env."""

from oferta import Oferta
from telegram_api import CHAT_ID, TelegramError, enviar_foto, enviar_texto

OFERTAS_TESTE = [
    Oferta(
        titulo="Peita da Mash",
        subtitulo="38 conto cada",
        produto="Kit 2 Camisetas Raglan Manga Curta Masculina Mash",
        preco_de=200,
        preco_por=76,
        cupom="resgate o cupom de R$15 OFF",
        link="https://meli.la/1zFpG1U",
        foto_url="https://picsum.photos/seed/japa1/800/800",
    ),
    Oferta(
        titulo="Pra deixar a pia mais organizada",
        produto="Escorredor Louça Pratos Organizador Suspenso 65x26x80cm",
        preco_de=323,
        preco_por=80,
        link="https://meli.la/25WtqKX",
        foto_url="https://picsum.photos/seed/japa2/800/800",
    ),
]


def main():
    if not CHAT_ID:
        print("❌ TELEGRAM_CHAT_ID vazio no .env. Rode antes: python descobrir_chat_id.py")
        return

    for oferta in OFERTAS_TESTE:
        texto = oferta.mensagem()
        try:
            if oferta.foto_url:
                enviar_foto(oferta.foto_url, texto)
            else:
                enviar_texto(texto)
            print(f"✅ Enviada: {oferta.titulo}")
        except TelegramError as e:
            # Se a foto falhar (URL fora do ar etc.), manda só o texto
            print(f"⚠️ Foto falhou ({e}); enviando só texto...")
            enviar_texto(texto)
            print(f"✅ Enviada (sem foto): {oferta.titulo}")


if __name__ == "__main__":
    main()
