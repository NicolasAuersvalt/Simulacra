"""Escuta com sintetizador e tocador falsos: nenhum teste gera voz nem faz som."""

import wave
from datetime import timedelta

import pytest
from textual.widgets import OptionList, Static

import app.audio as audio
import app.interface as interface
from app.arquivos import Pastas, gravar_json, ler_json
from app.audio import ErroDeAudio, Fase, fase_do_audio, preparar_audios, tempo_total
from app.interface import Aplicativo, TelaInstrucoes, TelaProva
from app.prova import Prova, caminho_do_andamento
from tests.conftest import INICIO, montar_simulado, questao_multipla, secao
from tests.test_interface import abrir_prova

VOZES = {"English": {"F1": {"modelo": "a"}, "M1": {"modelo": "b", "falante": 1}}}


@pytest.fixture
def pedidos(monkeypatch):
    """Troca o Piper por meio segundo de silêncio e anota o que foi pedido."""
    lista = []

    def falar(self, voz, texto, destino):
        if voz not in self.vozes:
            raise ErroDeAudio("sem voz")
        lista.append((voz, texto))
        with wave.open(str(destino), "wb") as arquivo:
            arquivo.setnchannels(1)
            arquivo.setsampwidth(2)
            arquivo.setframerate(1000)
            arquivo.writeframes(bytes(1000))

    monkeypatch.setattr(audio.Sintetizador, "falar", falar)
    return lista


@pytest.fixture
def com_escuta(tmp_path):
    """Simulado com dois exercícios de escuta e uma seção de leitura."""
    oral = secao("oral", [questao_multipla("e1"), questao_multipla("e2")], habilidade="escuta")
    outro = secao("oralb", [questao_multipla("e3")], habilidade="escuta")
    oral["exercicios"] += outro["exercicios"]
    oral["pontuacao_maxima"] = 15
    primeiro = oral["exercicios"][0]["audio"]
    primeiro.update(leitura_previa_seg=30, intervalo_seg=20)
    primeiro["falas"].append(
        {"personagem": "Bob", "voz": "M1", "sotaque": "en-GB", "texto": "Hi."}
    )
    simulado = montar_simulado([oral, secao("leitura", [questao_multipla("q1")])])
    pastas = Pastas(tmp_path)
    gravar_json(pastas.simulados / f"{simulado['id']}.json", simulado)
    gravar_json(tmp_path / "vozes.json", VOZES)
    return simulado, pastas


class TocadorFalso:
    def __init__(self):
        self.tocados, self.paradas = [], 0

    def tocar(self, caminho, desde_seg=0):
        self.tocados.append((caminho.name, desde_seg))

    def parar(self):
        self.paradas += 1


REGRAS = {"audicoes": 2, "leitura_previa_seg": 30, "intervalo_seg": 20}


@pytest.mark.parametrize(
    "passados, esperada",
    [
        (0, Fase("leitura", 1, 30)),
        (29, Fase("leitura", 1, 1)),
        (30, Fase("tocando", 1, 0)),
        (41, Fase("tocando", 1, 11)),
        (42, Fase("intervalo", 2, 20)),  # 30 + 10 de áudio + 2 de folga
        (62, Fase("tocando", 2, 0)),
        (74, Fase("fim")),
        (9999, Fase("fim")),
    ],
)
def test_linha_do_tempo(passados, esperada):
    assert fase_do_audio(REGRAS, 10, passados) == esperada


def test_uma_audicao_sem_intervalo_e_tempo_total():
    regras = {"audicoes": 1, "leitura_previa_seg": 0, "intervalo_seg": 99}
    assert fase_do_audio(regras, 10, 0) == Fase("tocando", 1, 0)
    assert fase_do_audio(regras, 10, 12) == Fase("fim")
    assert tempo_total(regras, 10) == 12
    assert tempo_total(REGRAS, 10) == 74


def test_gera_um_wav_por_exercicio_e_reaproveita(com_escuta, pedidos):
    simulado, pastas = com_escuta
    audios = preparar_audios(simulado, pastas)
    assert list(audios) == ["oral-1", "oralb-1"]
    assert pedidos[:2] == [("F1", "Hello."), ("M1", "Hi.")]
    # Duas falas de 0,5 s, cada uma seguida de 0,5 s de silêncio.
    assert audios["oral-1"].duracao_seg == 2
    assert not list(pastas.cache_audio.glob("*.tmp"))

    pedidos.clear()
    assert preparar_audios(simulado, pastas) == audios
    assert pedidos == []


def test_mudar_fala_ou_voz_gera_audio_novo(com_escuta, pedidos):
    simulado, pastas = com_escuta
    antes = preparar_audios(simulado, pastas)["oral-1"].caminho
    simulado["sections"][0]["exercicios"][0]["audio"]["falas"][0]["texto"] = "Bye."
    meio = preparar_audios(simulado, pastas)["oral-1"].caminho
    gravar_json(pastas.raiz / "vozes.json", {"English": {"F1": {"modelo": "z"}, "M1": {"modelo": "b"}}})
    depois = preparar_audios(simulado, pastas)["oral-1"].caminho
    assert len({antes, meio, depois}) == 3


def test_falha_na_geracao_nao_deixa_audio_pela_metade(com_escuta, pedidos):
    simulado, pastas = com_escuta
    gravar_json(pastas.raiz / "vozes.json", {"English": {"F1": {"modelo": "a"}}})
    with pytest.raises(ErroDeAudio):
        preparar_audios(simulado, pastas)
    assert list(pastas.cache_audio.iterdir()) == []


@pytest.mark.parametrize("conteudo", ["{", "[]", "{}", '{"English": {"F1": "a"}}'])
def test_vozes_json_estragado(com_escuta, conteudo):
    simulado, pastas = com_escuta
    (pastas.raiz / "vozes.json").write_text(conteudo, encoding="utf-8")
    with pytest.raises(ErroDeAudio):
        preparar_audios(simulado, pastas)


def test_modelo_que_nao_foi_baixado(com_escuta):
    simulado, pastas = com_escuta
    with pytest.raises(ErroDeAudio, match="falta a voz a"):
        preparar_audios(simulado, pastas)


def test_recorte_para_retomar_o_audio(tmp_path):
    pastas = Pastas(tmp_path)
    pastas.cache_audio.mkdir()
    caminho = pastas.cache_audio / "x.wav"
    with wave.open(str(caminho), "wb") as arquivo:
        arquivo.setnchannels(1)
        arquivo.setsampwidth(2)
        arquivo.setframerate(1000)
        arquivo.writeframes(bytes(20000))  # 10 segundos
    tocador = audio.Tocador(pastas)
    assert audio.duracao_do_wav(tocador._recortar(caminho, 4)) == 6
    assert tocador._recortar(caminho, 10) is None


def test_reabrir_nao_reinicia_o_audio(com_escuta):
    simulado, pastas = com_escuta
    prova = Prova.abrir(simulado, pastas, INICIO)
    assert prova.segundos_do_audio("oral-1", INICIO) == 0
    depois = INICIO + timedelta(seconds=45)
    assert Prova.abrir(simulado, pastas, depois).segundos_do_audio("oral-1", depois) == 45


def prova_pronta(piloto):
    """A tela da prova abriu e terminou de ser montada (o relógio é o último passo)."""
    tela = piloto.app.screen
    if not isinstance(tela, TelaProva) or not tela.query("#relogio"):
        return False
    return str(tela.query_one("#relogio", Static).render()) != ""


async def esperar(piloto, condicao):
    for _ in range(200):
        await piloto.pause(0.02)
        if condicao():
            return
    raise AssertionError("a tela esperada não apareceu")


async def test_prova_com_escuta(com_escuta, pedidos, monkeypatch):
    simulado, pastas = com_escuta
    andamento = caminho_do_andamento(simulado["id"], pastas)
    atraso = {"seg": 0}
    monkeypatch.setattr(
        interface, "agora_utc", lambda: INICIO + timedelta(seconds=atraso["seg"])
    )

    tocador = TocadorFalso()
    async with Aplicativo(pastas, tocador).run_test(size=(110, 35)) as piloto:
        await abrir_prova(piloto)
        await esperar(piloto, lambda: prova_pronta(piloto))
        tela = piloto.app.screen
        faixa = tela.query_one("#faixa-audio", Static)
        assert faixa.display and "Leia as questões" in str(faixa.render())
        assert tocador.tocados == []

        # Dentro do exercício pode navegar; para outro, só depois do áudio.
        await piloto.press("f8")
        await piloto.pause()
        assert tela.questao["id"] == "e2"
        await piloto.press("f8")
        await piloto.pause()
        assert tela.questao["id"] == "e2"

        atraso["seg"] = 31  # primeira audição
        await tela.tique()
        await tela.tique()
        assert len(tocador.tocados) == 1 and tocador.tocados[0][1] == 1
        atraso["seg"] = 40  # intervalo (30 + 2 de áudio + 2 de folga = 34)
        await tela.tique()
        assert "Audição 2 de 2 em" in str(faixa.render())
        assert len(tocador.tocados) == 1
        await piloto.press("ctrl+q")
    assert tocador.paradas >= 1

    # Reabrir no meio da segunda audição continua dali, sem recomeçar.
    atraso["seg"] = 57
    tocador = TocadorFalso()
    async with Aplicativo(pastas, tocador).run_test(size=(110, 35)) as piloto:
        await abrir_prova(piloto)
        await esperar(piloto, lambda: prova_pronta(piloto))
        tela = piloto.app.screen
        assert len(tocador.tocados) == 1 and tocador.tocados[0][1] == 3
        atraso["seg"] = 100
        await tela.tique()
        assert "Áudio encerrado" in str(tela.query_one("#faixa-audio", Static).render())
        assert len(tocador.tocados) == 1  # nunca uma terceira audição

        await piloto.press("f8", "f8")
        await piloto.pause()
        assert tela.questao["id"] == "e3"
        assert len(tocador.tocados) == 2
        assert set(ler_json(andamento)["audios"]) == {"oral-1", "oralb-1"}

        await piloto.press("f9")
        await piloto.pause()
        paradas = tocador.paradas
        await piloto.click("#confirmar")
        await piloto.pause()
        assert tela.prova.secao_atual["id"] == "leitura"
        assert tocador.paradas > paradas
        assert not tela.query_one("#faixa-audio", Static).display


async def test_erro_no_audio_nao_comeca_a_prova(com_escuta):
    simulado, pastas = com_escuta  # sem o Piper falso, falta o modelo "a"
    async with Aplicativo(pastas, TocadorFalso()).run_test(size=(110, 35)) as piloto:
        await abrir_prova(piloto)
        tela = piloto.app.screen
        await esperar(piloto, lambda: not tela.preparando)
        assert isinstance(piloto.app.screen, TelaInstrucoes)
        assert "falta a voz a" in str(tela.query_one("#situacao-audio", Static).render())
    assert not caminho_do_andamento(simulado["id"], pastas).exists()


async def test_erro_ao_tocar_avisa_e_a_prova_segue(com_escuta, pedidos, monkeypatch):
    simulado, pastas = com_escuta
    simulado["sections"][0]["exercicios"][0]["audio"]["leitura_previa_seg"] = 0
    gravar_json(pastas.simulados / f"{simulado['id']}.json", simulado)

    class Mudo(TocadorFalso):
        def tocar(self, caminho, desde_seg=0):
            super().tocar(caminho, desde_seg)
            raise ErroDeAudio("sem placa de som")

    tocador = Mudo()
    async with Aplicativo(pastas, tocador).run_test(size=(110, 35)) as piloto:
        await abrir_prova(piloto)
        await esperar(piloto, lambda: prova_pronta(piloto))
        await piloto.app.screen.tique()
        assert len(tocador.tocados) == 1  # não insiste a cada segundo
        assert piloto.app.screen.prova.secao_atual["id"] == "oral"


async def test_voltar_durante_a_preparacao_nao_abre_a_prova(com_escuta, pedidos, monkeypatch):
    import threading

    simulado, pastas = com_escuta
    liberar, terminou = threading.Event(), threading.Event()
    original = interface.preparar_audios

    def devagar(*argumentos):
        try:
            liberar.wait(5)
            return original(*argumentos)
        finally:
            terminou.set()

    monkeypatch.setattr(interface, "preparar_audios", devagar)
    async with Aplicativo(pastas, TocadorFalso()).run_test(size=(110, 35)) as piloto:
        await abrir_prova(piloto)
        await piloto.press("escape")
        await piloto.pause()
        liberar.set()
        await esperar(piloto, terminou.is_set)
        await piloto.pause(0.1)
        assert piloto.app.screen.query(OptionList)
    assert not caminho_do_andamento(simulado["id"], pastas).exists()
