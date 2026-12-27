from datetime import datetime, timedelta

import pytest

from app.arquivos import gravar_json, ler_json
from app.catalogo import carregar_simulados, nao_finalizados
from app.prova import Prova, caminho_do_andamento
from app.resultados import finalizar, limpar_andamentos_finalizados, proximo_caminho
from tests.conftest import INICIO, montar_simulado, questao_multipla, secao


def depois(**tempo):
    return INICIO + timedelta(**tempo)


def test_reabrir_preserva_respostas_e_desconta_o_tempo(simulado, pastas):
    prova = Prova.abrir(simulado, pastas, INICIO)
    assert prova.segundos_restantes(INICIO) == 600
    prova.responder("q1", "A", depois(minutes=1))
    prova.salvar()

    reaberta = Prova.abrir(simulado, pastas, depois(minutes=4))
    assert reaberta.resposta("q1") == "A"
    assert reaberta.secao_atual["id"] == "leitura"
    assert reaberta.segundos_restantes(depois(minutes=4)) == 360


def test_reabrir_depois_do_tempo_ja_cai_na_secao_seguinte(simulado, pastas):
    Prova.abrir(simulado, pastas, INICIO)
    reaberta = Prova.abrir(simulado, pastas, depois(minutes=15))
    assert reaberta.secao_atual["id"] == "escrita"
    # A escrita (20 min) começou aos 10 min, quando a leitura acabou.
    assert reaberta.segundos_restantes(depois(minutes=15)) == 15 * 60
    assert reaberta.dados["secoes"]["leitura"]["motivo"] == "tempo_esgotado"


def test_reabrir_no_dia_seguinte_termina_a_prova(simulado, pastas):
    Prova.abrir(simulado, pastas, INICIO)
    reaberta = Prova.abrir(simulado, pastas, depois(days=1))
    assert reaberta.terminada
    assert datetime.fromisoformat(reaberta.dados["fim"]) == depois(minutes=30)


def test_secao_encerrada_nao_reabre_nem_aceita_resposta(simulado, pastas):
    prova = Prova.abrir(simulado, pastas, INICIO)
    prova.encerrar_secao(depois(minutes=2))
    assert prova.secao_atual["id"] == "escrita"
    assert not prova.responder("q1", "B", depois(minutes=3))
    assert prova.resposta("q1") is None
    assert prova.segundos_restantes(depois(minutes=2)) == 20 * 60


def test_nao_aceita_resposta_depois_do_tempo(simulado, pastas):
    prova = Prova.abrir(simulado, pastas, INICIO)
    assert not prova.responder("q1", "B", depois(minutes=10))


def test_pedido_de_encerrar_atrasado_nao_encerra_a_secao_seguinte(simulado, pastas):
    prova = Prova.abrir(simulado, pastas, INICIO)
    prova.encerrar_secao(depois(minutes=10, seconds=1))
    assert prova.secao_atual["id"] == "escrita"


def test_secao_de_escuta_e_pulada(pastas):
    simulado = montar_simulado(
        [
            secao("oral", [questao_multipla("e1")], habilidade="escuta"),
            secao("leitura", [questao_multipla("q1")]),
        ]
    )
    prova = Prova.abrir(simulado, pastas, INICIO)
    assert prova.secao_atual["id"] == "leitura"
    assert prova.dados["secoes"]["oral"]["estado"] == "pulada"


def test_andamento_de_simulado_alterado_e_recusado_e_mantido(simulado, pastas):
    Prova.abrir(simulado, pastas, INICIO)
    simulado["sections"][0]["id"] = "outra"
    with pytest.raises(ValueError):
        Prova.abrir(simulado, pastas, INICIO)
    assert caminho_do_andamento(simulado["id"], pastas).exists()


def test_some_da_lista_so_com_resultado_do_mesmo_simulado_id(simulado, pastas):
    def na_lista():
        simulados, _ = carregar_simulados(pastas)
        return [s["id"] for s in nao_finalizados(simulados, pastas)]

    # O nome do arquivo de resultado não importa, só o conteúdo.
    gravar_json(pastas.resultados / f"{simulado['id']}.json", {"simulado_id": "outro-b1-001"})
    assert na_lista() == [simulado["id"]]
    Prova.abrir(simulado, pastas, INICIO)
    assert na_lista() == [simulado["id"]]
    gravar_json(pastas.resultados / "qualquer.json", {"simulado_id": simulado["id"]})
    assert na_lista() == []


def test_finalizar_grava_resultado_e_apaga_andamento(simulado, pastas):
    prova = Prova.abrir(simulado, pastas, INICIO)
    prova.atualizar(depois(hours=1))
    caminho, resultado = finalizar(prova)
    assert caminho.name == "001-results.json"
    assert ler_json(caminho) == resultado
    assert not caminho_do_andamento(simulado["id"], pastas).exists()


def test_falha_ao_gravar_resultado_mantem_o_andamento(simulado, pastas, monkeypatch):
    prova = Prova.abrir(simulado, pastas, INICIO)
    prova.atualizar(depois(hours=1))

    def falhar(*_):
        raise OSError("disco cheio")

    monkeypatch.setattr("app.resultados.gravar_json", falhar)
    with pytest.raises(OSError):
        finalizar(prova)
    assert caminho_do_andamento(simulado["id"], pastas).exists()


def test_numero_do_resultado_e_o_maior_mais_um(pastas):
    gravar_json(pastas.resultados / "002-results.json", {})
    gravar_json(pastas.resultados / "010-results.json", {})
    gravar_json(pastas.resultados / "999-copia.json", {})
    assert proximo_caminho(pastas).name == "011-results.json"


def test_sobra_de_andamento_finalizado_e_removida(simulado, pastas):
    Prova.abrir(simulado, pastas, INICIO)
    limpar_andamentos_finalizados(pastas)
    assert caminho_do_andamento(simulado["id"], pastas).exists()
    gravar_json(pastas.resultados / "001-results.json", {"simulado_id": simulado["id"]})
    limpar_andamentos_finalizados(pastas)
    assert not caminho_do_andamento(simulado["id"], pastas).exists()
