"""Conexão com o SQLite.

Abre o banco, cria as tabelas e entrega uma conexão por requisição. Também
registra o conversor `<id:...>` que as rotas usam para o id da URL.
"""

import sqlite3

from flask import Flask, current_app, g
from werkzeug.exceptions import NotFound
from werkzeug.routing import IntegerConverter

from app.repositories.lancamento_repo import LancamentoRepository
from app.repositories.meta_repo import MetaRepository
from app.repositories.missao_repo import MissaoRepository
from app.repositories.quiz_repo import QuizRepository
from app.repositories.turma_repo import TurmaRepository
from app.repositories.usuario_repo import UsuarioRepository
from app.repositories.xp_repo import XpRepository

# Maior INTEGER do SQLite. Id acima disso não existe no banco, e o sqlite3
# levanta OverflowError ao converter (issue #14).
MAIOR_ID = 2**63 - 1


class IdDoBanco(IntegerConverter):
    """Conversor `<id:...>`: inteiro da URL que cabe num INTEGER do SQLite.

    O `int(max=...)` do Werkzeug não serve: num POST com GET no mesmo caminho,
    o `ValidationError` vira 405. O `NotFound` responde 404 em todo método.
    """

    def to_python(self, value: str) -> int:
        """Converte o trecho da URL no id.

        Args:
            value: os dígitos que casaram com a regex do conversor.

        Returns:
            O id como `int`.

        Raises:
            NotFound: o número passa de MAIOR_ID, então não existe no banco,
                ou tem dígitos demais até para o `int()` do Python (acima de
                4300 ele levanta ValueError).
        """
        try:
            numero = int(value)
        except ValueError:
            raise NotFound from None
        if numero > MAIOR_ID:
            raise NotFound
        return numero


def conectar(caminho: str) -> sqlite3.Connection:
    """Abre (ou cria) o banco em `caminho` e cria as tabelas que faltarem.

    Use ":memory:" nos testes para um banco temporário em memória.
    """
    conn = sqlite3.connect(caminho)
    conn.row_factory = (
        sqlite3.Row
    )  # linhas acessíveis por nome: linha["valor_centavos"]
    # O SQLite deixa as FKs desligadas por conexão: sem isto, todo REFERENCES e
    # o ON DELETE CASCADE de matriculas viram decoração. Tem de vir antes de
    # abrir transação.
    conn.execute("PRAGMA foreign_keys = ON")
    UsuarioRepository.criar_tabela(conn)
    TurmaRepository.criar_tabela(conn)
    LancamentoRepository.criar_tabela(conn)
    XpRepository.criar_tabela(conn)
    MissaoRepository.criar_tabela(conn)
    MetaRepository.criar_tabela(conn)
    QuizRepository.criar_tabela(conn)
    return conn


def obter_conexao() -> sqlite3.Connection:
    """Conexão da requisição atual.

    Abre na primeira chamada e reaproveita nas seguintes.
    """
    if "db" not in g:
        g.db = conectar(current_app.config["DATABASE"])
    return g.db


def fechar_conexao(_erro: BaseException | None = None) -> None:
    """Fecha a conexão ao fim da requisição.

    O que não teve commit é descartado.
    """
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_app(app: Flask) -> None:
    """Liga o fechamento automático da conexão ao ciclo de cada requisição.

    Também registra o conversor `<id:...>` das rotas.
    """
    app.teardown_appcontext(fechar_conexao)
    # Precisa vir antes dos register_blueprint do create_app: se a ordem
    # mudar, o app falha ao subir com LookupError no `<id:...>`.
    app.url_map.converters["id"] = IdDoBanco
