"""Correção das questões objetivas, notas, estatísticas e aprovação."""

import difflib
import re
import unicodedata
from datetime import datetime

from app.catalogo import duracao_seg

TIPOS_OBJETIVOS = ("multipla_escolha", "verdadeiro_falso", "texto_curto")


def arredondar(valor: float) -> float:
    """Evita que 0.1 + 0.2 vire 0.30000000000000004 na nota."""
    return round(valor, 4)


def percentual(pontos: float, maximo: float) -> float | None:
    return round(100 * pontos / maximo, 1) if maximo else None


def contar_palavras(texto: str) -> int:
    """Conta trechos separados por espaço que tenham alguma letra ou número."""
    return sum(any(c.isalnum() for c in trecho) for trecho in texto.split())


def normalizar(texto: str) -> str:
    """Ignora maiúsculas e espaços extras. Acentos contam.

    O apóstrofo curvo (’) e o reto (') são tratados como o mesmo sinal.
    """
    texto = unicodedata.normalize("NFC", texto).replace("’", "'")
    return " ".join(texto.casefold().split())


def comparar_leitura(esperado: str, transcricao: str) -> tuple[int, int, list[str]]:
    """Compara, palavra a palavra e em ordem, o que foi lido com o texto.

    Devolve (palavras certas, palavras do texto, palavras do texto que faltaram).
    Pontuação e maiúsculas são ignoradas; hesitações a mais não descontam.
    """
    texto = re.findall(r"[^\W_]+", normalizar(esperado))
    lido = re.findall(r"[^\W_]+", normalizar(transcricao))
    comparador = difflib.SequenceMatcher(None, texto, lido, autojunk=False)
    achadas = {
        bloco.a + deslocamento
        for bloco in comparador.get_matching_blocks()
        for deslocamento in range(bloco.size)
    }
    faltaram = [palavra for i, palavra in enumerate(texto) if i not in achadas]
    return len(achadas), len(texto), faltaram


def resposta_correta(questao: dict):
    if questao["tipo"] == "texto_curto":
        return questao["respostas_aceitas"]
    return questao.get("resposta")


def acertou(questao: dict, resposta) -> bool:
    if resposta is None:
        return False
    if questao["tipo"] == "texto_curto":
        aceitas = {normalizar(aceita) for aceita in questao["respostas_aceitas"]}
        return normalizar(resposta) in aceitas
    return resposta == questao["resposta"]


def corrigir_questao(secao: dict, exercicio: dict, questao: dict, dados: dict) -> dict:
    """Situação: corrigida ou pendente (espera a IA)."""
    resposta = dados["respostas"].get(questao["id"])
    item = {
        "id": questao["id"],
        "secao": secao["id"],
        "exercicio": exercicio["id"],
        "habilidade": exercicio["habilidade"],
        "tipo": questao["tipo"],
        "situacao": "corrigida",
        "resposta": resposta,
        "pontos": 0,
        "pontuacao_maxima": questao["pontos"],
        "tempo_seg": dados["tempo_por_questao_seg"].get(questao["id"]),
    }
    if questao["tipo"] in TIPOS_OBJETIVOS:
        certa = acertou(questao, resposta)
        item.update(
            resposta_correta=resposta_correta(questao),
            acertou=certa,
            pontos=questao["pontos"] if certa else 0,
        )
    else:
        item["avaliacao"] = None
        if questao["tipo"] == "redacao":
            item.update(
                palavras=contar_palavras(resposta or ""),
                min_palavras=questao["min_palavras"],
            )
        # Resposta em branco vale zero e não precisa de correção por IA.
        if resposta is not None:
            item.update(situacao="pendente", pontos=None)
    return item


def somar(itens: list[dict]) -> dict:
    """Soma os pontos de um conjunto de questões já corrigidas."""

    def maximo(situacao: str) -> float:
        return arredondar(
            sum(i["pontuacao_maxima"] for i in itens if i["situacao"] == situacao)
        )

    pontos = arredondar(sum(i["pontos"] for i in itens if i["situacao"] == "corrigida"))
    return {
        "pontos": pontos,
        "pontuacao_maxima": arredondar(sum(i["pontuacao_maxima"] for i in itens)),
        "pontos_corrigidos": maximo("corrigida"),
        "pontos_pendentes": maximo("pendente"),
        "pontos_nao_avaliados": maximo("nao_avaliada"),
        "percentual_do_corrigido": percentual(pontos, maximo("corrigida")),
    }


def calcular_aprovacao(aprovacao: dict, secoes: dict, habilidades: dict) -> dict:
    """Decide a aprovação a partir das notas por seção e por habilidade.

    `secoes` e `habilidades` são dicionários {id: resultado de somar()}.
    """
    metodo = aprovacao["metodo"]
    resposta = {"metodo": metodo, "situacao": "nao_declarada", "motivo": None}

    if any(s["pontos_nao_avaliados"] for s in secoes.values()):
        resposta["motivo"] = "há partes da prova que não foram avaliadas"
        return resposta
    if any(s["pontos_pendentes"] for s in secoes.values()):
        resposta["motivo"] = "há correção pendente"
        return resposta

    if metodo == "media":
        percentuais = [
            100 * h["pontos"] / h["pontuacao_maxima"] for h in habilidades.values()
        ]
        resposta["media_percentual"] = round(sum(percentuais) / len(percentuais), 1)
        resposta["motivo"] = "a conversão oficial da nota varia entre edições"
        return resposta

    falhas = []
    total = arredondar(sum(s["pontos"] for s in secoes.values()))
    if total < aprovacao["minimo_total"]:
        falhas.append(f"total {total:g}, mínimo {aprovacao['minimo_total']:g}")
    if metodo == "soma":
        minimo = aprovacao["minimo_por_secao"]
        for secao_id, secao in secoes.items():
            if secao["pontos"] < minimo:
                falhas.append(f"{secao_id} {secao['pontos']:g}, mínimo {minimo:g}")
    else:
        for grupo in aprovacao["grupos"]:
            pontos = arredondar(sum(secoes[i]["pontos"] for i in grupo["secoes"]))
            if pontos < grupo["minimo"]:
                nomes = " + ".join(grupo["secoes"])
                falhas.append(f"{nomes} {pontos:g}, mínimo {grupo['minimo']:g}")

    resposta["situacao"] = "reprovado" if falhas else "aprovado"
    resposta["motivo"] = "; ".join(falhas) or None
    return resposta


def montar_resultado(simulado: dict, dados: dict) -> dict:
    """Transforma o andamento de uma prova terminada no resultado final."""
    questoes, secoes = [], {}
    for secao in simulado["sections"]:
        da_secao = [
            corrigir_questao(secao, exercicio, questao, dados)
            for exercicio in secao["exercicios"]
            for questao in exercicio["questoes"]
        ]
        questoes += da_secao
        situacao = dados["secoes"][secao["id"]]
        tempo_usado = None
        if situacao["inicio"] and situacao["fim"]:
            inicio = datetime.fromisoformat(situacao["inicio"])
            fim = datetime.fromisoformat(situacao["fim"])
            tempo_usado = round((fim - inicio).total_seconds(), 1)
        secoes[secao["id"]] = {
            "titulo": secao["titulo"],
            "estado": situacao["estado"],
            "encerramento": situacao["motivo"],
            "tempo_usado_seg": tempo_usado,
            "tempo_disponivel_seg": duracao_seg(secao),
        }

    resultado = {
        "simulado_id": simulado["id"],
        "idioma": simulado["language"],
        "nivel": simulado["level"],
        "prova": simulado["exam"],
        "inicio": dados["inicio"],
        "fim": dados["fim"],
        "secoes": secoes,
        "questoes": questoes,
    }
    atualizar_totais(resultado, simulado["aprovacao"])
    return resultado


def atualizar_totais(resultado: dict, regra_de_aprovacao: dict) -> None:
    """Refaz somas, estatísticas e aprovação a partir das questões.

    Usada ao terminar a prova e de novo depois da correção por IA.
    """
    questoes, secoes = resultado["questoes"], resultado["secoes"]
    for secao_id, secao in secoes.items():
        secao.update(somar([q for q in questoes if q["secao"] == secao_id]))

    habilidades = {
        habilidade: somar([q for q in questoes if q["habilidade"] == habilidade])
        for habilidade in dict.fromkeys(q["habilidade"] for q in questoes)
    }

    tipos = {}
    for tipo in TIPOS_OBJETIVOS:
        do_tipo = [q for q in questoes if q["tipo"] == tipo and q["situacao"] == "corrigida"]
        if do_tipo:
            acertos = sum(q["acertou"] for q in do_tipo)
            tipos[tipo] = {
                "acertos": acertos,
                "questoes": len(do_tipo),
                "percentual": percentual(acertos, len(do_tipo)),
            }

    pendente = any(q["situacao"] == "pendente" for q in questoes)
    nao_avaliada = any(q["situacao"] == "nao_avaliada" for q in questoes)
    resultado.update(
        correcao="pendente" if pendente else "completa",
        nota_parcial=pendente or nao_avaliada,
        nota=somar(questoes),
        aprovacao=calcular_aprovacao(regra_de_aprovacao, secoes, habilidades),
        habilidades=habilidades,
        tipos_de_questao=tipos,
    )
