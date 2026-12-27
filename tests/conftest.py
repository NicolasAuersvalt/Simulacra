"""Peças usadas por vários testes."""

from datetime import datetime, timezone

import pytest

from app.arquivos import Pastas, gravar_json

INICIO = datetime(2026, 1, 10, 9, 0, tzinfo=timezone.utc)


def questao_multipla(identificador="q1", pontos=5):
    return {
        "id": identificador,
        "tipo": "multipla_escolha",
        "enunciado": "Pergunta [com colchetes]",
        "opcoes": {"A": "um", "B": "dois [x]", "C": "três"},
        "resposta": "B",
        "justificativa": "porque sim",
        "pontos": pontos,
    }


def questao_redacao(identificador="r1", pontos=10):
    return {
        "id": identificador,
        "tipo": "redacao",
        "enunciado": "Escreva.",
        "min_palavras": 5,
        "criterios": [{"nome": "Língua", "descricao": "Gramática", "pontos": pontos}],
        "pontos": pontos,
    }


def secao(identificador, questoes, habilidade="leitura", minutos=10):
    exercicio = {
        "id": f"{identificador}-1",
        "titulo": "Exercício 1",
        "habilidade": habilidade,
        "instrucoes": "Responda.",
        "textos": [{"id": f"{identificador}-t1", "titulo": "Título", "corpo": "Um [texto]."}],
        "questoes": questoes,
    }
    if habilidade == "escuta":
        exercicio["audio"] = {
            "audicoes": 2,
            "leitura_previa_seg": 0,
            "intervalo_seg": 0,
            "falas": [
                {"personagem": "Ana", "voz": "F1", "sotaque": "en-GB", "texto": "Hello."}
            ],
        }
    return {
        "id": identificador,
        "titulo": f"Seção {identificador}",
        "duracao_min": minutos,
        "preparo_min": 0,
        "pontuacao_maxima": sum(q["pontos"] for q in questoes),
        "exercicios": [exercicio],
    }


def montar_simulado(secoes, identificador="prova-b1-001", aprovacao=None):
    return {
        "schema_version": 1,
        "id": identificador,
        "language": "English",
        "level": "B1",
        "exam": "Prova",
        "format": "teste",
        "descricao": "Simulado de teste",
        "avisos": [],
        "aprovacao": aprovacao
        or {"metodo": "soma", "minimo_total": 0, "minimo_por_secao": 0},
        "sections": secoes,
    }


@pytest.fixture
def simulado():
    vf = {
        "id": "q2",
        "tipo": "verdadeiro_falso",
        "enunciado": "É falso?",
        "resposta": False,
        "justificativa": "porque sim",
        "pontos": 2,
    }
    curto = {
        "id": "q3",
        "tipo": "texto_curto",
        "enunciado": "Complete.",
        "respostas_aceitas": ["l'été"],
        "justificativa": "porque sim",
        "pontos": 3,
    }
    return montar_simulado(
        [
            secao("leitura", [questao_multipla(), vf, curto]),
            secao("escrita", [questao_redacao()], habilidade="escrita", minutos=20),
        ]
    )


@pytest.fixture
def pastas(tmp_path, simulado):
    pastas = Pastas(tmp_path)
    gravar_json(pastas.simulados / f"{simulado['id']}.json", simulado)
    return pastas
