import copy
import json
import re

import pytest

from app.arquivos import RAIZ_DO_PROJETO, gravar_json
from app.validador import validar_arquivo, validar_simulado
from tests.conftest import montar_simulado, questao_multipla, secao


def tem_erro(simulado, trecho):
    erros = validar_simulado(simulado)
    return any(trecho in erro for erro in erros)


def questao(simulado, numero):
    return simulado["sections"][0]["exercicios"][0]["questoes"][numero]


def test_aceita_simulado_correto(simulado):
    assert validar_simulado(simulado) == []


def test_recusa_soma_de_pontos_errada(simulado):
    simulado["sections"][0]["pontuacao_maxima"] = 99
    assert tem_erro(simulado, "a soma dos pontos das questões é 10")


def test_soma_com_decimais_nao_da_falso_erro():
    questoes = [questao_multipla(f"q{i}", 0.1) for i in range(3)]
    parte = secao("leitura", questoes)
    parte["pontuacao_maxima"] = 0.3
    assert validar_simulado(montar_simulado([parte])) == []


@pytest.mark.parametrize("repetido", ["q1", "leitura", "leitura-t1"])
def test_recusa_id_repetido(simulado, repetido):
    questao(simulado, 1)["id"] = repetido
    assert tem_erro(simulado, "id repetido")


def test_recusa_resposta_fora_das_opcoes_sem_mostra_la(simulado):
    questao(simulado, 0)["resposta"] = "Z"
    erros = validar_simulado(simulado)
    assert len(erros) == 1
    assert "não está entre as 'opcoes'" in erros[0]
    assert "Z" not in erros[0]


def test_recusa_soma_de_criterios_errada(simulado):
    redacao = simulado["sections"][1]["exercicios"][0]["questoes"][0]
    redacao["criterios"][0]["pontos"] = 3
    assert tem_erro(simulado, "a soma dos critérios é 3")


def test_verdadeiro_falso_exige_booleano(simulado):
    questao(simulado, 1)["resposta"] = "false"
    assert tem_erro(simulado, "true ou false")


def test_grupo_com_secao_inexistente(simulado):
    simulado["aprovacao"] = {
        "metodo": "grupos",
        "minimo_total": 1,
        "grupos": [{"secoes": ["leitura", "nada"], "minimo": 1}],
    }
    assert tem_erro(simulado, "a seção 'nada' não existe")


def test_media_exige_minimo_nulo(simulado):
    simulado["aprovacao"] = {"metodo": "media", "minimo_total": 60}
    assert tem_erro(simulado, "deve ser null")


@pytest.mark.parametrize("identificador", ["DELF-b1-001", "delf_b1_001", "delf-001", "../x-b1-1"])
def test_recusa_id_fora_do_padrao(simulado, identificador):
    simulado["id"] = identificador
    assert tem_erro(simulado, "prova-nivel-numero")


def test_id_precisa_ser_igual_ao_nome_do_arquivo(simulado, tmp_path):
    caminho = tmp_path / "outro-b1-001.json"
    gravar_json(caminho, simulado)
    valido, erros = validar_arquivo(caminho)
    assert valido is None
    assert "nome do arquivo" in erros[0]


@pytest.mark.parametrize("texto", ["{", "[]", "null", '{"id": 1, "id": 2}', '{"sections": [1]}'])
def test_arquivo_estragado_vira_erro_e_nao_excecao(tmp_path, texto):
    caminho = tmp_path / "x-b1-001.json"
    caminho.write_text(texto, encoding="utf-8")
    valido, erros = validar_arquivo(caminho)
    assert valido is None and erros


def test_trocar_qualquer_valor_por_tipo_errado_nao_derruba_o_validador(simulado):
    """Troca cada valor do simulado por lixo; o validador nunca pode quebrar."""

    def caminhos(no, atual=()):
        itens = no.items() if isinstance(no, dict) else enumerate(no)
        for chave, valor in itens:
            yield atual + (chave,)
            if isinstance(valor, (dict, list)):
                yield from caminhos(valor, atual + (chave,))

    for caminho in list(caminhos(simulado)):
        for lixo in (None, [], {}, "x", -1, True, [None], float("nan")):
            alterado = copy.deepcopy(simulado)
            no = alterado
            for chave in caminho[:-1]:
                no = no[chave]
            no[caminho[-1]] = lixo
            validar_simulado(alterado)


def test_simulados_do_projeto_sao_validos():
    caminhos = list((RAIZ_DO_PROJETO / "simulados").glob("*.json"))
    assert caminhos
    for caminho in caminhos:
        assert validar_arquivo(caminho)[1] == [], caminho.name


def test_exemplos_do_readme_passam_no_validador():
    """O README é a fonte do formato: os exemplos dele têm de ser aceitos."""
    texto = (RAIZ_DO_PROJETO / "README.md").read_text(encoding="utf-8")
    exemplos = [json.loads(b) for b in re.findall(r"```json\n(.*?)```", texto, re.S)]
    simulado, parte, exercicio, *questoes = exemplos
    assert len(questoes) == 6
    exercicio["questoes"] = questoes
    parte["exercicios"] = [exercicio]
    parte["pontuacao_maxima"] = sum(q["pontos"] for q in questoes)
    simulado["sections"] = [parte]
    simulado["aprovacao"]["minimo_total"] = 5
    assert validar_simulado(simulado) == []
