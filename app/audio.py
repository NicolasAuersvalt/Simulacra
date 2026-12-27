"""Áudios da escuta: geração com o Piper, linha do tempo e reprodução.

Os áudios são gerados antes da prova e ficam em cache_audio/. O nome do arquivo
depende do conteúdo: se uma fala ou voz mudar, um áudio novo é gerado.
"""

import hashlib
import json
import wave
from dataclasses import dataclass
from pathlib import Path

from app.arquivos import Pastas, ler_json
from app.catalogo import questoes_da_secao

PAUSA_ENTRE_FALAS_SEG = 0.5
# O relógio da tela anda de 1 em 1 segundo. A folga evita cortar o fim do áudio.
FOLGA_SEG = 2


class ErroDeAudio(Exception):
    """O áudio não pôde ser gerado ou tocado."""


@dataclass(frozen=True)
class Audio:
    caminho: Path
    duracao_seg: float


# --- geração -------------------------------------------------------------


def carregar_vozes(idioma: str, pastas: Pastas) -> dict:
    """Lê em vozes.json qual modelo corresponde a F1, F2... no idioma."""
    caminho = pastas.raiz / "vozes.json"
    try:
        vozes = ler_json(caminho)[idioma]
        for nome, voz in vozes.items():
            if not isinstance(voz["modelo"], str):
                raise TypeError(nome)
        return vozes
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise ErroDeAudio(f"não foi possível ler as vozes de {idioma} em {caminho}") from None


def falas_do_simulado(simulado: dict) -> dict[str, list[dict]]:
    """Tudo o que precisa de voz: {id do exercício ou da questão: falas}."""
    falas = {}
    for secao in simulado["sections"]:
        for exercicio, questao in questoes_da_secao(secao):
            if exercicio.get("audio"):
                falas[exercicio["id"]] = exercicio["audio"]["falas"]
            if questao["tipo"] == "fala_livre":
                falas[questao["id"]] = questao["falas_examinador"]
    return falas


def caminho_do_audio(falas: list[dict], vozes: dict, pastas: Pastas) -> Path:
    conteudo = [[vozes.get(fala["voz"]), fala["texto"]] for fala in falas]
    texto = json.dumps([PAUSA_ENTRE_FALAS_SEG, conteudo], sort_keys=True)
    return pastas.cache_audio / f"{hashlib.sha256(texto.encode()).hexdigest()[:24]}.wav"


class Sintetizador:
    """Transforma texto em som. Cada modelo é carregado uma vez só."""

    def __init__(self, vozes: dict, pastas: Pastas):
        self.vozes = vozes
        self.pastas = pastas
        self.modelos = {}

    def falar(self, nome_da_voz: str, texto: str, destino: Path) -> None:
        """Grava uma fala em WAV."""
        # Importado aqui porque demora um pouco e só é preciso ao gerar áudio.
        from piper_tts import PiperVoice, SynthesisConfig

        if nome_da_voz not in self.vozes:
            raise ErroDeAudio(f"a voz {nome_da_voz} não está em vozes.json")
        voz = self.vozes[nome_da_voz]
        modelo = voz["modelo"]
        if modelo not in self.modelos:
            caminho = self.pastas.vozes / f"{modelo}.onnx"
            if not caminho.exists():
                raise ErroDeAudio(f"falta a voz {modelo}; veja a instalação no README")
            self.modelos[modelo] = PiperVoice.load(caminho)
        with wave.open(str(destino), "wb") as arquivo:
            self.modelos[modelo].synthesize_wav(
                texto, arquivo, syn_config=SynthesisConfig(speaker_id=voz.get("falante"))
            )


def gerar_audio(falas: list[dict], sintetizador: Sintetizador, destino: Path) -> None:
    """Junta as falas num único arquivo WAV."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_suffix(".tmp")
    trecho = destino.with_suffix(".fala.tmp")
    try:
        formato, partes = None, []
        for fala in falas:
            sintetizador.falar(fala["voz"], fala["texto"], trecho)
            with wave.open(str(trecho), "rb") as arquivo:
                # (canais, bytes por amostra, amostras por segundo)
                formato_da_fala = arquivo.getparams()[:3]
                som = arquivo.readframes(arquivo.getnframes())
            if formato is not None and formato_da_fala != formato:
                raise ErroDeAudio("as vozes do diálogo têm formatos de som diferentes")
            formato = formato_da_fala
            canais, largura, taxa = formato
            silencio = bytes(int(taxa * PAUSA_ENTRE_FALAS_SEG) * canais * largura)
            partes += [som, silencio]
        with wave.open(str(temporario), "wb") as arquivo:
            arquivo.setnchannels(canais)
            arquivo.setsampwidth(largura)
            arquivo.setframerate(taxa)
            arquivo.writeframes(b"".join(partes))
        temporario.replace(destino)
    finally:
        trecho.unlink(missing_ok=True)
        temporario.unlink(missing_ok=True)


def duracao_do_wav(caminho: Path) -> float:
    with wave.open(str(caminho), "rb") as arquivo:
        return arquivo.getnframes() / arquivo.getframerate()


def preparar_audios(simulado: dict, pastas: Pastas, progresso=lambda feito, total: None):
    """Gera os áudios que faltam. Devolve {id do exercício ou da questão: Audio}."""
    itens = falas_do_simulado(simulado)
    if not itens:
        return {}
    vozes = carregar_vozes(simulado["language"], pastas)
    sintetizador = Sintetizador(vozes, pastas)
    audios = {}
    for numero, (identificador, falas) in enumerate(itens.items(), start=1):
        progresso(numero, len(itens))
        caminho = caminho_do_audio(falas, vozes, pastas)
        try:
            if not caminho.exists():
                gerar_audio(falas, sintetizador, caminho)
            audios[identificador] = Audio(caminho, duracao_do_wav(caminho))
        except ErroDeAudio:
            raise
        except Exception as erro:  # o Piper pode falhar de muitas formas
            raise ErroDeAudio(
                f"falha ao gerar o áudio de {identificador}: {type(erro).__name__}: {erro}"
            ) from erro
    return audios


# --- linha do tempo --------------------------------------------------------


@dataclass(frozen=True)
class Fase:
    nome: str  # leitura, tocando, intervalo ou fim
    audicao: int = 0
    segundos: float = 0  # em "tocando", quanto já passou; nas outras, quanto falta


def fase_do_audio(audio: dict, duracao_seg: float, passados: float) -> Fase:
    """Diz o que acontece `passados` segundos depois de o exercício começar."""
    if passados < audio["leitura_previa_seg"]:
        return Fase("leitura", 1, audio["leitura_previa_seg"] - passados)
    passados -= audio["leitura_previa_seg"]
    for audicao in range(1, audio["audicoes"] + 1):
        if passados < duracao_seg + FOLGA_SEG:
            return Fase("tocando", audicao, passados)
        passados -= duracao_seg + FOLGA_SEG
        if audicao < audio["audicoes"]:
            if passados < audio["intervalo_seg"]:
                return Fase("intervalo", audicao + 1, audio["intervalo_seg"] - passados)
            passados -= audio["intervalo_seg"]
    return Fase("fim")


def tempo_total(audio: dict, duracao_seg: float) -> float:
    """Da leitura prévia ao fim da última audição."""
    return (
        audio["leitura_previa_seg"]
        + audio["audicoes"] * (duracao_seg + FOLGA_SEG)
        + (audio["audicoes"] - 1) * audio["intervalo_seg"]
    )


# --- reprodução --------------------------------------------------------------


class Tocador:
    """Toca um WAV por vez, com o recurso de som do próprio Windows."""

    def __init__(self, pastas: Pastas):
        self.pastas = pastas

    def tocar(self, caminho: Path, desde_seg: float = 0) -> None:
        """Começa a tocar e volta na hora. `desde_seg` serve para retomar a prova."""
        self.parar()
        try:
            import winsound

            if desde_seg > FOLGA_SEG:
                caminho = self._recortar(caminho, desde_seg)
                if caminho is None:
                    return
            opcoes = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
            winsound.PlaySound(str(caminho), opcoes)
        except (ImportError, OSError, RuntimeError, wave.Error, EOFError) as erro:
            raise ErroDeAudio(f"não foi possível tocar o áudio: {erro}") from None

    def _recortar(self, caminho: Path, desde_seg: float) -> Path | None:
        with wave.open(str(caminho), "rb") as origem:
            inicio = int(desde_seg * origem.getframerate())
            if inicio >= origem.getnframes():
                return None
            origem.setpos(inicio)
            parametros = origem.getparams()
            som = origem.readframes(origem.getnframes() - inicio)
        recorte = self.pastas.cache_audio / "continuacao.wav"
        with wave.open(str(recorte), "wb") as destino:
            destino.setparams(parametros)
            destino.writeframes(som)
        return recorte

    def parar(self) -> None:
        try:
            import winsound

            winsound.PlaySound(None, 0)
        except (ImportError, RuntimeError):
            pass
