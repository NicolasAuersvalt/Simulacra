"""Pastas do projeto e leitura/gravação de JSON."""

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

RAIZ_DO_PROJETO = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Pastas:
    """Onde ficam os dados. Nos testes, a raiz é uma pasta temporária."""

    raiz: Path = RAIZ_DO_PROJETO

    @property
    def simulados(self) -> Path:
        return self.raiz / "simulados"

    @property
    def andamento(self) -> Path:
        return self.raiz / "andamento"

    @property
    def resultados(self) -> Path:
        return self.raiz / "resultados"

    @property
    def cache_audio(self) -> Path:
        return self.raiz / "cache_audio"

    @property
    def gravacoes(self) -> Path:
        return self.raiz / "gravacoes"

    @property
    def vozes(self) -> Path:
        return self.raiz / "vozes"


def _recusar_chave_repetida(pares):
    """O Python aceita chaves repetidas e fica com a última; aqui isso é erro."""
    objeto = {}
    for chave, valor in pares:
        if chave in objeto:
            raise ValueError(f"chave repetida no JSON: {chave!r}")
        objeto[chave] = valor
    return objeto


def ler_json(caminho: Path):
    """Lê um JSON em UTF-8. Lança ValueError se o conteúdo for inválido."""
    texto = caminho.read_text(encoding="utf-8-sig")
    return json.loads(texto, object_pairs_hook=_recusar_chave_repetida)


def gravar_json(caminho: Path, dados) -> None:
    """Grava num arquivo temporário e troca no final.

    Assim, uma queda no meio da gravação não estraga o arquivo que já existia.
    """
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_name(caminho.name + ".tmp")
    with temporario.open("w", encoding="utf-8", newline="\n") as arquivo:
        json.dump(dados, arquivo, ensure_ascii=False, indent=2)
        arquivo.flush()
        os.fsync(arquivo.fileno())

    # No Windows, o antivírus pode segurar o arquivo por um instante.
    for tentativa in range(5):
        try:
            os.replace(temporario, caminho)
            return
        except PermissionError:
            if tentativa == 4:
                raise
            time.sleep(0.05)
