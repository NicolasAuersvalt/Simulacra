"""Lista os simulados disponíveis e percorre suas questões."""

from app.arquivos import Pastas
from app.resultados import ids_finalizados
from app.validador import validar_arquivo


def carregar_simulados(pastas: Pastas) -> tuple[list[dict], dict[str, list[str]]]:
    """Devolve (simulados válidos, {nome do arquivo: erros})."""
    validos, com_erro = [], {}
    for caminho in sorted(pastas.simulados.glob("*.json")):
        simulado, erros = validar_arquivo(caminho)
        if erros:
            com_erro[caminho.name] = erros
        else:
            validos.append(simulado)
    return validos, com_erro


def nao_finalizados(simulados: list[dict], pastas: Pastas) -> list[dict]:
    finalizados = ids_finalizados(pastas)
    return [s for s in simulados if s["id"] not in finalizados]


def questoes_da_secao(secao: dict) -> list[tuple[dict, dict]]:
    """Pares (exercício, questão), na ordem da prova."""
    return [
        (exercicio, questao)
        for exercicio in secao["exercicios"]
        for questao in exercicio["questoes"]
    ]


def duracao_seg(secao: dict) -> float:
    """Tempo total da seção, com o preparo."""
    return (secao["preparo_min"] + secao["duracao_min"]) * 60
