from datetime import timedelta

import pytest

from app.correcao import acertou, calcular_aprovacao, contar_palavras, montar_resultado
from app.prova import Prova
from tests.conftest import INICIO, montar_simulado, questao_multipla, secao


def nota(pontos, maximo=25, pendentes=0, nao_avaliados=0):
    return {
        "pontos": pontos,
        "pontuacao_maxima": maximo,
        "pontos_pendentes": pendentes,
        "pontos_nao_avaliados": nao_avaliados,
    }


SOMA = {"metodo": "soma", "minimo_total": 50, "minimo_por_secao": 5}
GRUPOS = {
    "metodo": "grupos",
    "minimo_total": 60,
    "grupos": [{"secoes": ["a", "b"], "minimo": 30}, {"secoes": ["c", "d"], "minimo": 30}],
}


@pytest.mark.parametrize(
    "regra, pontos, esperado",
    [
        (SOMA, (12.5, 12.5, 12.5, 12.5), "aprovado"),
        (SOMA, (5, 20, 20, 5), "aprovado"),
        (SOMA, (12, 12.5, 12.5, 12.5), "reprovado"),  # total abaixo de 50
        (SOMA, (4.5, 25, 25, 25), "reprovado"),  # uma seção abaixo de 5
        (GRUPOS, (15, 15, 15, 15), "aprovado"),
        (GRUPOS, (25, 25, 14, 15), "reprovado"),  # segundo grupo abaixo de 30
        (GRUPOS, (0, 30, 15, 15), "aprovado"),  # o que conta é o grupo
    ],
)
def test_aprovacao_por_soma_e_por_grupos(regra, pontos, esperado):
    secoes = {nome: nota(p) for nome, p in zip("abcd", pontos)}
    assert calcular_aprovacao(regra, secoes, {})["situacao"] == esperado


def test_media_mostra_percentual_por_habilidade_sem_declarar_aprovacao():
    regra = {"metodo": "media", "minimo_total": None}
    # Média dos percentuais (50% e 100%), e não dos pontos (15 de 20 seria 58%).
    habilidades = {"leitura": nota(10, 20), "gramatica": nota(4, 4)}
    aprovacao = calcular_aprovacao(regra, {"a": nota(14, 24)}, habilidades)
    assert aprovacao["media_percentual"] == 75
    assert aprovacao["situacao"] == "nao_declarada"


@pytest.mark.parametrize("falta", [{"pendentes": 5}, {"nao_avaliados": 5}])
@pytest.mark.parametrize("regra", [SOMA, GRUPOS, {"metodo": "media", "minimo_total": None}])
def test_sem_correcao_completa_nao_declara_aprovacao(regra, falta):
    secoes = {nome: nota(20, **falta) for nome in "abcd"}
    aprovacao = calcular_aprovacao(regra, secoes, {"leitura": nota(20, **falta)})
    assert aprovacao["situacao"] == "nao_declarada"
    assert "media_percentual" not in aprovacao


@pytest.mark.parametrize(
    "resposta, certa",
    [
        ("l'été", True),
        ("  L'ÉTÉ ", True),
        ("l’été", True),  # apóstrofo curvo
        ("l'e\u0301te\u0301", True),  # acento digitado como caractere separado
        ("l'ete", False),  # acentos contam
        (None, False),
    ],
)
def test_texto_curto(resposta, certa):
    questao = {"tipo": "texto_curto", "respostas_aceitas": ["l'été"]}
    assert acertou(questao, resposta) is certa


def test_contar_palavras():
    assert contar_palavras("") == 0
    assert contar_palavras("Bonjour ! Je m'appelle  Ana,\n\nenchantée.") == 5


def test_resultado_com_redacao_fica_pendente(simulado, pastas):
    prova = Prova.abrir(simulado, pastas, INICIO)
    prova.responder("q1", "B", INICIO)
    prova.responder("q2", False, INICIO)
    prova.responder("q3", "errado", INICIO)
    prova.somar_tempo("q1", 12.3)
    prova.encerrar_secao(INICIO + timedelta(minutes=3))
    prova.responder("r1", "um dois três", INICIO + timedelta(minutes=4))
    prova.atualizar(INICIO + timedelta(hours=1))

    resultado = montar_resultado(simulado, prova.dados)
    assert resultado["correcao"] == "pendente"
    assert resultado["nota_parcial"] is True
    assert resultado["aprovacao"]["situacao"] == "nao_declarada"
    assert resultado["nota"]["pontos"] == 7
    assert resultado["nota"]["pontos_pendentes"] == 10
    assert resultado["secoes"]["leitura"]["tempo_usado_seg"] == 180
    assert resultado["secoes"]["escrita"]["tempo_usado_seg"] == 1200
    assert resultado["tipos_de_questao"]["verdadeiro_falso"]["percentual"] == 100
    assert resultado["tipos_de_questao"]["texto_curto"]["percentual"] == 0
    por_id = {q["id"]: q for q in resultado["questoes"]}
    assert por_id["q1"]["tempo_seg"] == 12.3
    assert por_id["r1"]["resposta"] == "um dois três"
    assert por_id["r1"]["palavras"] == 3


def test_redacao_em_branco_vale_zero_e_nao_fica_pendente(simulado, pastas):
    prova = Prova.abrir(simulado, pastas, INICIO)
    prova.atualizar(INICIO + timedelta(hours=1))
    resultado = montar_resultado(simulado, prova.dados)
    assert resultado["correcao"] == "completa"
    assert resultado["nota"]["pontos"] == 0
    assert resultado["nota"]["pontos_pendentes"] == 0


def test_escuta_pulada_impede_aprovacao(pastas):
    simulado = montar_simulado(
        [
            secao("leitura", [questao_multipla("q1")]),
            secao("oral", [questao_multipla("e1")], habilidade="escuta"),
        ]
    )
    prova = Prova.abrir(simulado, pastas, INICIO)
    prova.responder("q1", "B", INICIO)
    prova.encerrar_secao(INICIO)
    assert prova.terminada
    resultado = montar_resultado(simulado, prova.dados)
    assert resultado["aprovacao"]["situacao"] == "nao_declarada"
    assert resultado["nota_parcial"] is True
    assert resultado["secoes"]["oral"]["pontos_nao_avaliados"] == 5
