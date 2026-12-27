"""Gravação da fala pelo microfone, em WAV mono de 16 kHz."""

import array
import time
import wave
from pathlib import Path

from app.arquivos import Pastas
from app.audio import ErroDeAudio, Tocador

TAXA = 16000  # amostras por segundo; suficiente para voz
PICO_MINIMO = 150  # abaixo disso (de 32767), o microfone está mudo


class Gravador:
    """Grava uma resposta por vez. O som fica na memória até `parar`."""

    def __init__(self):
        self.entrada = None
        self.pedacos: list[bytes] = []

    def iniciar(self) -> None:
        self.pedacos = []
        try:
            # Importado aqui para o programa abrir mesmo sem recursos de som.
            import sounddevice

            self.entrada = sounddevice.RawInputStream(
                samplerate=TAXA, channels=1, dtype="int16", callback=self._receber
            )
            self.entrada.start()
        except Exception as erro:  # PortAudioError, OSError ou ImportError
            self._fechar()
            raise ErroDeAudio(f"não foi possível usar o microfone: {erro}") from None

    def _receber(self, dados, quadros, tempo, estado) -> None:
        self.pedacos.append(bytes(dados))

    def _fechar(self) -> None:
        if self.entrada is not None:
            try:
                self.entrada.close()
            except Exception:
                pass  # o microfone pode ter sido desconectado
            self.entrada = None

    def parar(self, destino: Path) -> float:
        """Termina, grava o arquivo e devolve a duração em segundos."""
        self._fechar()
        som = b"".join(self.pedacos)
        self.pedacos = []
        amostras = array.array("h", som)
        pico = max(max(amostras, default=0), -min(amostras, default=0))
        if pico < PICO_MINIMO:
            raise ErroDeAudio("o microfone não captou som; confira se ele está ligado")
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(destino), "wb") as arquivo:
                arquivo.setnchannels(1)
                arquivo.setsampwidth(2)
                arquivo.setframerate(TAXA)
                arquivo.writeframes(som)
        except OSError as erro:
            raise ErroDeAudio(f"não foi possível salvar a gravação: {erro}") from None
        return len(amostras) / TAXA

    def cancelar(self) -> None:
        self._fechar()
        self.pedacos = []


def testar_microfone(pastas: Pastas, informar) -> bool:
    """Grava 5 segundos e toca de volta. Nada é enviado nem guardado."""
    caminho = pastas.gravacoes / "teste-do-microfone.wav"
    gravador, tocador = Gravador(), Tocador(pastas)
    try:
        gravador.iniciar()
        informar("Fale alguma coisa. Gravando por 5 segundos...")
        time.sleep(5)
        duracao = gravador.parar(caminho)
        informar("Agora ouça a sua gravação.")
        tocador.tocar(caminho)
        time.sleep(duracao + 0.5)
        informar("Se você se ouviu bem, o microfone está pronto.")
        return True
    except ErroDeAudio as erro:
        informar(f"O teste falhou: {erro}")
        return False
    finally:
        gravador.cancelar()
        tocador.parar()
        caminho.unlink(missing_ok=True)


def comando_microfone(pastas: Pastas) -> int:
    return 0 if testar_microfone(pastas, print) else 1
