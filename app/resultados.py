"""Leitura e gravação da pasta resultados/."""

import re
from pathlib import Path

from app.arquivos import Pastas, gravar_json, ler_json

NOME_DO_RESULTADO = re.compile(r"([0-9]+)-results\.json")


def listar_resultados(pastas: Pastas) -> list[tuple[Path, dict]]:
    """Resultados legíveis, do mais antigo para o mais novo.

    Vale o conteúdo, não o nome do arquivo: qualquer .json conta.
    """
    encontrados = []
    for caminho in sorted(pastas.resultados.glob("*.json")):
        try:
            resultado = ler_json(caminho)
        except (OSError, ValueError):
            continue
        if isinstance(resultado, dict) and isinstance(resultado.get("simulado_id"), str):
            encontrados.append((caminho, resultado))
    return encontrados


def ids_finalizados(pastas: Pastas) -> set[str]:
    return {resultado["simulado_id"] for _, resultado in listar_resultados(pastas)}


def proximo_caminho(pastas: Pastas) -> Path:
    """O maior número existente mais um, mesmo que haja buracos na sequência."""
    numeros = [
        int(nome.group(1))
        for caminho in pastas.resultados.glob("*.json")
        if (nome := NOME_DO_RESULTADO.fullmatch(caminho.name))
    ]
    return pastas.resultados / f"{max(numeros, default=0) + 1:03d}-results.json"


def finalizar(prova) -> tuple[Path, dict]:
    """Grava o resultado e só depois apaga o andamento."""
    # Importados aqui porque catalogo.py também usa este módulo.
    from app.correcao import montar_resultado
    from app.prova import caminho_do_andamento

    resultado = montar_resultado(prova.simulado, prova.dados)
    caminho = proximo_caminho(prova.pastas)
    gravar_json(caminho, resultado)
    caminho_do_andamento(prova.simulado["id"], prova.pastas).unlink(missing_ok=True)
    return caminho, resultado


def limpar_andamentos_finalizados(pastas: Pastas) -> None:
    """Remove sobras de uma queda entre gravar o resultado e apagar o andamento."""
    for simulado_id in ids_finalizados(pastas):
        for sobra in pastas.andamento.glob("*.json"):
            if sobra.stem == simulado_id:
                sobra.unlink()
