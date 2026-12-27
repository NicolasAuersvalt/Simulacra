"""Confere se um simulado segue o formato descrito no README.md.

As mensagens nunca mostram a resposta certa, para não estragar a prova.
"""

import math
import re
from pathlib import Path

from app.arquivos import ler_json

IDIOMAS = ("English", "Spanish", "French")
HABILIDADES = ("leitura", "gramatica", "escrita", "escuta", "fala")
METODOS = ("soma", "grupos", "media")
# Gravações maiores não cabem num pedido ao Gemini.
DURACAO_MAXIMA_DA_FALA_SEG = 420
VOZES = ("F1", "F2", "F3", "M1", "M2", "M3")
FORMATO_DO_ID = re.compile(r"[a-z0-9]+(-[a-z0-9]+)+-[0-9]+")


def eh_numero(valor) -> bool:
    # Em Python, True e False também são int; aqui não contam como número.
    return (
        isinstance(valor, (int, float))
        and not isinstance(valor, bool)
        and math.isfinite(valor)
    )


def eh_inteiro(valor) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool)


def eh_texto(valor) -> bool:
    return isinstance(valor, str) and valor.strip() != ""


def somas_iguais(a: float, b: float) -> bool:
    return math.isclose(a, b, abs_tol=1e-6)


class Validador:
    """Percorre o simulado e junta todos os erros, em vez de parar no primeiro."""

    def __init__(self, simulado):
        self.simulado = simulado
        self.erros: list[str] = []
        self.ids_vistos: set[str] = set()

    def erro(self, onde: str, mensagem: str) -> None:
        self.erros.append(f"{onde}: {mensagem}")

    # --- ajudantes -----------------------------------------------------

    def exigir_texto(self, objeto: dict, campo: str, onde: str) -> None:
        if not eh_texto(objeto.get(campo)):
            self.erro(onde, f"'{campo}' deve ser um texto não vazio")

    def exigir_numero(self, objeto, campo, onde, minimo=0, aceita_minimo=True) -> bool:
        valor = objeto.get(campo)
        if eh_numero(valor) and (valor > minimo or (aceita_minimo and valor == minimo)):
            return True
        comparacao = "maior ou igual a" if aceita_minimo else "maior que"
        self.erro(onde, f"'{campo}' deve ser um número {comparacao} {minimo}")
        return False

    def exigir_inteiro_positivo(self, objeto: dict, campo: str, onde: str) -> None:
        valor = objeto.get(campo)
        if not eh_inteiro(valor) or valor < 1:
            self.erro(onde, f"'{campo}' deve ser um número inteiro maior que 0")

    def objetos(self, objeto: dict, campo: str, onde: str, obrigatoria=True) -> list:
        """Devolve [(posição, item)] só com os itens que são objetos."""
        lista = objeto.get(campo)
        if lista is None and not obrigatoria:
            return []
        if not isinstance(lista, list):
            self.erro(onde, f"'{campo}' deve ser uma lista")
            return []
        if not lista and obrigatoria:
            self.erro(onde, f"'{campo}' não pode ser uma lista vazia")
        validos = []
        for posicao, item in enumerate(lista, start=1):
            if isinstance(item, dict):
                validos.append((posicao, item))
            else:
                self.erro(onde, f"item {posicao} de '{campo}' deve ser um objeto")
        return validos

    def registrar_id(self, objeto: dict, onde: str) -> str:
        """Confere o id e devolve o nome a usar nas mensagens."""
        identificador = objeto.get("id")
        if not eh_texto(identificador):
            self.erro(onde, "'id' deve ser um texto não vazio")
            return onde
        if identificador in self.ids_vistos:
            self.erro(onde, f"id repetido: '{identificador}'")
        self.ids_vistos.add(identificador)
        return f"{onde} ('{identificador}')"

    # --- partes do simulado --------------------------------------------

    def validar(self) -> list[str]:
        simulado = self.simulado
        if not isinstance(simulado, dict):
            self.erro("simulado", "o JSON deve ser um objeto")
            return self.erros

        if not eh_inteiro(simulado.get("schema_version")) or simulado["schema_version"] != 1:
            self.erro("simulado", "'schema_version' deve ser 1")
        identificador = simulado.get("id")
        if not isinstance(identificador, str) or not FORMATO_DO_ID.fullmatch(identificador):
            self.erro("simulado", "'id' deve seguir o padrão prova-nivel-numero, em minúsculas")
        if simulado.get("language") not in IDIOMAS:
            self.erro("simulado", f"'language' deve ser um destes: {', '.join(IDIOMAS)}")
        for campo in ("level", "exam", "format", "descricao"):
            self.exigir_texto(simulado, campo, "simulado")
        avisos = simulado.get("avisos")
        if not isinstance(avisos, list) or not all(eh_texto(aviso) for aviso in avisos):
            self.erro("simulado", "'avisos' deve ser uma lista de textos (pode ser vazia)")

        secoes = self.objetos(simulado, "sections", "simulado")
        for posicao, secao in secoes:
            self.validar_secao(secao, f"seção {posicao}")
        self.validar_aprovacao([secao for _, secao in secoes])
        return self.erros

    def validar_aprovacao(self, secoes: list[dict]) -> None:
        onde = "aprovacao"
        aprovacao = self.simulado.get("aprovacao")
        if not isinstance(aprovacao, dict):
            self.erro("simulado", "'aprovacao' deve ser um objeto")
            return
        metodo = aprovacao.get("metodo")
        if metodo not in METODOS:
            self.erro(onde, f"'metodo' deve ser um destes: {', '.join(METODOS)}")
            return

        if metodo == "media":
            if "minimo_total" not in aprovacao or aprovacao["minimo_total"] is not None:
                self.erro(onde, "no método 'media', 'minimo_total' deve ser null")
            return

        maximos = {
            secao["id"]: secao["pontuacao_maxima"]
            for secao in secoes
            if eh_texto(secao.get("id")) and eh_numero(secao.get("pontuacao_maxima"))
        }
        if self.exigir_numero(aprovacao, "minimo_total", onde):
            if aprovacao["minimo_total"] > sum(maximos.values()):
                self.erro(onde, "'minimo_total' é maior que o total de pontos da prova")

        if metodo == "soma":
            if self.exigir_numero(aprovacao, "minimo_por_secao", onde) and maximos:
                if aprovacao["minimo_por_secao"] > min(maximos.values()):
                    self.erro(onde, "'minimo_por_secao' é maior que o máximo de uma seção")
            return

        usadas: set[str] = set()
        for posicao, grupo in self.objetos(aprovacao, "grupos", onde):
            nome = f"{onde}, grupo {posicao}"
            ids = grupo.get("secoes")
            if not isinstance(ids, list) or not ids or not all(eh_texto(i) for i in ids):
                self.erro(nome, "'secoes' deve ser uma lista de ids de seções")
                continue
            for secao_id in ids:
                if secao_id not in maximos:
                    self.erro(nome, f"a seção '{secao_id}' não existe")
                if secao_id in usadas:
                    self.erro(nome, f"a seção '{secao_id}' aparece mais de uma vez")
                usadas.add(secao_id)
            if self.exigir_numero(grupo, "minimo", nome):
                if grupo["minimo"] > sum(maximos.get(i, 0) for i in ids):
                    self.erro(nome, "'minimo' é maior que o total de pontos do grupo")

    def validar_secao(self, secao: dict, onde: str) -> None:
        onde = self.registrar_id(secao, onde)
        self.exigir_texto(secao, "titulo", onde)
        self.exigir_numero(secao, "duracao_min", onde, aceita_minimo=False)
        self.exigir_numero(secao, "preparo_min", onde)
        maximo_valido = self.exigir_numero(
            secao, "pontuacao_maxima", onde, aceita_minimo=False
        )

        soma = 0
        for posicao, exercicio in self.objetos(secao, "exercicios", onde):
            soma += self.validar_exercicio(exercicio, f"{onde}, exercício {posicao}")
        if maximo_valido and not somas_iguais(soma, secao["pontuacao_maxima"]):
            self.erro(
                onde,
                f"a soma dos pontos das questões é {soma:g}, "
                f"mas 'pontuacao_maxima' é {secao['pontuacao_maxima']:g}",
            )

    def validar_exercicio(self, exercicio: dict, onde: str) -> float:
        """Valida o exercício e devolve a soma dos pontos das suas questões."""
        onde = self.registrar_id(exercicio, onde)
        self.exigir_texto(exercicio, "titulo", onde)
        self.exigir_texto(exercicio, "instrucoes", onde)
        habilidade = exercicio.get("habilidade")
        if habilidade not in HABILIDADES:
            self.erro(onde, f"'habilidade' deve ser uma destas: {', '.join(HABILIDADES)}")

        audio = exercicio.get("audio")
        if audio is not None:
            self.validar_audio(audio, onde)
        elif habilidade == "escuta":
            self.erro(onde, "exercício de escuta precisa de 'audio'")

        for posicao, texto in self.objetos(exercicio, "textos", onde, obrigatoria=False):
            nome = self.registrar_id(texto, f"{onde}, texto {posicao}")
            if not isinstance(texto.get("titulo"), str):
                self.erro(nome, "'titulo' deve ser um texto")
            self.exigir_texto(texto, "corpo", nome)

        soma = 0
        for posicao, questao in self.objetos(exercicio, "questoes", onde):
            self.validar_questao(questao, f"{onde}, questão {posicao}")
            if eh_numero(questao.get("pontos")):
                soma += questao["pontos"]
        return soma

    def validar_audio(self, audio, onde: str) -> None:
        onde = f"{onde}, áudio"
        if not isinstance(audio, dict):
            self.erro(onde, "'audio' deve ser um objeto")
            return
        self.exigir_inteiro_positivo(audio, "audicoes", onde)
        self.exigir_numero(audio, "leitura_previa_seg", onde)
        self.exigir_numero(audio, "intervalo_seg", onde)
        self.validar_falas(audio, "falas", onde)

    def validar_falas(self, objeto: dict, campo: str, onde: str) -> None:
        for posicao, fala in self.objetos(objeto, campo, onde):
            nome = f"{onde}, fala {posicao}"
            for texto in ("personagem", "sotaque", "texto"):
                self.exigir_texto(fala, texto, nome)
            if fala.get("voz") not in VOZES:
                self.erro(nome, f"'voz' deve ser uma destas: {', '.join(VOZES)}")

    def validar_questao(self, questao: dict, onde: str) -> None:
        onde = self.registrar_id(questao, onde)
        self.exigir_texto(questao, "enunciado", onde)
        self.exigir_numero(questao, "pontos", onde, aceita_minimo=False)

        validadores = {
            "multipla_escolha": self.validar_multipla_escolha,
            "verdadeiro_falso": self.validar_verdadeiro_falso,
            "texto_curto": self.validar_texto_curto,
            "redacao": self.validar_redacao,
            "fala_livre": self.validar_fala_livre,
            "leitura_em_voz_alta": self.validar_leitura_em_voz_alta,
        }
        tipo = questao.get("tipo")
        if not isinstance(tipo, str) or tipo not in validadores:
            self.erro(onde, f"'tipo' deve ser um destes: {', '.join(validadores)}")
            return
        validadores[tipo](questao, onde)

    def validar_multipla_escolha(self, questao: dict, onde: str) -> None:
        self.exigir_texto(questao, "justificativa", onde)
        opcoes = questao.get("opcoes")
        if (
            not isinstance(opcoes, dict)
            or len(opcoes) < 2
            or not all(eh_texto(k) and eh_texto(v) for k, v in opcoes.items())
        ):
            self.erro(onde, "'opcoes' deve ter pelo menos duas opções com texto")
            return
        resposta = questao.get("resposta")
        if not isinstance(resposta, str) or resposta not in opcoes:
            self.erro(onde, "'resposta' não está entre as 'opcoes'")

    def validar_verdadeiro_falso(self, questao: dict, onde: str) -> None:
        self.exigir_texto(questao, "justificativa", onde)
        if not isinstance(questao.get("resposta"), bool):
            self.erro(onde, "'resposta' deve ser true ou false, sem aspas")

    def validar_texto_curto(self, questao: dict, onde: str) -> None:
        self.exigir_texto(questao, "justificativa", onde)
        aceitas = questao.get("respostas_aceitas")
        if not isinstance(aceitas, list) or not aceitas or not all(map(eh_texto, aceitas)):
            self.erro(onde, "'respostas_aceitas' deve ser uma lista de textos não vazia")

    def validar_redacao(self, questao: dict, onde: str) -> None:
        self.exigir_inteiro_positivo(questao, "min_palavras", onde)
        self.validar_criterios(questao, onde)

    def validar_fala_livre(self, questao: dict, onde: str) -> None:
        self.validar_falas(questao, "falas_examinador", onde)
        self.validar_duracao_da_fala(questao, onde)
        self.validar_criterios(questao, onde)

    def validar_leitura_em_voz_alta(self, questao: dict, onde: str) -> None:
        self.exigir_texto(questao, "texto_esperado", onde)
        self.validar_duracao_da_fala(questao, onde)

    def validar_duracao_da_fala(self, questao: dict, onde: str) -> None:
        if self.exigir_numero(questao, "duracao_max_seg", onde, aceita_minimo=False):
            if questao["duracao_max_seg"] > DURACAO_MAXIMA_DA_FALA_SEG:
                self.erro(
                    onde, f"'duracao_max_seg' não pode passar de {DURACAO_MAXIMA_DA_FALA_SEG}"
                )

    def validar_criterios(self, questao: dict, onde: str) -> None:
        soma = 0
        for posicao, criterio in self.objetos(questao, "criterios", onde):
            nome = f"{onde}, critério {posicao}"
            self.exigir_texto(criterio, "nome", nome)
            self.exigir_texto(criterio, "descricao", nome)
            if self.exigir_numero(criterio, "pontos", nome, aceita_minimo=False):
                soma += criterio["pontos"]
        pontos = questao.get("pontos")
        if eh_numero(pontos) and not somas_iguais(soma, pontos):
            self.erro(
                onde, f"a soma dos critérios é {soma:g}, mas 'pontos' é {pontos:g}"
            )


def validar_simulado(simulado) -> list[str]:
    """Devolve a lista de erros. Lista vazia significa simulado válido."""
    return Validador(simulado).validar()


def validar_arquivo(caminho: Path) -> tuple[dict | None, list[str]]:
    """Lê e valida um arquivo. Devolve (simulado, erros)."""
    try:
        simulado = ler_json(caminho)
    except (OSError, ValueError, RecursionError) as erro:
        return None, [f"não foi possível ler o JSON: {erro}"]
    erros = validar_simulado(simulado)
    if isinstance(simulado, dict) and simulado.get("id") != caminho.stem:
        erros.append("simulado: o 'id' deve ser igual ao nome do arquivo, sem .json")
    return (simulado if not erros else None), erros
