"""Transforma o que você manda no privado do bot numa Oferta pronta.

Jeitos de mandar:
  1. Mercado Livre: só o link (e, se quiser, extras em texto livre: cupom, outro preço...).
     O bot pega nome, preço do Pix, preço antigo e foto da página.
  2. Amazon / Shopee / outros: foto + texto livre com nome, preço e link.

Depois o bot pergunta: anúncio manual ou pela IA?
  - IA: ela escreve título, subtítulo e categoria. Se falhar, o bot monta sem IA.
  - Manual: o bot mostra o que pegou da página e você escreve com 'campo: valor'.
Na prévia, dá para corrigir com 'campo: valor' (botão ✏️ Corrigir).
"""

import logging
import re
import unicodedata
from dataclasses import dataclass, replace
from html import escape

from config import CATEGORIAS
from extrator import DadosProduto, eh_mercado_livre, extrair
from oferta import LIMITE_LEGENDA, Oferta, reais
from redator import ErroIA, redigir

log = logging.getLogger("japaofertas")

INSTRUCOES = """<b>Como cadastrar uma oferta</b>

🛒 <b>Mercado Livre:</b> mande só o link. Se quiser, escreva extras na mesma mensagem:
<code>https://meli.la/1zFpG1U
resgata o cupom de 15 OFF, sai 76</code>

📦 <b>Amazon / Shopee / outros:</b> mande a <b>foto</b> com o texto livre na legenda:
<code>fone jbl tune 520 bluetooth
de 299 por 199
cupom JBL10
https://amzn.to/xxxx</code>

Depois eu pergunto: <b>✍️ Manual</b> (você escreve título, subtítulo e categoria) ou <b>🤖 IA</b> (ela escreve).
Você confere na prévia e pode ✏️ corrigir.
Escreva "prioridade" no texto para a oferta furar a fila."""

_LISTA_CATEGORIAS = ", ".join(f"{nome} {emoji}" for nome, emoji in CATEGORIAS.items())

AJUDA_CORRECAO = """✏️ <b>O que você quer mudar?</b> Responda com <code>campo: valor</code>, um por linha:

<code>titulo: Peita da Mash
sub: 38 conto cada
por: 76</code>

Campos: titulo, sub, produto, de, por, cupom, categoria, prioridade.
Para apagar um campo opcional (sub, de, cupom), use <code>-</code>, ex.: <code>cupom: -</code>
Categorias: """ + _LISTA_CATEGORIAS

# nome aceito no texto -> campo interno
_APELIDOS = {
    "categoria": "categoria", "cat": "categoria",
    "titulo": "titulo",
    "sub": "subtitulo", "subtitulo": "subtitulo",
    "produto": "produto",
    "de": "preco_de",
    "por": "preco_por",
    "cupom": "cupom",
    "link": "link",
    "prioridade": "prioridade",
}
_APAGAVEIS = {"subtitulo", "preco_de", "cupom"}


class ErroCadastro(Exception):
    pass


@dataclass
class Montagem:
    oferta: Oferta
    aviso: str = ""   # ex.: "a IA falhou, montei sem ela"


@dataclass
class Pedido:
    """Oferta recebida e já lida (link, dados da página, foto), esperando você
    escolher entre manual e IA."""
    texto: str                   # sua mensagem original (com o link)
    link: str
    dados: DadosProduto | None   # o que veio da página (só Mercado Livre)
    foto: str                    # file_id da sua foto ou URL da foto da página


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def _preco(texto: str, campo: str) -> float:
    """Aceita '200', 'R$ 199,90', '1.299,90', '76.5'."""
    limpo = re.sub(r"[^\d,.]", "", texto)
    if "," in limpo:                       # formato brasileiro
        limpo = limpo.replace(".", "").replace(",", ".")
    try:
        valor = float(limpo)
    except ValueError:
        raise ErroCadastro(f"Preço inválido em '{campo}': {texto}")
    if valor <= 0:
        raise ErroCadastro(f"Preço precisa ser maior que zero em '{campo}'.")
    return valor


def extrair_link(texto: str) -> str | None:
    achado = re.search(r"https?://\S+", texto or "")
    if not achado:
        return None
    # tira pontuação colada no fim e a barra final (mesmo formato que o banco usa)
    return achado.group(0).rstrip(".,;)]}>!?").rstrip("/")


def ler_campos(texto: str) -> dict[str, str]:
    """Linhas no formato 'campo: valor'. Ignora o resto."""
    campos: dict[str, str] = {}
    for linha in (texto or "").splitlines():
        if ":" not in linha:
            continue
        chave, valor = linha.split(":", 1)
        chave = _sem_acento(chave.strip().lower())
        if chave in _APELIDOS and valor.strip():
            campos[_APELIDOS[chave]] = valor.strip()
    return campos


def _validar(oferta: Oferta) -> Oferta:
    if oferta.preco_por is None:
        raise ErroCadastro("Não achei o preço. Escreva o preço, ex.: por: 199")
    if oferta.preco_de is not None and oferta.preco_de <= oferta.preco_por:
        oferta = replace(oferta, preco_de=None)   # 'de' menor que 'por' não faz sentido
    if oferta.categoria not in CATEGORIAS:
        oferta = replace(oferta, categoria="outros")
    if len(oferta.mensagem()) > LIMITE_LEGENDA:
        raise ErroCadastro(
            f"O post ficou com mais de {LIMITE_LEGENDA} caracteres (limite do Telegram). Encurte o texto."
        )
    return oferta


def _sem_ia(dados: DadosProduto | None, texto: str, link: str, foto: str, motivo: str) -> Montagem:
    """Plano B quando a IA falha: nome do produto vira título, sem subtítulo, categoria 'outros'.
    Se você escreveu 'campo: valor', esses campos são usados."""
    campos = ler_campos(texto)
    produto = campos.get("produto") or (dados.nome if dados else "")
    if not produto:
        raise ErroCadastro(
            f"A IA falhou ({motivo}) e sem ela não consigo entender o texto livre.\n"
            "Tente de novo daqui a pouco, ou mande com campos: produto: ..., por: ..."
        )
    preco_por = _preco(campos["preco_por"], "por") if "preco_por" in campos else (dados.preco_por if dados else None)
    preco_de = _preco(campos["preco_de"], "de") if "preco_de" in campos else (dados.preco_de if dados else None)
    categoria = _sem_acento(campos.get("categoria", "outros").lower())
    oferta = Oferta(
        categoria=categoria,
        titulo=campos.get("titulo", produto),
        subtitulo=campos.get("subtitulo", ""),
        produto=produto,
        preco_por=preco_por,
        preco_de=preco_de,
        cupom=campos.get("cupom", ""),
        link=link,
        foto=foto,
        prioridade="prioridade" in _sem_acento(texto.lower()),
    )
    return Montagem(_validar(oferta), aviso=f"⚠️ A IA falhou ({motivo}). Montei sem ela: confira e corrija se precisar.")


async def preparar(texto: str, foto_file_id: str = "") -> Pedido:
    """Lê a oferta (link, dados da página e foto). Ainda não escreve o anúncio."""
    link = extrair_link(texto)
    if not link:
        raise ErroCadastro("Faltou o link da oferta.")

    dados = await extrair(link)
    if dados is None and not foto_file_id:
        if eh_mercado_livre(link):
            raise ErroCadastro(
                "Não consegui ler esse link do Mercado Livre (o produto pode ter saído do ar).\n"
                "Mande a foto do produto com nome, preço e link na legenda."
            )
        raise ErroCadastro(
            "Desse site eu não consigo puxar os dados sozinho (Amazon/Shopee bloqueiam robôs).\n"
            "Mande a foto do produto com nome, preço e link na legenda."
        )

    # Sua foto tem prioridade; senão usa a da página.
    foto = foto_file_id or (dados.foto_url if dados else "")
    if not foto:
        raise ErroCadastro("Não achei a foto do produto na página. Mande a foto junto com o link.")
    return Pedido(texto=texto, link=link, dados=dados, foto=foto)


async def montar_ia(pedido: Pedido) -> Montagem:
    texto, link, dados, foto = pedido.texto, pedido.link, pedido.dados, pedido.foto
    texto_usuario = texto.replace(link, "").strip()
    try:
        ia = await redigir(dados, texto_usuario)
    except ErroIA as e:
        log.warning("IA falhou: %s", e)
        motivo = str(e) if "ANTHROPIC_API_KEY" in str(e) else str(e).split(":")[0]
        return _sem_ia(dados, texto, link, foto, motivo=motivo)

    oferta = Oferta(
        categoria=ia.categoria,
        titulo=ia.titulo,
        subtitulo=ia.subtitulo,
        produto=ia.produto or (dados.nome if dados else ""),
        preco_por=ia.preco_por,
        preco_de=ia.preco_de,
        cupom=ia.cupom,
        link=link,
        foto=foto,
        prioridade=ia.prioridade,
    )
    return Montagem(_validar(oferta))


# ---------------------------------------------------------------- modo manual

def ajuda_manual(pedido: Pedido) -> str:
    """Mostra o que o bot já pegou e o que falta você escrever."""
    dados = pedido.dados
    linhas = ["✍️ <b>Anúncio manual</b>", ""]
    if dados:
        linhas.append("📄 <b>Peguei da página:</b>")
        linhas.append(f"produto: {escape(dados.nome)}")
        if dados.preco_de:
            linhas.append(f"de: {reais(dados.preco_de)}")
        linhas.append(f"por: {reais(dados.preco_por)}")
        linhas.append("")
        exemplo = "titulo: Peita da Mash\nsub: 38 conto cada\ncategoria: moda"
        obrigatorios = "titulo"
    else:
        linhas.append("📄 Desse site não consigo puxar dados: escreva também produto e preço.")
        linhas.append("")
        exemplo = ("titulo: Fone brabo\nsub: grave que treme o ônibus\nproduto: Fone JBL Tune 520\n"
                   "de: 299\npor: 199\ncupom: JBL10\ncategoria: tech")
        obrigatorios = "titulo, produto, por"
    linhas += [
        "Responda com <code>campo: valor</code>, um por linha:",
        "",
        f"<code>{escape(exemplo)}</code>",
        "",
        f"Obrigatórios: {obrigatorios}.",
        "Opcionais: sub, de, cupom, categoria, prioridade"
        + (" (e produto/de/por para trocar os da página)." if dados else "."),
        "Categorias: " + _LISTA_CATEGORIAS,
    ]
    return "\n".join(linhas)


def montar_manual(pedido: Pedido, texto: str) -> Oferta:
    """Junta os dados da página (se houver) com o que você escreveu em 'campo: valor'.
    Vale o que está na sua mensagem original e na resposta (a resposta ganha)."""
    dados = pedido.dados
    textos = f"{pedido.texto}\n{texto}"
    base = Oferta(
        categoria="outros",
        titulo="",
        produto=dados.nome if dados else "",
        preco_por=dados.preco_por if dados else None,
        preco_de=dados.preco_de if dados else None,
        link=pedido.link,
        foto=pedido.foto,
        prioridade="prioridade" in _sem_acento(textos.lower()),
    )
    campos = ler_campos(pedido.texto)
    campos.update(ler_campos(texto))
    campos.pop("link", None)

    oferta = _aplicar_campos(base, campos, validar=False)
    faltando = [nome for nome, valor in [("titulo", oferta.titulo), ("produto", oferta.produto),
                                         ("por", oferta.preco_por)] if not valor]
    if faltando:
        raise ErroCadastro("Faltou: " + ", ".join(faltando) + ". Ex.: " + f"{faltando[0]}: ...")
    return _validar(oferta)


# ---------------------------------------------------------------- correção

def aplicar_correcao(oferta: Oferta, texto: str) -> Oferta:
    campos = ler_campos(texto)
    campos.pop("link", None)  # trocar o link = outra oferta; mande de novo
    if not campos:
        raise ErroCadastro("Não entendi a correção. Use campo: valor, ex.: titulo: Peita da Mash")
    return _aplicar_campos(oferta, campos)


def _aplicar_campos(oferta: Oferta, campos: dict[str, str], validar: bool = True) -> Oferta:
    mudancas: dict = {}
    for campo, valor in campos.items():
        apagar = valor == "-"
        if apagar and campo not in _APAGAVEIS:
            nome = {"preco_por": "por", "preco_de": "de", "subtitulo": "sub"}.get(campo, campo)
            raise ErroCadastro(f"O campo '{nome}' não pode ficar vazio.")
        if campo in ("preco_por", "preco_de"):
            mudancas[campo] = None if apagar else _preco(valor, "por" if campo == "preco_por" else "de")
        elif campo == "categoria":
            categoria = _sem_acento(valor.lower())
            if categoria not in CATEGORIAS:
                raise ErroCadastro(f"Categoria '{valor}' não existe. Use uma de: " + ", ".join(CATEGORIAS))
            mudancas[campo] = categoria
        elif campo == "prioridade":
            mudancas[campo] = _sem_acento(valor.lower()) in {"sim", "s", "1", "true"}
        else:
            mudancas[campo] = "" if apagar else valor

    nova = replace(oferta, **mudancas)
    return _validar(nova) if validar else nova
