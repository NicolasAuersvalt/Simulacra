"""Conversa com a API do Gemini, só com a biblioteca padrão do Python.

Formato conferido em dezembro de 2026 em ai.google.dev/gemini-api/docs
(Interactions API e "Structured outputs").
"""

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from app.arquivos import Pastas

ENDERECO = "https://generativelanguage.googleapis.com/v1beta/interactions"
VERSAO_DA_API = "2026-05-20"
MODELO_PADRAO = "gemini-3.8-flash"
CHAVE_DE_EXEMPLO = "sua_chave_aqui"
TEMPO_LIMITE_SEG = 120
ESPERAS_SEG = (2, 5)  # pausas antes da segunda e da terceira tentativa


class ErroGemini(Exception):
    """A correção não pôde ser feita. A mensagem nunca contém a chave."""


class ErroDeConfiguracao(ErroGemini):
    """Problema com a chave ou o modelo: não adianta tentar as outras redações."""


@dataclass(frozen=True)
class Configuracao:
    # repr=False: a chave não aparece se este objeto for impresso num erro.
    chave: str = field(repr=False)
    modelo: str = MODELO_PADRAO


def ler_env(pastas: Pastas) -> dict[str, str]:
    """Lê linhas NOME=valor do .env, ignorando comentários."""
    try:
        texto = (pastas.raiz / ".env").read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError):
        raise ErroDeConfiguracao("não foi possível ler o arquivo .env") from None
    valores = {}
    for linha in texto.splitlines():
        nome, igual, valor = linha.partition("=")
        if igual and not nome.strip().startswith("#"):
            valores[nome.strip()] = valor.strip().strip("\"'")
    return valores


def carregar_configuracao(pastas: Pastas) -> Configuracao:
    """O .env tem prioridade; sem ele, valem as variáveis de ambiente."""
    env = ler_env(pastas)
    chave = env.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API_KEY", "")
    modelo = env.get("GEMINI_MODEL") or os.environ.get("GEMINI_MODEL") or MODELO_PADRAO
    if not chave or chave == CHAVE_DE_EXEMPLO:
        raise ErroDeConfiguracao(
            "falta a chave do Gemini: coloque GEMINI_API_KEY=... no arquivo .env"
        )
    if not re.fullmatch(r"[!-~]+", chave):
        raise ErroDeConfiguracao("a GEMINI_API_KEY do .env tem espaços ou acentos")
    return Configuracao(chave, modelo)


def _enviar(pedido: urllib.request.Request) -> bytes:
    with urllib.request.urlopen(pedido, timeout=TEMPO_LIMITE_SEG) as resposta:
        return resposta.read()


def _mensagem_do_servidor(erro: urllib.error.HTTPError, chave: str) -> str:
    try:
        corpo = json.loads(erro.read())
        # Na prática, o erro chega dentro de uma lista: [{"error": {...}}].
        if isinstance(corpo, list):
            corpo = corpo[0]
        mensagem = str(corpo["error"]["message"])
    except (OSError, ValueError, LookupError, TypeError, http.client.HTTPException):
        return ""
    return ": " + mensagem.replace(chave, "***")[:300]


def _enviar_com_novas_tentativas(pedido, chave: str) -> bytes:
    """Repete só o que pode ser passageiro: rede, limite de uso e erro do servidor."""
    for espera in (*ESPERAS_SEG, None):
        try:
            return _enviar(pedido)
        except urllib.error.HTTPError as erro:
            detalhe = _mensagem_do_servidor(erro, chave)
            if erro.code not in (408, 429) and erro.code < 500:
                raise ErroDeConfiguracao(
                    f"o Gemini recusou o pedido (código {erro.code}){detalhe}"
                ) from None
            problema = f"o Gemini não atendeu agora (código {erro.code}){detalhe}"
        except TimeoutError:
            # Sem nova tentativa: três esperas seguidas passariam de cinco minutos.
            raise ErroGemini(
                f"o Gemini não respondeu em {TEMPO_LIMITE_SEG} segundos"
            ) from None
        except (OSError, http.client.HTTPException) as erro:
            # URLError também é OSError.
            problema = f"falha de rede ao falar com o Gemini ({type(erro).__name__})"
        if espera is None:
            raise ErroGemini(problema)
        time.sleep(espera)


def pedir_json(
    configuracao: Configuracao, instrucao: str, entrada: str | list[dict], esquema: dict
) -> dict:
    """Envia um pedido e devolve o objeto JSON que o modelo escreveu.

    `entrada` é um texto ou uma lista de partes (texto e áudio).
    """
    corpo = {
        "model": configuracao.modelo,
        "system_instruction": instrucao,
        "input": entrada,
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": esquema,
        },
        # Não guardar a conversa no servidor para consulta posterior.
        "store": False,
    }
    pedido = urllib.request.Request(
        ENDERECO,
        data=json.dumps(corpo).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Api-Revision": VERSAO_DA_API,
            "x-goog-api-key": configuracao.chave,
        },
        method="POST",
    )
    bruto = _enviar_com_novas_tentativas(pedido, configuracao.chave)
    try:
        resposta = json.loads(bruto)
        estado = resposta["status"]
        if estado != "completed":
            raise ErroGemini(f"o Gemini não concluiu a resposta (situação: {estado})")
        finais = [p for p in resposta["steps"] if p["type"] == "model_output"][-1]
        texto = "".join(c["text"] for c in finais["content"] if c["type"] == "text")
        dados = json.loads(texto)
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        raise ErroGemini("o Gemini devolveu uma resposta fora do formato") from None
    if not isinstance(dados, dict):
        raise ErroGemini("o Gemini devolveu uma resposta fora do formato")
    return dados
