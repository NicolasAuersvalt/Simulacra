"""Registro de defeitos em erros.log, na pasta do projeto (ignorado pelo Git).

Guarda só a hora, o tipo do erro e as linhas do programa. A mensagem do erro
fica de fora, porque poderia trazer uma resposta ou um trecho da prova.
"""

import faulthandler
import traceback
from datetime import datetime
from pathlib import Path

from app.arquivos import Pastas

SEGUNDOS_SEM_RESPONDER = 20

_arquivo = None  # precisa ficar aberto enquanto o programa roda


def caminho_do_registro(pastas: Pastas) -> Path:
    return pastas.raiz / "erros.log"


def registrar(pastas: Pastas, erro: BaseException) -> None:
    linhas = "".join(
        f"  {trecho.filename}:{trecho.lineno} em {trecho.name}\n"
        for trecho in traceback.extract_tb(erro.__traceback__)
    )
    try:
        with open(caminho_do_registro(pastas), "a", encoding="utf-8") as arquivo:
            arquivo.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {type(erro).__name__}\n{linhas}\n")
    except OSError:
        pass  # sem registro, mas o programa segue


def vigiar_quedas(pastas: Pastas) -> None:
    """Registra também as quedas que o Python não consegue tratar."""
    global _arquivo
    try:
        _arquivo = open(caminho_do_registro(pastas), "a", encoding="utf-8")
        faulthandler.enable(_arquivo)
    except OSError:
        _arquivo = None


def ainda_respondendo() -> None:
    """Se não for chamada de novo a tempo, registra onde o programa travou."""
    if _arquivo is not None:
        faulthandler.dump_traceback_later(SEGUNDOS_SEM_RESPONDER, file=_arquivo)


def parar_vigilancia() -> None:
    faulthandler.cancel_dump_traceback_later()
