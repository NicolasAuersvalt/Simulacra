"""Regras da prova em andamento, comuns à janela e ao terminal.

A tela chama `tique` a cada segundo e mostra o que estes métodos devolvem. Aqui
não há nada de Textual nem de CustomTkinter.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.audio import ErroDeAudio, Fase, Tocador, fase_do_audio
from app.gravacao import Gravador
from app.prova import Prova
from app.resultados import finalizar
from app.textos import TIPOS_DE_FALA, formatar_tempo


@dataclass
class SituacaoDaFala:
    botao: str
    texto: str
    pode_apertar: bool


class Sessao:
    """Uma prova aberta na tela.

    `agora` devolve a hora atual; `avisar(mensagem, grave)` mostra um aviso.
    """

    def __init__(
        self,
        prova: Prova,
        audios: dict,
        tocador: Tocador,
        gravador: Gravador,
        agora: Callable[[], datetime],
        avisar: Callable[[str, bool], None],
    ):
        self.prova = prova
        self.audios = audios
        self.tocador = tocador
        self.gravador = gravador
        self.agora = agora
        self.avisar = avisar
        self.indice = 0
        self.concluida = False
        self.ha_mudancas = False
        self.ultimo_tique = time.monotonic()
        self.audicao_tocando = None  # (id do exercício, número da audição)
        self.etapa_da_fala = None  # None, "examinador" ou "gravando"
        self.fim_do_examinador = 0.0
        self.inicio_da_gravacao = 0.0

    # --- questão atual -----------------------------------------------------

    @property
    def questoes(self) -> list[tuple[dict, dict]]:
        return self.prova.questoes_da_secao()

    @property
    def exercicio(self) -> dict:
        return self.questoes[self.indice][0]

    @property
    def questao(self) -> dict:
        return self.questoes[self.indice][1]

    @property
    def eh_fala(self) -> bool:
        return bool(self.questoes) and self.questao["tipo"] in TIPOS_DE_FALA

    @property
    def titulo(self) -> str:
        secao = self.prova.secao_atual["titulo"]
        return f"{secao}  |  Questão {self.indice + 1} de {len(self.questoes)}"

    def segundos_restantes(self) -> float:
        return self.prova.segundos_restantes(self.agora())

    # --- respostas -----------------------------------------------------------

    def marcar(self, questao_id: str, valor) -> None:
        """Resposta de um clique: grava na hora."""
        if self.prova.resposta(questao_id) != valor:
            if self.prova.responder(questao_id, valor, self.agora()):
                self.salvar()

    def digitar(self, questao_id: str, texto: str) -> None:
        """Texto em digitação: fica na memória e é gravado no próximo tique."""
        if texto != (self.prova.resposta(questao_id) or ""):
            if self.prova.responder(questao_id, texto, self.agora()):
                self.ha_mudancas = True

    def salvar(self) -> None:
        """Grava o andamento. Uma falha de disco avisa, mas não derruba a prova."""
        try:
            self.prova.salvar()
            self.ha_mudancas = False
        except OSError as erro:
            self.avisar(f"Não foi possível salvar: {erro}", True)

    def _contar_tempo(self) -> None:
        agora = time.monotonic()
        if self.questoes:
            self.prova.somar_tempo(self.questao["id"], agora - self.ultimo_tique)
        self.ultimo_tique = agora

    # --- relógio e navegação ---------------------------------------------------

    def tique(self) -> bool:
        """Chamada a cada segundo. Devolve True se a seção mudou ou a prova acabou."""
        if self.concluida:
            return False
        self._contar_tempo()
        self._limitar_fala()  # antes de atualizar, que pode encerrar a seção
        try:
            mudou = self.prova.atualizar(self.agora())
        except OSError as erro:
            self.avisar(f"Não foi possível salvar: {erro}", True)
            mudou = True
        if mudou:
            self._comecar_secao()
        elif self.ha_mudancas:
            self.salvar()
        return mudou

    def _comecar_secao(self) -> None:
        self.tocador.parar()
        self.indice = 0

    def mudar(self, passo: int) -> bool:
        """Vai para outra questão. Devolve False se não puder."""
        novo = self.indice + passo
        if self.concluida or not 0 <= novo < len(self.questoes):
            return False
        if self.etapa_da_fala:
            self.avisar("Termine a gravação antes de mudar de questão.", False)
            return False
        # Sair do exercício no meio do áudio faria perder a escuta ou misturar dois.
        if self.questoes[novo][0]["id"] != self.exercicio["id"]:
            fase = self.fase_do_audio()
            if fase is not None and fase.nome != "fim":
                self.avisar("Espere o áudio terminar para mudar de exercício.", False)
                return False
        self._contar_tempo()
        self.salvar()
        self.indice = novo
        return True

    def pergunta_de_encerramento(self) -> str:
        em_branco = sum(self.prova.resposta(q["id"]) is None for _, q in self.questoes)
        pergunta = "Encerrar esta seção? Ela não poderá ser reaberta."
        if em_branco:
            pergunta += f"\n\nQuestões em branco: {em_branco}."
        return pergunta

    def encerrar_secao(self) -> None:
        self.terminar_fala()
        self._contar_tempo()
        try:
            self.prova.encerrar_secao(self.agora())
        except OSError as erro:
            self.avisar(f"Não foi possível salvar: {erro}", True)
        self._comecar_secao()

    def sair(self) -> None:
        """Guarda tudo antes de fechar a tela. O relógio continua correndo."""
        if not self.concluida:
            self.terminar_fala()
            self.tocador.parar()
            self._contar_tempo()
            self.salvar()
            self.concluida = True

    def finalizar(self) -> tuple[Path, dict] | None:
        """Grava o resultado. Devolve None se não conseguir."""
        self.concluida = True
        try:
            return finalizar(self.prova)
        except OSError as erro:
            self.avisar(
                f"Não foi possível gravar o resultado: {erro}. As respostas continuam "
                "em andamento/. Abra o simulado de novo para tentar outra vez.",
                True,
            )
            return None

    # --- escuta ------------------------------------------------------------------

    def fase_do_audio(self) -> Fase | None:
        """Em que ponto está o áudio do exercício na tela, se houver."""
        exercicio = self.exercicio
        audio = self.audios.get(exercicio["id"])
        if audio is None:
            return None
        passados = self.prova.segundos_do_audio(exercicio["id"], self.agora())
        return fase_do_audio(exercicio["audio"], audio.duracao_seg, passados)

    def acompanhar_audio(self) -> str | None:
        """Toca o que for a hora de tocar e devolve o texto a mostrar."""
        fase = self.fase_do_audio()
        if fase is None:
            return None
        exercicio = self.exercicio
        total = exercicio["audio"]["audicoes"]
        if fase.nome == "tocando":
            marca = (exercicio["id"], fase.audicao)
            if self.audicao_tocando != marca:
                self.audicao_tocando = marca
                self._tocar(self.audios[exercicio["id"]].caminho, fase.segundos)
            return f"Audição {fase.audicao} de {total}: tocando"
        if fase.nome == "leitura":
            return f"Leia as questões. O áudio começa em {formatar_tempo(fase.segundos)}"
        if fase.nome == "intervalo":
            return f"Audição {fase.audicao} de {total} em {formatar_tempo(fase.segundos)}"
        return "Áudio encerrado. Termine as respostas e siga em frente."

    def _tocar(self, caminho: Path, desde_seg: float = 0) -> None:
        try:
            self.tocador.tocar(caminho, desde_seg)
        except ErroDeAudio as erro:
            self.avisar(str(erro), True)

    # --- fala ----------------------------------------------------------------------

    def situacao_da_fala(self) -> SituacaoDaFala:
        gravar = "Gravar resposta (F5)"
        maximo = formatar_tempo(self.questao["duracao_max_seg"])
        if self.etapa_da_fala == "gravando":
            gravados = formatar_tempo(time.monotonic() - self.inicio_da_gravacao)
            return SituacaoDaFala(
                "Parar gravação (F5)", f"GRAVANDO  {gravados} de {maximo}", True
            )
        if self.etapa_da_fala == "examinador":
            texto = "O examinador está falando. A gravação começa em seguida."
            return SituacaoDaFala(gravar, texto, False)
        resposta = self.prova.resposta(self.questao["id"])
        if resposta is not None:
            texto = f"Resposta gravada ({formatar_tempo(resposta['duracao_seg'])})."
            return SituacaoDaFala(gravar, texto, False)
        preparo = self.prova.segundos_de_preparo(self.agora())
        if preparo > 0:
            texto = f"Preparo: a gravação será liberada em {formatar_tempo(preparo)}"
            return SituacaoDaFala(gravar, texto, False)
        return SituacaoDaFala(gravar, f"Até {maximo} de fala. Só há uma tentativa.", True)

    def apertar_gravar(self) -> float | None:
        """Botão de gravar ou parar.

        Se o examinador for falar antes, devolve quantos segundos a tela deve
        esperar para chamar `comecar_gravacao`.
        """
        if self.concluida or not self.eh_fala or not self.situacao_da_fala().pode_apertar:
            return None
        if self.etapa_da_fala == "gravando":
            self.terminar_fala()
            return None
        audio = self.audios.get(self.questao["id"])
        if audio is None:  # a leitura em voz alta não tem examinador
            self._gravar()
            return None
        self.etapa_da_fala = "examinador"
        self.fim_do_examinador = time.monotonic() + audio.duracao_seg
        self._tocar(audio.caminho)
        return audio.duracao_seg

    def comecar_gravacao(self) -> None:
        """Chamada pela tela quando o examinador termina."""
        # Uma espera antiga, de uma fala já interrompida, não pode valer aqui.
        if self.etapa_da_fala == "examinador" and (
            time.monotonic() >= self.fim_do_examinador - 0.2
        ):
            self._gravar()

    def _gravar(self) -> None:
        try:
            self.gravador.iniciar()
            self.etapa_da_fala = "gravando"
            self.inicio_da_gravacao = time.monotonic()
        except ErroDeAudio as erro:
            self.etapa_da_fala = None
            self.avisar(str(erro), True)

    def terminar_fala(self) -> None:
        """Para o que estiver em curso. O que já foi gravado vira a resposta."""
        etapa, self.etapa_da_fala = self.etapa_da_fala, None
        if etapa == "examinador":
            self.tocador.parar()
        elif etapa == "gravando":
            questao_id = self.questao["id"]
            momento = datetime.now().strftime("%Y%m%d-%H%M%S")
            nome = f"{self.prova.simulado['id']}-{questao_id}-{momento}.wav"
            try:
                duracao = self.gravador.parar(self.prova.pastas.gravacoes / nome)
                self.prova.registrar_gravacao(questao_id, nome, duracao)
            except (ErroDeAudio, OSError) as erro:
                self.avisar(str(erro), True)

    def _limitar_fala(self) -> None:
        """Respeita o limite da resposta e o fim da seção."""
        if not self.etapa_da_fala:
            return
        gravados = time.monotonic() - self.inicio_da_gravacao
        no_limite = gravados >= self.questao["duracao_max_seg"]
        if self.segundos_restantes() <= 1 or (
            self.etapa_da_fala == "gravando" and no_limite
        ):
            self.terminar_fala()
