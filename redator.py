"""A IA (Claude Haiku 5.5) escreve título, subtítulo e escolhe a categoria.

Ela também lê o seu texto livre ("cupom de 15 OFF, sai 76") e devolve os campos
organizados. O que você escreve tem prioridade sobre o que veio da página.

Precisa de ANTHROPIC_API_KEY no .env.
"""

from typing import Literal

import anthropic
import pydantic
from pydantic import BaseModel, Field

from config import CATEGORIAS, IA_CONFIGURADA
from extrator import DadosProduto

MODELO_IA = "claude-haiku-5-5"

Categoria = Literal[tuple(CATEGORIAS)]  # moda, casa, tech, ...


class TextoAnuncio(BaseModel):
    categoria: Categoria
    titulo: str = Field(description="Chamada curta (2 a 6 palavras), sem emoji e sem preço")
    subtitulo: str = Field(description="Frase curta e descolada (até ~8 palavras)")
    produto: str = Field(description="Nome do produto, claro e sem códigos de variação")
    preco_por: float | None = Field(description="Preço final em reais; null se ninguém informou")
    preco_de: float | None = Field(description="Preço antigo em reais; null se não houver")
    cupom: str = Field(description="Aviso de cupom curto; string vazia se não houver")
    prioridade: bool = Field(description="true só se o usuário pediu prioridade/urgência")


_SISTEMA = f"""Você escreve anúncios para o Japa Ofertas, um canal brasileiro de promoções no Telegram.

Tom: descolado, com gírias leves, como os grupos de promo do Brasil. Humano e animado, nunca robótico.
Exemplos do estilo (título / subtítulo):
- PEITA DA MASH / 38 conto cada            (kit com 2 camisetas por R$76)
- PRA PIA FICAR NO GRAU / adeus louça empilhada
- FONE PRA ACADEMIA / bateria que dura mais que o treino
- TÊNIS PRO ROLÊ / confortável e baratinho

Regras:
- titulo: 2 a 6 palavras, sem emoji, sem preço. Pode usar gíria ("peita", "rolê", "no grau").
- subtitulo: até ~8 palavras, em minúsculas, sem emoji. Pode fazer conta de cabeça com o preço
  (ex.: "38 conto cada" num kit de 2 por 76). Não invente fatos (estoque, "menor preço da história",
  frete grátis) que não estejam nos dados.
- produto: nome claro do produto, até ~70 caracteres, sem códigos estranhos de variação.
- categoria: escolha a que mais combina entre: {", ".join(CATEGORIAS)}. Use "outros" se nenhuma servir.
- Preços, cupom e prioridade: o TEXTO DO USUÁRIO manda. Se ele disser outro preço ou um cupom, use o dele.
  Se não disser, use os DADOS DA PÁGINA. Nunca invente preço ou cupom: sem informação, use null / "".
- cupom: frase curta tipo "resgate o cupom de R$15 OFF" ou "cupom: JBL10".
- Se o usuário escreveu explicitamente um título, subtítulo ou categoria, use exatamente o que ele escreveu.
"""


class ErroIA(Exception):
    pass


_cliente: anthropic.AsyncAnthropic | None = None


def _cli() -> anthropic.AsyncAnthropic:
    global _cliente
    if _cliente is None:
        _cliente = anthropic.AsyncAnthropic()  # lê ANTHROPIC_API_KEY do ambiente/.env
    return _cliente


def _montar_pedido(dados: DadosProduto | None, texto_usuario: str) -> str:
    partes = []
    if dados:
        partes.append(
            "DADOS DA PÁGINA:\n"
            f"- nome: {dados.nome}\n"
            f"- preço atual: {dados.preco_por if dados.preco_por is not None else 'desconhecido'}\n"
            f"- preço antigo: {dados.preco_de if dados.preco_de is not None else 'nenhum'}"
        )
    else:
        partes.append("DADOS DA PÁGINA: nenhum (o usuário descreveu o produto no texto).")
    partes.append(f"TEXTO DO USUÁRIO:\n{texto_usuario or '(vazio)'}")
    partes.append("Monte o anúncio.")
    return "\n\n".join(partes)


async def redigir(dados: DadosProduto | None, texto_usuario: str) -> TextoAnuncio:
    if not IA_CONFIGURADA:
        raise ErroIA("falta ANTHROPIC_API_KEY no .env: IA desligada")
    try:
        resp = await _cli().messages.parse(
            model=MODELO_IA,
            max_tokens=4000,
            system=_SISTEMA,
            output_config={"effort": "low"},  # tarefa simples: rápido e barato
            messages=[{"role": "user", "content": _montar_pedido(dados, texto_usuario)}],
            output_format=TextoAnuncio,
        )
    except (anthropic.AnthropicError, pydantic.ValidationError) as e:
        raise ErroIA(f"{type(e).__name__}: {e}") from e

    if resp.stop_reason != "end_turn" or resp.parsed_output is None:
        raise ErroIA(f"a IA não devolveu o anúncio (stop_reason={resp.stop_reason})")
    return resp.parsed_output
