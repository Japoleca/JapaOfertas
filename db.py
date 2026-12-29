"""Fila de ofertas em SQLite.

Status possíveis:
  pendente  -> aguardando a vez de ser postada
  postada   -> já foi para o canal (nunca é repetida)
  expirada  -> o link da plataforma morreu / anúncio encerrado antes de postar
  erro      -> falhou o envio MAX_TENTATIVAS vezes seguidas
"""

import sqlite3
from datetime import datetime, timezone

from config import DB_PATH
from oferta import Oferta

PENDENTE, POSTADA, EXPIRADA, ERRO = "pendente", "postada", "expirada", "erro"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS ofertas (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    categoria     TEXT    NOT NULL,
    titulo        TEXT    NOT NULL,
    subtitulo     TEXT    NOT NULL DEFAULT '',
    produto       TEXT    NOT NULL,
    preco_de      REAL,
    preco_por     REAL    NOT NULL,
    cupom         TEXT    NOT NULL DEFAULT '',
    link          TEXT    NOT NULL UNIQUE,
    foto          TEXT    NOT NULL DEFAULT '',
    prioridade    INTEGER NOT NULL DEFAULT 0,
    status        TEXT    NOT NULL DEFAULT 'pendente'
                  CHECK (status IN ('pendente', 'postada', 'expirada', 'erro')),
    tentativas    INTEGER NOT NULL DEFAULT 0,
    ultimo_erro   TEXT    NOT NULL DEFAULT '',
    mensagem_id   INTEGER,
    criada_em     TEXT    NOT NULL,
    atualizada_em TEXT    NOT NULL,
    postada_em    TEXT
);
CREATE INDEX IF NOT EXISTS idx_fila ON ofertas (status, prioridade DESC, criada_em, id);

CREATE TABLE IF NOT EXISTS estado (
    chave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
"""

_CAMPOS_OFERTA = (
    "id", "categoria", "titulo", "subtitulo", "produto", "preco_de",
    "preco_por", "cupom", "link", "foto", "prioridade",
)


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _conectar() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def iniciar():
    with _conectar() as con:
        con.executescript(_SCHEMA)


def _para_oferta(row: sqlite3.Row) -> Oferta:
    dados = {k: row[k] for k in _CAMPOS_OFERTA}
    dados["prioridade"] = bool(dados["prioridade"])
    return Oferta(**dados)


def normalizar_link(link: str) -> str:
    return link.strip().rstrip("/")


def buscar_por_link(link: str) -> sqlite3.Row | None:
    with _conectar() as con:
        return con.execute(
            "SELECT id, status, criada_em, postada_em FROM ofertas WHERE link = ?",
            (normalizar_link(link),),
        ).fetchone()


def adicionar(oferta: Oferta) -> int:
    """Insere como pendente. Lança sqlite3.IntegrityError se o link já existir."""
    agora = _agora()
    with _conectar() as con:
        cur = con.execute(
            """INSERT INTO ofertas (categoria, titulo, subtitulo, produto, preco_de,
                   preco_por, cupom, link, foto, prioridade, criada_em, atualizada_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (oferta.categoria, oferta.titulo, oferta.subtitulo, oferta.produto,
             oferta.preco_de, oferta.preco_por, oferta.cupom,
             normalizar_link(oferta.link), oferta.foto, int(oferta.prioridade),
             agora, agora),
        )
        return cur.lastrowid


def proxima_pendente() -> Oferta | None:
    """Prioritárias primeiro; empate -> a mais antiga."""
    with _conectar() as con:
        row = con.execute(
            """SELECT * FROM ofertas WHERE status = 'pendente'
               ORDER BY prioridade DESC, criada_em ASC, id ASC LIMIT 1"""
        ).fetchone()
    return _para_oferta(row) if row else None


def posicao_na_fila(oferta_id: int) -> int:
    with _conectar() as con:
        alvo = con.execute(
            "SELECT prioridade, criada_em FROM ofertas WHERE id = ?", (oferta_id,)
        ).fetchone()
        return con.execute(
            """SELECT COUNT(*) FROM ofertas WHERE status = 'pendente' AND (
                   prioridade > :p
                   OR (prioridade = :p AND (criada_em < :c OR (criada_em = :c AND id <= :id))))""",
            {"p": alvo["prioridade"], "c": alvo["criada_em"], "id": oferta_id},
        ).fetchone()[0]


def listar_pendentes(limite: int = 10) -> list[Oferta]:
    with _conectar() as con:
        rows = con.execute(
            """SELECT * FROM ofertas WHERE status = 'pendente'
               ORDER BY prioridade DESC, criada_em ASC, id ASC LIMIT ?""",
            (limite,),
        ).fetchall()
    return [_para_oferta(r) for r in rows]


def contagem_por_status() -> dict[str, int]:
    with _conectar() as con:
        rows = con.execute("SELECT status, COUNT(*) FROM ofertas GROUP BY status").fetchall()
    return {s: n for s, n in rows}


def marcar_postada(oferta_id: int, mensagem_id: int):
    agora = _agora()
    with _conectar() as con:
        con.execute(
            """UPDATE ofertas SET status = 'postada', mensagem_id = ?, postada_em = ?,
                   atualizada_em = ?, ultimo_erro = '' WHERE id = ?""",
            (mensagem_id, agora, agora, oferta_id),
        )


def marcar_expirada(oferta_id: int, motivo: str):
    with _conectar() as con:
        con.execute(
            "UPDATE ofertas SET status = 'expirada', ultimo_erro = ?, atualizada_em = ? WHERE id = ?",
            (motivo, _agora(), oferta_id),
        )


def registrar_falha(oferta_id: int, erro: str, max_tentativas: int) -> bool:
    """Soma uma tentativa. Devolve True se a oferta passou para 'erro'."""
    with _conectar() as con:
        con.execute(
            """UPDATE ofertas SET tentativas = tentativas + 1, ultimo_erro = ?,
                   atualizada_em = ?,
                   status = CASE WHEN tentativas + 1 >= ? THEN 'erro' ELSE status END
               WHERE id = ?""",
            (erro, _agora(), max_tentativas, oferta_id),
        )
        status = con.execute("SELECT status FROM ofertas WHERE id = ?", (oferta_id,)).fetchone()[0]
    return status == ERRO


def ler_estado(chave: str, padrao: str = "") -> str:
    with _conectar() as con:
        row = con.execute("SELECT valor FROM estado WHERE chave = ?", (chave,)).fetchone()
    return row[0] if row else padrao


def gravar_estado(chave: str, valor: str):
    with _conectar() as con:
        con.execute(
            "INSERT INTO estado (chave, valor) VALUES (?, ?) "
            "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
            (chave, valor),
        )
