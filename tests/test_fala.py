"""Fala com microfone, voz e API falsos: nada é gravado de verdade nem enviado."""

import array
import base64
import json
import urllib.error
import wave
from datetime import timedelta

import pytest
from textual.widgets import Button, Static

import app.interface as interface
from app.arquivos import Pastas, gravar_json, ler_json
from app.audio import ErroDeAudio
from app.correcao import comparar_leitura
from app.correcao_ia import comando_corrigir
from app.gravacao import TAXA, Gravador
from app.interface import Aplicativo, TelaProva, TelaResultado
from app.prova import Prova, caminho_do_andamento
from app.resultados import finalizar
from app.validador import validar_simulado
from tests.conftest import INICIO, montar_simulado, secao
from tests.test_audio import VOZES, TocadorFalso, esperar, pedidos  # noqa: F401
from tests.test_correcao_ia import CHAVE, api, avaliacao, resposta_da_api  # noqa: F401
from tests.test_interface import abrir_prova


def fala_livre():
    return {
        "id": "f1",
        "tipo": "fala_livre",
        "enunciado": "Fale.",
        "falas_examinador": [
            {"personagem": "Eva", "voz": "F1", "sotaque": "en-GB", "texto": "Hello."}
        ],
        "duracao_max_seg": 60,
        "criterios": [{"nome": "Língua", "descricao": "Gramática", "pontos": 10}],
        "pontos": 10,
    }


def leitura():
    return {
        "id": "f2",
        "tipo": "leitura_em_voz_alta",
        "enunciado": "Leia.",
        "texto_esperado": "The train leaves at eight.",
        "duracao_max_seg": 30,
        "pontos": 5,
    }


@pytest.fixture
def com_fala(tmp_path):
    simulado = montar_simulado([secao("fala", [fala_livre(), leitura()], habilidade="fala")])
    simulado["sections"][0]["preparo_min"] = 1
    assert validar_simulado(simulado) == []
    pastas = Pastas(tmp_path)
    gravar_json(pastas.simulados / f"{simulado['id']}.json", simulado)
    gravar_json(tmp_path / "vozes.json", VOZES)
    return simulado, pastas


class GravadorFalso:
    def __init__(self, erro=None):
        self.erro, self.gravando, self.arquivos = erro, False, []

    def iniciar(self):
        self.gravando = True

    def parar(self, destino):
        assert self.gravando
        self.gravando = False
        if self.erro:
            raise ErroDeAudio(self.erro)
        destino.parent.mkdir(exist_ok=True)
        destino.write_bytes(b"RIFF")
        self.arquivos.append(destino.name)
        return 7.0


# --- gravador -----------------------------------------------------------------


def test_gravador_salva_wav_e_recusa_silencio(tmp_path):
    gravador = Gravador()
    gravador.pedacos = [array.array("h", [0, 5000, -5000, 0] * TAXA).tobytes()]
    destino = tmp_path / "gravacoes" / "a.wav"
    assert gravador.parar(destino) == 4
    with wave.open(str(destino)) as arquivo:
        assert (arquivo.getframerate(), arquivo.getnchannels()) == (TAXA, 1)

    for silencio in ([], [bytes(TAXA)]):
        gravador.pedacos = silencio
        with pytest.raises(ErroDeAudio, match="não captou som"):
            gravador.parar(tmp_path / "b.wav")
    assert not (tmp_path / "b.wav").exists()


# --- leitura em voz alta ---------------------------------------------------------


@pytest.mark.parametrize(
    "lido, certas, faltaram",
    [
        ("the train leaves at EIGHT", 5, []),
        ("the, euh, the train leaves... at eight", 5, []),
        ("the train live at eight", 4, ["leaves"]),
        ("eight", 1, ["the", "train", "leaves", "at"]),
        ("", 0, ["the", "train", "leaves", "at", "eight"]),
    ],
)
def test_comparar_leitura(lido, certas, faltaram):
    assert comparar_leitura("The train leaves at eight.", lido) == (certas, 5, faltaram)


def test_limite_da_gravacao_no_validador(com_fala):
    simulado, _ = com_fala
    simulado["sections"][0]["exercicios"][0]["questoes"][0]["duracao_max_seg"] = 421
    assert "não pode passar de 420" in validar_simulado(simulado)[0]


# --- prova -------------------------------------------------------------------------


def test_preparo_conta_a_partir_do_inicio_da_secao(com_fala):
    simulado, pastas = com_fala
    prova = Prova.abrir(simulado, pastas, INICIO)
    assert prova.segundos_de_preparo(INICIO + timedelta(seconds=20)) == 40
    assert prova.segundos_de_preparo(INICIO + timedelta(seconds=90)) == 0
    assert prova.segundos_restantes(INICIO) == 11 * 60


async def test_gravacao_na_tela(com_fala, pedidos, monkeypatch):  # noqa: F811
    simulado, pastas = com_fala
    andamento = caminho_do_andamento(simulado["id"], pastas)
    relogio = {"seg": 0}
    monkeypatch.setattr(
        interface, "agora_utc", lambda: INICIO + timedelta(seconds=relogio["seg"])
    )
    tocador, gravador = TocadorFalso(), GravadorFalso()
    async with Aplicativo(pastas, tocador, gravador).run_test(size=(110, 40)) as piloto:
        await abrir_prova(piloto)
        await esperar(piloto, lambda: isinstance(piloto.app.screen, TelaProva))
        tela = piloto.app.screen

        def situacao():
            return str(tela.query_one("#situacao-fala", Static).render())

        # Durante o preparo não grava.
        assert "Preparo" in situacao() and tela.query_one("#gravar", Button).disabled
        await piloto.press("f5")
        assert tela.etapa_da_fala is None and tocador.tocados == []

        # O examinador fala primeiro; a gravação começa sozinha.
        relogio["seg"] = 61
        await piloto.press("f5")
        await piloto.pause()
        assert len(tocador.tocados) == 1 and not gravador.gravando
        await esperar(piloto, lambda: gravador.gravando)
        assert "GRAVANDO" in situacao()
        await piloto.press("f8")  # não sai da questão enquanto grava
        await piloto.pause()
        assert tela.questao["id"] == "f1"

        await piloto.press("f5")
        await piloto.pause()
        assert "Resposta gravada (00:07)" in situacao()
        assert ler_json(andamento)["respostas"]["f1"] == {
            "arquivo": gravador.arquivos[0],
            "duracao_seg": 7.0,
        }
        await piloto.press("f5")  # uma só tentativa
        await piloto.pause()
        assert not gravador.gravando and len(tocador.tocados) == 1

        # Na leitura não há examinador. O fim da seção guarda o que foi dito.
        await piloto.press("f8", "f5")
        await piloto.pause()
        assert gravador.gravando
        relogio["seg"] = 11 * 60
        await tela.tique()
        await piloto.pause()
        assert isinstance(piloto.app.screen, TelaResultado)
        texto = str(piloto.app.screen.query_one("#resultado", Static).render())
        assert texto.count("gravação de 00:07, à espera de correção") == 2
    assert len(gravador.arquivos) == 2


async def test_limite_da_fala_e_fechar_no_meio(com_fala, pedidos, monkeypatch):  # noqa: F811
    simulado, pastas = com_fala
    andamento = caminho_do_andamento(simulado["id"], pastas)
    monkeypatch.setattr(interface, "agora_utc", lambda: INICIO + timedelta(seconds=momento[0]))
    momento = [0]
    gravador = GravadorFalso()
    async with Aplicativo(pastas, TocadorFalso(), gravador).run_test(size=(110, 40)) as piloto:
        await abrir_prova(piloto)
        await esperar(piloto, lambda: isinstance(piloto.app.screen, TelaProva))
        tela = piloto.app.screen
        momento[0] = 61
        await piloto.press("f5")
        await esperar(piloto, lambda: gravador.gravando)
        tela.inicio_da_gravacao -= 60
        await tela.tique()
        assert not gravador.gravando  # chegou a duracao_max_seg
        await piloto.press("f8", "f5")
        await piloto.pause()
        assert gravador.gravando
        await piloto.press("ctrl+q")
    assert set(ler_json(andamento)["respostas"]) == {"f1", "f2"}


async def test_microfone_mudo_permite_tentar_de_novo(com_fala, pedidos, monkeypatch):  # noqa: F811
    simulado, pastas = com_fala
    momento = [0]
    monkeypatch.setattr(interface, "agora_utc", lambda: INICIO + timedelta(seconds=momento[0]))
    gravador = GravadorFalso(erro="o microfone não captou som")
    async with Aplicativo(pastas, TocadorFalso(), gravador).run_test(size=(110, 40)) as piloto:
        await abrir_prova(piloto)
        await esperar(piloto, lambda: isinstance(piloto.app.screen, TelaProva))
        momento[0] = 61
        await piloto.press("f8", "f5", "f5")
        await piloto.pause()
        tela = piloto.app.screen
        assert tela.prova.resposta("f2") is None
        gravador.erro = None
        await piloto.press("f5", "f5")
        await piloto.pause()
        assert tela.prova.resposta("f2") is not None


# --- correção ----------------------------------------------------------------------


@pytest.fixture
def fala_pendente(com_fala):
    simulado, pastas = com_fala
    (pastas.raiz / ".env").write_text(f"GEMINI_API_KEY={CHAVE}\n", encoding="utf-8")
    prova = Prova.abrir(simulado, pastas, INICIO)
    pastas.gravacoes.mkdir()
    for questao_id in ("f1", "f2"):
        (pastas.gravacoes / f"{questao_id}.wav").write_bytes(f"som-{questao_id}".encode())
        prova.registrar_gravacao(questao_id, f"{questao_id}.wav", 5)
    prova.encerrar_secao(INICIO)
    caminho, resultado = finalizar(prova)
    assert resultado["correcao"] == "pendente"
    return caminho, pastas


def transcrito(texto):
    return resposta_da_api({"transcricao": texto})


def avaliada(nota=8):
    return resposta_da_api({**avaliacao(nota), "pronuncia": "Clara."})


def test_transcreve_avalia_e_pontua(api, fala_pendente):  # noqa: F811
    caminho, pastas = fala_pendente
    api.fila = [transcrito("euh I like, I like tea"), avaliada(), transcrito("the train live at eight")]
    assert comando_corrigir(pastas) == 0
    resultado = ler_json(caminho)
    livre, lida = resultado["questoes"]
    assert livre["transcricao"] == "euh I like, I like tea"
    assert (livre["pontos"], livre["avaliacao"]["pronuncia"]) == (8, "Clara.")
    assert lida["pontos"] == 4  # 4 de 5 palavras, valendo 5 pontos
    assert lida["avaliacao"]["palavras_que_faltaram"] == ["leaves"]
    assert resultado["aprovacao"]["situacao"] == "aprovado"

    corpos = [json.loads(p.data) for p in api.pedidos]
    assert base64.b64decode(corpos[0]["input"][1]["data"]) == b"som-f1"
    assert corpos[0]["input"][1]["mime_type"] == "audio/wav"
    assert all(corpo["store"] is False for corpo in corpos)
    enviado = json.loads(corpos[1]["input"][0]["text"])
    assert enviado["transcricao_da_candidata"].startswith("euh")
    # O texto esperado não vai junto, para não "ajudar" a transcrição.
    assert "train" not in json.dumps(corpos[2])


def test_falha_na_avaliacao_nao_refaz_a_transcricao(api, fala_pendente):  # noqa: F811
    caminho, pastas = fala_pendente
    sem_rede = [urllib.error.URLError("rede")] * 3
    api.fila = [transcrito("I like tea"), *sem_rede, *sem_rede]
    assert comando_corrigir(pastas) == 1
    livre, lida = ler_json(caminho)["questoes"]
    assert livre["transcricao"] == "I like tea" and livre["situacao"] == "pendente"
    assert "transcricao" not in lida

    api.pedidos.clear()
    api.fila = [avaliada(), transcrito("the train leaves at eight")]
    assert comando_corrigir(pastas) == 0
    assert len(api.pedidos) == 2
    assert ler_json(caminho)["correcao"] == "completa"


def test_sem_fala_audivel_vale_zero_sem_pedir_avaliacao(api, fala_pendente):  # noqa: F811
    caminho, pastas = fala_pendente
    api.fila = [transcrito(" "), transcrito("")]
    assert comando_corrigir(pastas) == 0
    assert [q["pontos"] for q in ler_json(caminho)["questoes"]] == [0, 0]


def test_gravacao_apagada_ou_transcricao_estranha_ficam_pendentes(
    api, fala_pendente, capsys  # noqa: F811
):
    caminho, pastas = fala_pendente
    (pastas.gravacoes / "f1.wav").unlink()
    api.fila = [resposta_da_api({"transcricao": 3})]
    assert comando_corrigir(pastas) == 1
    saida = capsys.readouterr().out
    assert "f1.wav não foi encontrada" in saida and "fora do formato" in saida
    assert ler_json(caminho)["correcao"] == "pendente"


async def test_resultado_da_fala_na_tela(api, fala_pendente):  # noqa: F811
    caminho, pastas = fala_pendente
    api.fila = [transcrito("I likes tea"), avaliada(), transcrito("the train")]
    comando_corrigir(pastas)
    aplicativo = Aplicativo(pastas, TocadorFalso(), GravadorFalso())
    async with aplicativo.run_test(size=(110, 40)) as piloto:
        await aplicativo.push_screen(TelaResultado(caminho, ler_json(caminho)))
        await piloto.pause()
        texto = str(aplicativo.screen.query_one("#resultado", Static).render())
    assert "I likes tea" in texto
    assert "Pronúncia (só indicativo): Clara." in texto
    assert "Palavras certas: 2 de 5" in texto
    assert "Faltaram: leaves, at, eight" in texto
