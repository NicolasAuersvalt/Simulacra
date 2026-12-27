"""Lista os simulados disponíveis e diz o que já dá para avaliar neles."""

from app.arquivos import Pastas
from app.resultados import ids_finalizados
from app.validador import validar_arquivo

# Escuta e fala chegam nas etapas 3 e 4. Até lá, são puladas.
HABILIDADES_SEM_SUPORTE = ("escuta", "fala")
TIPOS_SEM_SUPORTE = ("fala_livre", "leitura_em_voz_alta")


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


def questao_avaliavel(exercicio: dict, questao: dict) -> bool:
    return (
        exercicio["habilidade"] not in HABILIDADES_SEM_SUPORTE
        and not exercicio.get("audio")
        and questao["tipo"] not in TIPOS_SEM_SUPORTE
    )


def questoes_avaliaveis(secao: dict) -> list[tuple[dict, dict]]:
    """Pares (exercício, questão) que o programa já consegue aplicar."""
    return [
        (exercicio, questao)
        for exercicio in secao["exercicios"]
        for questao in exercicio["questoes"]
        if questao_avaliavel(exercicio, questao)
    ]


def duracao_seg(secao: dict) -> float:
    """Tempo total da seção, com o preparo."""
    return (secao["preparo_min"] + secao["duracao_min"]) * 60
