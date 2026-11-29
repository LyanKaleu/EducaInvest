"""Meta-teste de acesso (RNF04): toda rota nova nasce protegida, sem depender
de alguém lembrar.

Percorre o mapa de rotas do app em vez de listar URLs à mão: rota criada amanhã
entra na verificação sozinha. Rota pública só passa se estiver em
ROTAS_PUBLICAS.
"""

import re

import pytest
from flask import Flask, url_for
from flask.testing import FlaskClient
from werkzeug.routing import Rule
from werkzeug.routing.converters import NumberConverter

from app import create_app
from app.db import obter_conexao
from tests.conftest import entrar

# Rotas que qualquer visitante pode abrir. Entrar aqui é decisão explícita,
# nunca esquecimento.
ROTAS_PUBLICAS = {
    "static",
    "auth.cadastro",
    "auth.cadastrar_aluno",
    "auth.cadastro_professor",
    "auth.cadastrar_professor",
    "auth.login",
    "auth.entrar",
}

# Rotas para qualquer usuário logado, sem perfil específico.
ROTAS_DE_QUALQUER_PERFIL = {"inicio", "auth.sair"}


def _requisicoes(app: Flask, ignorar: set[str]) -> list[tuple[str, str]]:
    """Lista (método, url) de cada rota fora de `ignorar`, com 1 em todo
    parâmetro da URL.
    """
    requisicoes = []
    with app.test_request_context():
        for regra in app.url_map.iter_rules():
            if regra.endpoint in ignorar:
                continue
            url = url_for(regra.endpoint, **dict.fromkeys(regra.arguments, 1))
            requisicoes.extend(
                (metodo, url)
                for metodo in sorted(regra.methods - {"HEAD", "OPTIONS"})
            )
    return requisicoes


def _abrir(cliente: FlaskClient, metodo: str, url: str) -> tuple[int, str]:
    """Faz a requisição e devolve (status, Location)."""
    resposta = cliente.open(url, method=metodo)
    return resposta.status_code, resposta.headers.get("Location", "")


def rotas_abertas_a_visitante(app: Flask) -> list[str]:
    """Rotas não públicas que um visitante sem login consegue usar (devia ir
    para /login).
    """
    # Rota sem proteção costuma quebrar ao ler a sessão vazia: vira 500 na
    # lista, em vez de exceção.
    app.config["PROPAGATE_EXCEPTIONS"] = False
    cliente = app.test_client()
    abertas = []
    for metodo, url in _requisicoes(app, ignorar=ROTAS_PUBLICAS):
        status, destino = _abrir(cliente, metodo, url)
        if not (status == 302 and destino.endswith("/login")):
            abertas.append(f"{metodo} {url} -> {status}")
    return abertas


def rotas_sem_perfil_definido(
    cliente_aluno: FlaskClient, cliente_professor: FlaskClient, app: Flask
) -> list[str]:
    """Rotas restritas em que aluno e professor não são separados (403 para
    exatamente um).
    """
    app.config["PROPAGATE_EXCEPTIONS"] = False
    misturadas = []
    ignorar = ROTAS_PUBLICAS | ROTAS_DE_QUALQUER_PERFIL
    for metodo, url in _requisicoes(app, ignorar=ignorar):
        recusou_aluno = _abrir(cliente_aluno, metodo, url)[0] == 403
        recusou_professor = _abrir(cliente_professor, metodo, url)[0] == 403
        if recusou_aluno == recusou_professor:
            misturadas.append(f"{metodo} {url}")
    return misturadas


# Um a mais que o maior INTEGER do SQLite (2**63 - 1): o sqlite3 não converte
# e levanta OverflowError (issue #14).
ID_GIGANTE = 9223372036854775808

# Acima de 4300 dígitos o próprio int() do Python recusa o texto com
# ValueError, antes de chegar ao banco.
ID_COM_DIGITOS_DEMAIS = "9" * 5000

# Trecho `<conversor(args):nome>` ou `<nome>` do texto da regra. O Rule guarda
# os conversores só em atributo privado.
TRECHO_DA_REGRA = re.compile(r"<(?:(\w+)(?:\([^)]*\))?:)?\w+>")


def _tem_argumento_numerico(app: Flask, regra: Rule) -> bool:
    """Diz se algum argumento da regra usa conversor numérico (int, id...)."""
    conversores = app.url_map.converters
    return any(
        issubclass(conversores[nome or "default"], NumberConverter)
        for nome in TRECHO_DA_REGRA.findall(regra.rule)
    )


def rotas_que_quebram_com_id_gigante(
    cliente_aluno: FlaskClient,
    cliente_professor: FlaskClient,
    app: Flask,
    valor: str = str(ID_GIGANTE),
) -> list[str]:
    """Rotas com argumento numérico que não respondem 404 a `valor`, com o
    aluno ou com o professor logado.

    A URL sai do texto da regra, e não do url_for: um `valor` com milhares de
    dígitos não vira int nem para montar a URL.
    """
    app.config["PROPAGATE_EXCEPTIONS"] = False
    requisicoes = []
    for regra in app.url_map.iter_rules():
        if not _tem_argumento_numerico(app, regra):
            continue
        url = TRECHO_DA_REGRA.sub(valor, regra.rule)
        requisicoes.extend(
            (metodo, url)
            for metodo in sorted(regra.methods - {"HEAD", "OPTIONS"})
        )
    falhas = []
    perfis = (("aluno", cliente_aluno), ("professor", cliente_professor))
    for perfil, cliente in perfis:
        for metodo, url in requisicoes:
            status = _abrir(cliente, metodo, url)[0]
            if status != 404:
                falhas.append(f"{metodo} {url} ({perfil}) -> {status}")
    return falhas


def test_toda_rota_nao_publica_manda_visitante_para_o_login(
    app: Flask,
) -> None:
    assert rotas_abertas_a_visitante(app) == []


def test_toda_rota_restrita_aceita_um_perfil_e_recusa_o_outro(
    app: Flask, cliente_aluno: FlaskClient, cliente_professor: FlaskClient
) -> None:
    assert (
        rotas_sem_perfil_definido(cliente_aluno, cliente_professor, app) == []
    )


def test_meta_teste_acusa_rota_nova_esquecida_sem_protecao(app: Flask) -> None:
    # Prova de que o meta-teste morde: uma rota sem verificação precisa
    # aparecer.
    app.add_url_rule("/rota-esquecida", "rota_esquecida", lambda: "dados")

    assert "GET /rota-esquecida -> 200" in rotas_abertas_a_visitante(app)


@pytest.mark.usefixtures(
    "cliente_aluno", "cliente_professor"
)  # só para cadastrar os dois
def test_meta_teste_acusa_rota_que_qualquer_perfil_abre(app: Flask) -> None:
    # Os fixtures já fizeram requisições no `app`, que não aceita mais rotas
    # novas. Um segundo app no MESMO banco reaproveita o aluno e o professor
    # cadastrados.
    outro_app = create_app({**app.config})
    outro_app.add_url_rule("/so-com-login", "so_com_login", lambda: "dados")
    aluno, professor = outro_app.test_client(), outro_app.test_client()
    entrar(aluno, "gabriel@escola.br")
    entrar(professor, "prof.ana@escola.br")

    assert "GET /so-com-login" in rotas_sem_perfil_definido(
        aluno, professor, outro_app
    )


def test_id_acima_do_maior_inteiro_do_sqlite_responde_404_em_toda_rota(
    app: Flask, cliente_aluno: FlaskClient, cliente_professor: FlaskClient
) -> None:
    falhas = rotas_que_quebram_com_id_gigante(
        cliente_aluno, cliente_professor, app
    )

    assert falhas == []


def test_id_com_digitos_demais_para_o_python_responde_404_em_toda_rota(
    app: Flask, cliente_aluno: FlaskClient, cliente_professor: FlaskClient
) -> None:
    falhas = rotas_que_quebram_com_id_gigante(
        cliente_aluno, cliente_professor, app, ID_COM_DIGITOS_DEMAIS
    )

    assert falhas == []


@pytest.mark.usefixtures(
    "cliente_aluno", "cliente_professor"
)  # só para cadastrar os dois
def test_meta_teste_acusa_rota_com_id_sem_limite(app: Flask) -> None:
    # Prova de que o meta-teste morde: um <int:...> sem teto que chega ao
    # sqlite3 precisa aparecer. Segundo app no mesmo banco, como acima.
    def sonda(n: int) -> str:
        return str(obter_conexao().execute("SELECT ?", (n,)).fetchone()[0])

    outro_app = create_app({**app.config})
    outro_app.add_url_rule("/sonda/<int:n>", "sonda", sonda)
    aluno, professor = outro_app.test_client(), outro_app.test_client()
    entrar(aluno, "gabriel@escola.br")
    entrar(professor, "prof.ana@escola.br")

    assert "GET /sonda/9223372036854775808 (aluno) -> 500" in (
        rotas_que_quebram_com_id_gigante(aluno, professor, outro_app)
    )
