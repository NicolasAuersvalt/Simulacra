"""Janela gráfica, com som, microfone e API falsos. As janelas ficam escondidas."""

import json
import shutil
import time
from datetime import timedelta
from types import SimpleNamespace

import pytest

import app.janela as modulo
from app.arquivos import Pastas, gravar_json, ler_json
from app.audio import ErroDeAudio
from app.janela import (
    Janela,
    Preferencias,
    TelaInicial,
    TelaInstrucoes,
    TelaProva,
    TelaResultado,
)
from app.prova import caminho_do_andamento
from app.resultados import listar_resultados
from tests.conftest import INICIO, montar_simulado, secao
from tests.test_audio import VOZES, TocadorFalso, com_escuta, pedidos  # noqa: F401
from tests.test_correcao_ia import CHAVE, api, avaliacao, resposta_da_api  # noqa: F401
from tests.test_fala import GravadorFalso, fala_livre, leitura


def questoes_de_todos_os_tipos():
    multipla = {
        "id": "a1", "tipo": "multipla_escolha", "enunciado": "Escolha [b]uma[/b]:",
        "opcoes": {"A": "un", "B": "deux", "C": "trois"}, "resposta": "B",
        "justificativa": "x", "pontos": 2,
    }
    falso = {
        "id": "a2", "tipo": "verdadeiro_falso", "enunciado": "É falso?",
        "resposta": False, "justificativa": "x", "pontos": 2,
    }
    curto = {
        "id": "a3", "tipo": "texto_curto", "enunciado": "Escreva été:",
        "respostas_aceitas": ["été"], "justificativa": "x", "pontos": 2,
    }
    redacao = {
        "id": "a4", "tipo": "redacao", "enunciado": "Escreva.", "min_palavras": 3,
        "criterios": [{"nome": "Língua", "descricao": "Gramática", "pontos": 10}],
        "pontos": 10,
    }
    return multipla, falso, curto, redacao


@pytest.fixture
def relogio(monkeypatch):
    estado = {"seg": 0}
    monkeypatch.setattr(modulo, "agora_utc", lambda: INICIO + timedelta(seconds=estado["seg"]))
    return estado


@pytest.fixture
def abrir(tmp_path, relogio):
    """Abre janelas escondidas e fecha todas no fim."""
    abertas = []

    def abrir_janela(simulado=None, pastas=None, **opcoes):
        pastas = pastas or Pastas(tmp_path)
        if simulado:
            gravar_json(pastas.simulados / f"{simulado['id']}.json", simulado)
        opcoes.setdefault("tocador", TocadorFalso())
        opcoes.setdefault("gravador", GravadorFalso())
        opcoes.setdefault("perguntar", lambda titulo, pergunta: True)
        janela = Janela(pastas, **opcoes)
        # Fora da tela, mas não escondida: escondida, o Windows não calcula o
        # tamanho das peças, e defeitos de desenho passariam sem ser vistos.
        janela.geometry("1366x700+6000+100")
        janela.erros = []
        janela.report_callback_exception = lambda *erro: janela.erros.append(erro)
        abertas.append(janela)
        return janela

    yield abrir_janela
    for janela in abertas:
        assert janela.erros == []
        if janela.winfo_exists_seguro():
            janela.destroy()


def _existe(janela):
    try:
        return bool(janela.winfo_exists())
    except Exception:
        return False


Janela.winfo_exists_seguro = _existe


def esperar(janela, condicao, limite=8):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        janela.update()
        if condicao():
            return
        time.sleep(0.01)
    raise AssertionError("a condição esperada não aconteceu")


def tecla(janela, nome, char=""):
    janela.tecla(SimpleNamespace(keysym=nome, char=char, state=0))
    janela.update()


def comecar(janela):
    simulado = janela.tela.disponiveis[0]
    janela.abrir(TelaInstrucoes, simulado)
    janela.tela.preparar()
    esperar(janela, lambda: isinstance(janela.tela, TelaProva))
    return janela.tela


def test_prova_completa(abrir, relogio):
    multipla, falso, curto, redacao = questoes_de_todos_os_tipos()
    simulado = montar_simulado(
        [secao("leitura", [multipla, falso, curto]), secao("escrita", [redacao], "escrita")]
    )
    perguntas = []
    janela = abrir(simulado, perguntar=lambda t, p: perguntas.append(p) or True)
    assert isinstance(janela.tela, TelaInicial)
    tela = comecar(janela)
    andamento = caminho_do_andamento(simulado["id"], janela.pastas)

    tecla(janela, "b", "b")
    assert ler_json(andamento)["respostas"] == {"a1": "B"}
    tecla(janela, "F8")
    tela.opcoes.marcar(False)
    tecla(janela, "F8")
    tela.campo_curto.insert(0, "été")
    tecla(janela, "F7")
    assert tela.opcoes.faixas[False][2].cget("text") == "●"
    assert tela.opcoes.faixas[True][2].cget("text") == "○"

    tecla(janela, "F9")
    assert "não poderá ser reaberta" in perguntas[0] and "em branco" not in perguntas[0]
    assert tela.sessao.questao["id"] == "a4"
    tela.editor.insert("end", "Où est l'été ?")
    esperar(janela, lambda: "3 palavra" in tela.contador.cget("text"))
    tela.tique()
    assert ler_json(andamento)["respostas"]["a4"] == "Où est l'été ?"

    tecla(janela, "F9")
    assert isinstance(janela.tela, TelaResultado)
    texto = janela.tela.leitura.texto()
    assert "6 de 16" in texto and "3 palavra(s), à espera de correção" in texto
    assert "GEMINI_API_KEY" in janela.tela.situacao.cget("text")
    assert not andamento.exists() and len(listar_resultados(janela.pastas)) == 1

    janela.abrir(TelaInicial)
    assert janela.tela.disponiveis == []
    janela.tela.escolher_aba("Resultados")
    janela.update()


def test_questao_em_branco_nao_marca_falso(abrir):
    _, falso, _, _ = questoes_de_todos_os_tipos()
    janela = abrir(montar_simulado([secao("leitura", [falso])]))
    tela = comecar(janela)
    assert [f[2].cget("text") for f in tela.opcoes.faixas.values()] == ["○", "○"]


def test_fechar_e_retomar_desconta_o_tempo(abrir, relogio):
    multipla, *_ = questoes_de_todos_os_tipos()
    simulado = montar_simulado([secao("leitura", [multipla])])
    respostas = [False, True]
    janela = abrir(simulado, perguntar=lambda t, p: respostas.pop(0))
    tela = comecar(janela)
    inteiro = tela.sessao.segundos_restantes()
    tecla(janela, "c", "c")
    janela.fechar()  # desistiu de sair
    assert janela.tela is tela
    janela.fechar()
    assert not _existe(janela)

    relogio["seg"] = 100
    janela = abrir()
    tela = comecar(janela)
    assert tela.sessao.segundos_restantes() == inteiro - 100
    assert tela.opcoes.faixas["C"][2].cget("text") == "●"


def test_tempo_esgotado_durante_a_pergunta(abrir, relogio):
    multipla, falso, *_ = questoes_de_todos_os_tipos()
    simulado = montar_simulado([secao("um", [multipla]), secao("dois", [falso])])

    def demorar_a_responder(titulo, pergunta):
        relogio["seg"] = janela.tela.sessao.segundos_restantes() + 1
        janela.tela.tique()
        return True

    janela = abrir(simulado, perguntar=demorar_a_responder)
    tela = comecar(janela)
    tela.pedir_encerramento()
    # A primeira acabou pelo relógio; o "sim" não pode encerrar também a segunda.
    assert tela.prova.dados["secao_atual"] == "dois"


def test_escuta(abrir, relogio, com_escuta, pedidos):  # noqa: F811
    _, pastas = com_escuta
    tocador = TocadorFalso()
    janela = abrir(pastas=pastas, tocador=tocador)
    tela = comecar(janela)
    assert "O áudio começa em" in tela.faixa_audio.cget("text")
    assert tocador.tocados == []
    espera = tela.sessao.exercicio["audio"]["leitura_previa_seg"]
    relogio["seg"] = espera + 1
    tela.tique()
    tela.tique()
    assert len(tocador.tocados) == 1
    assert "tocando" in tela.faixa_audio.cget("text")


def test_fala(abrir, relogio, pedidos):  # noqa: F811
    simulado = montar_simulado([secao("fala", [fala_livre(), leitura()], habilidade="fala")])
    simulado["sections"][0]["preparo_min"] = 1
    tocador, gravador = TocadorFalso(), GravadorFalso()
    pastas_vozes = VOZES
    janela = abrir(simulado, tocador=tocador, gravador=gravador)
    gravar_json(janela.pastas.raiz / "vozes.json", pastas_vozes)
    tela = comecar(janela)
    assert "Preparo" in tela.situacao_fala.cget("text")
    tecla(janela, "F5")
    assert tocador.tocados == []

    relogio["seg"] = 61
    tecla(janela, "F5")
    assert len(tocador.tocados) == 1 and not gravador.gravando
    esperar(janela, lambda: gravador.gravando)
    assert "GRAVANDO" in tela.situacao_fala.cget("text")
    tecla(janela, "F8")
    assert tela.sessao.questao["id"] == "f1"
    assert "Termine a gravação" in janela.faixa_de_aviso.cget("text")
    tecla(janela, "F5")
    assert "Resposta gravada (00:07)" in tela.situacao_fala.cget("text")

    tecla(janela, "F8")
    tecla(janela, "F5")
    assert gravador.gravando  # a leitura não tem examinador
    janela.fechar()  # fechar no meio guarda o que foi dito
    respostas = ler_json(caminho_do_andamento(simulado["id"], janela.pastas))["respostas"]
    assert set(respostas) == {"f1", "f2"}


def test_trocar_de_exercicio_nao_trava(abrir, relogio, monkeypatch, pedidos):  # noqa: F811
    """O aviso de troca recusada já fez a janela se redesenhar sem parar."""
    simulado = ler_json(Pastas().simulados / "teste-b1-001.json")
    barra = modulo.ctk.CTkScrollbar
    desenhar = barra._draw
    conta = {"total": 0, "dentro": 0}

    def contar(self, *argumentos, **nomeados):
        conta["total"] += 1
        conta["dentro"] += 1
        try:
            if conta["dentro"] > 40:
                raise RuntimeError("o desenho entrou em laço")
            desenhar(self, *argumentos, **nomeados)
        finally:
            conta["dentro"] -= 1

    monkeypatch.setattr(barra, "_draw", contar)
    janela = abrir(simulado)
    shutil.copy(Pastas().raiz / "vozes.json", janela.pastas.raiz)
    tela = comecar(janela)
    questoes, avisos = [], 0
    while janela.tela is tela:
        conta["total"] = 0
        pausa = time.monotonic() + 0.3
        esperar(janela, lambda: time.monotonic() > pausa)
        assert janela.erros == [] and conta["total"] < 60
        questoes.append(tela.sessao.questao["id"])
        if tela.sessao.indice == len(tela.sessao.questoes) - 1:
            tecla(janela, "F9")
            continue
        antes = tela.sessao.indice
        tecla(janela, "F8")
        if tela.sessao.indice == antes:  # recusou, com um aviso: há áudio tocando
            conta["total"] = 0
            pausa = time.monotonic() + 0.3
            esperar(janela, lambda: time.monotonic() > pausa)
            assert janela.faixa_de_aviso.winfo_ismapped() and conta["total"] < 30
            avisos += 1
            relogio["seg"] += 90
            tecla(janela, "F8")
    esperadas = [
        questao["id"]
        for secao_ in simulado["sections"]
        for exercicio in secao_["exercicios"]
        for questao in exercicio["questoes"]
    ]
    assert questoes == esperadas and avisos == 1


def test_defeito_fica_registrado_sem_o_conteudo(abrir, tmp_path):
    janela = abrir()
    try:
        raise ValueError("resposta secreta")
    except ValueError as erro:
        Janela.report_callback_exception(janela, type(erro), erro, erro.__traceback__)
    registro = (tmp_path / "erros.log").read_text(encoding="utf-8")
    assert "ValueError" in registro and "test_janela.py" in registro
    assert "resposta secreta" not in registro.replace('ValueError("resposta secreta")', "")
    assert "erros.log" in janela.faixa_de_aviso.cget("text")


def test_erro_no_audio_nao_comeca_a_prova(abrir, monkeypatch, com_escuta):  # noqa: F811
    simulado, pastas = com_escuta

    def falhar(*_):
        raise ErroDeAudio("falta a voz")

    monkeypatch.setattr(modulo, "preparar_audios", falhar)
    janela = abrir(pastas=pastas)
    janela.abrir(TelaInstrucoes, simulado)
    janela.tela.preparar()
    esperar(janela, lambda: "falta a voz" in janela.tela.situacao.cget("text"))
    assert not caminho_do_andamento(simulado["id"], pastas).exists()
    assert janela.tela.comecar.cget("state") == "normal"


def test_corrige_em_segundo_plano_e_tenta_de_novo(abrir, api):  # noqa: F811
    *_, redacao = questoes_de_todos_os_tipos()
    janela = abrir(montar_simulado([secao("escrita", [redacao], "escrita")]))
    (janela.pastas.raiz / ".env").write_text(f"GEMINI_API_KEY={CHAVE}\n", encoding="utf-8")
    tela = comecar(janela)
    tela.editor.insert("end", "Un petit texte.")
    esperar(janela, lambda: "3 palavra" in tela.contador.cget("text"))
    api.fila = [resposta_da_api({"errado": 1})]
    tecla(janela, "F9")
    esperar(janela, lambda: "não terminou" in janela.tela.situacao.cget("text"))
    assert janela.tela.corrigir.winfo_manager() == "pack"

    api.fila = [resposta_da_api(avaliacao(7))]
    janela.tela.pedir_correcao()
    esperar(janela, lambda: "concluída" in janela.tela.situacao.cget("text"))
    assert "7 de 10" in janela.tela.leitura.texto()
    assert janela.tela.corrigir.winfo_manager() == ""


def test_letra_e_tema_sao_lembrados(abrir, tmp_path):
    janela = abrir()
    for _ in range(30):
        janela.mudar_letra(1)
    janela.trocar_tema()
    janela.update()
    guardadas = Preferencias(Pastas(tmp_path))
    assert (guardadas.tamanho, guardadas.tema) == (modulo.TAMANHO_MAXIMO, "dark")
    guardadas.caminho.write_text(json.dumps({"tamanho": 900, "tema": 3}), encoding="utf-8")
    refeitas = Preferencias(Pastas(tmp_path))
    assert (refeitas.tamanho, refeitas.tema) == (modulo.TAMANHO_PADRAO, "light")
    shutil.rmtree(tmp_path, ignore_errors=True)
