"""Telas do programa, feitas com Textual."""

import math
import threading
import time
from datetime import datetime
from pathlib import Path

from textual import on
from textual._context import NoActiveAppError
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.css.query import NoMatches
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    OptionList,
    RadioButton,
    RadioSet,
    Static,
    TabbedContent,
    TabPane,
    TextArea,
)
from textual.widgets.option_list import Option

from app.arquivos import Pastas
from app.audio import (
    ErroDeAudio,
    Fase,
    Tocador,
    falas_do_simulado,
    fase_do_audio,
    preparar_audios,
    tempo_total,
)
from app.catalogo import (
    carregar_simulados,
    duracao_seg,
    nao_finalizados,
    questoes_da_secao,
)
from app.correcao import contar_palavras
from app.correcao_ia import corrigir_resultado
from app.gemini import ErroGemini, carregar_configuracao
from app.gravacao import Gravador
from app.prova import Prova, agora_utc, caminho_do_andamento
from app.resultados import finalizar, limpar_andamentos_finalizados, listar_resultados

NOMES_DOS_IDIOMAS = {"English": "Inglês", "Spanish": "Espanhol", "French": "Francês"}
NOMES_DOS_TIPOS = {
    "multipla_escolha": "Múltipla escolha",
    "verdadeiro_falso": "Verdadeiro ou falso",
    "texto_curto": "Texto curto",
    "redacao": "Redação",
    "fala_livre": "Fala livre",
    "leitura_em_voz_alta": "Leitura em voz alta",
}


TIPOS_DE_FALA = ("fala_livre", "leitura_em_voz_alta")


def formatar_tempo(segundos: float | None) -> str:
    if segundos is None:
        return "-"
    minutos, segundos = divmod(math.ceil(segundos), 60)
    horas, minutos = divmod(minutos, 60)
    if horas:
        return f"{horas}:{minutos:02d}:{segundos:02d}"
    return f"{minutos:02d}:{segundos:02d}"


def texto_puro(conteudo: str, **opcoes) -> Static:
    """Texto do simulado: colchetes não podem virar formatação do Textual."""
    return Static(conteudo, markup=False, **opcoes)


class BotaoDeOpcao(RadioButton):
    """RadioButton que mostra opções longas em várias linhas.

    O original do Textual tem sempre uma linha de altura e corta o resto.
    """

    def __init__(self, rotulo: str, valor, marcado: bool):
        super().__init__(Content(rotulo), value=marcado)
        self.valor = valor

    def get_content_height(self, container, viewport, width: int) -> int:
        return self.render().get_height(self.styles, width)


class TelaInicial(Screen):
    """Uma aba por idioma, com os níveis, e uma aba de resultados."""

    BINDINGS = [Binding("escape,q", "app.quit", "Sair")]

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(id="abas"):
            for idioma, nome in NOMES_DOS_IDIOMAS.items():
                with TabPane(nome, id=f"aba-{idioma}"):
                    yield Static("Escolha o nível:", classes="rotulo")
                    yield OptionList(id=f"niveis-{idioma}", classes="niveis")
            with TabPane("Resultados", id="aba-resultados"):
                yield Static("Provas finalizadas:", classes="rotulo")
                yield OptionList(id="lista-resultados")
        yield Static("", id="aviso-erros")
        yield Footer()

    def on_screen_resume(self) -> None:
        self.recarregar()

    def recarregar(self) -> None:
        pastas = self.app.pastas
        simulados, com_erro = carregar_simulados(pastas)
        disponiveis = nao_finalizados(simulados, pastas)

        for idioma in NOMES_DOS_IDIOMAS:
            niveis: dict[str, int] = {}
            for simulado in disponiveis:
                if simulado["language"] == idioma:
                    niveis[simulado["level"]] = niveis.get(simulado["level"], 0) + 1
            lista = self.query_one(f"#niveis-{idioma}", OptionList)
            lista.clear_options()
            for nivel, quantidade in sorted(niveis.items()):
                lista.add_option(OpcaoComValor(f"{nivel}  ({quantidade} por fazer)", nivel))
            if not niveis:
                lista.add_option(Option("Nenhum simulado por fazer.", disabled=True))

        lista = self.query_one("#lista-resultados", OptionList)
        lista.clear_options()
        resultados = listar_resultados(pastas)
        for caminho, resultado in reversed(resultados):
            rotulo = f"{caminho.stem.removesuffix('-results')}  {resultado['simulado_id']}"
            lista.add_option(OpcaoComValor(rotulo, (caminho, resultado)))
        if not resultados:
            lista.add_option(Option("Nenhuma prova finalizada.", disabled=True))

        aviso = ""
        if com_erro:
            aviso = (
                f"{len(com_erro)} arquivo(s) de simulados/ com erro não aparecem aqui. "
                "Para ver os detalhes, rode: python -m app validar"
            )
        self.query_one("#aviso-erros", Static).update(aviso)

    @on(OptionList.OptionSelected, ".niveis")
    def escolher_nivel(self, evento: OptionList.OptionSelected) -> None:
        idioma = evento.option_list.id.removeprefix("niveis-")
        self.app.push_screen(TelaSimulados(idioma, evento.option.valor))

    @on(OptionList.OptionSelected, "#lista-resultados")
    def escolher_resultado(self, evento: OptionList.OptionSelected) -> None:
        self.app.push_screen(TelaResultado(*evento.option.valor))


class OpcaoComValor(Option):
    """Item de lista que carrega o objeto que representa."""

    def __init__(self, rotulo: str, valor):
        super().__init__(Content(rotulo))
        self.valor = valor


class TelaSimulados(Screen):
    """Simulados não finalizados de um idioma e nível."""

    BINDINGS = [Binding("escape", "app.pop_screen", "Voltar")]

    def __init__(self, idioma: str, nivel: str):
        super().__init__()
        self.idioma = idioma
        self.nivel = nivel

    def compose(self) -> ComposeResult:
        yield Header()
        titulo = f"{NOMES_DOS_IDIOMAS[self.idioma]} {self.nivel}: escolha o simulado"
        yield texto_puro(titulo, classes="rotulo")
        yield OptionList(id="lista-simulados")
        yield Footer()

    def on_screen_resume(self) -> None:
        pastas = self.app.pastas
        simulados, _ = carregar_simulados(pastas)
        lista = self.query_one(OptionList)
        lista.clear_options()
        for simulado in nao_finalizados(simulados, pastas):
            if (simulado["language"], simulado["level"]) != (self.idioma, self.nivel):
                continue
            rotulo = f"{simulado['exam']}  {simulado['id']}\n   {simulado['descricao']}"
            if caminho_do_andamento(simulado["id"], pastas).exists():
                rotulo += "\n   EM ANDAMENTO: o relógio está correndo"
            lista.add_option(OpcaoComValor(rotulo, simulado))
        if not lista.option_count:
            lista.add_option(Option("Nenhum simulado por fazer.", disabled=True))
        lista.focus()

    @on(OptionList.OptionSelected)
    def escolher(self, evento: OptionList.OptionSelected) -> None:
        self.app.push_screen(TelaInstrucoes(evento.option.valor))


class TelaInstrucoes(Screen):
    """Resumo da prova antes de o relógio começar."""

    BINDINGS = [Binding("escape", "app.pop_screen", "Voltar")]

    def __init__(self, simulado: dict):
        super().__init__()
        self.simulado = simulado
        self.preparando = False

    def compose(self) -> ComposeResult:
        simulado = self.simulado
        em_andamento = caminho_do_andamento(simulado["id"], self.app.pastas).exists()
        linhas = [f"{simulado['exam']} {simulado['level']}", simulado["descricao"], ""]
        for secao in simulado["sections"]:
            linhas.append(f"- {secao['titulo']}: {formatar_tempo(duracao_seg(secao))}")
        linhas += [
            "",
            "Não há pausa: se você fechar o programa, o relógio continua correndo.",
            "Seção encerrada não reabre.",
        ]
        questoes = [par for s in simulado["sections"] for par in questoes_da_secao(s)]
        if any(exercicio.get("audio") for exercicio, _ in questoes):
            linhas += [
                "",
                "Esta prova tem escuta. Ligue o som antes de começar. O áudio toca sozinho "
                "quando o exercício aparece, só o número de vezes previsto.",
            ]
        if any(questao["tipo"] in TIPOS_DE_FALA for _, questao in questoes):
            linhas += [
                "",
                "Esta prova tem fala. Cada resposta é gravada uma única vez e enviada ao "
                "Gemini para ser corrigida. Para testar antes, rode: python -m app microfone",
            ]
        if simulado["avisos"]:
            linhas += ["", "Avisos sobre o formato:"]
            linhas += [f"- {aviso}" for aviso in simulado["avisos"]]

        yield Header()
        with VerticalScroll(classes="conteudo"):
            yield texto_puro("\n".join(linhas))
        with Horizontal(classes="botoes"):
            yield Button(
                "Continuar prova" if em_andamento else "Começar prova",
                id="comecar",
                variant="success",
            )
            yield Button("Voltar", id="voltar")
        yield texto_puro("", id="situacao-audio")
        yield Footer()

    @on(Button.Pressed, "#voltar")
    def voltar(self) -> None:
        self.app.pop_screen()

    @on(Button.Pressed, "#comecar")
    def comecar(self) -> None:
        if self.preparando:
            return
        if not falas_do_simulado(self.simulado):
            self.abrir_prova({})
            return
        # Os áudios ficam prontos antes de o relógio começar.
        self.preparando = True
        self.query_one("#comecar", Button).disabled = True
        self.informar("Preparando os áudios...")
        threading.Thread(target=self.preparar_em_segundo_plano, daemon=True).start()

    def informar(self, mensagem: str) -> None:
        self.query_one("#situacao-audio", Static).update(mensagem)

    def preparar_em_segundo_plano(self) -> None:
        def progresso(numero: int, total: int) -> None:
            self.app.call_from_thread(self.informar, f"Preparando áudio {numero} de {total}...")

        try:
            audios, problema = None, ""
            try:
                audios = preparar_audios(self.simulado, self.app.pastas, progresso)
            except ErroDeAudio as erro:
                problema = str(erro)
            self.app.call_from_thread(self.audios_prontos, audios, problema)
        except (RuntimeError, NoMatches, NoActiveAppError):
            pass  # a tela ou o programa foi fechado durante a preparação

    def audios_prontos(self, audios: dict | None, problema: str) -> None:
        self.preparando = False
        if not self.is_current:
            return  # a pessoa voltou para a lista enquanto o áudio era gerado
        self.query_one("#comecar", Button).disabled = False
        if audios is None:
            self.informar(f"A prova não começou: {problema}")
            return
        self.informar("")
        self.avisar_se_nao_couber(audios)
        self.abrir_prova(audios)

    def avisar_se_nao_couber(self, audios: dict) -> None:
        for secao in self.simulado["sections"]:
            total = sum(
                tempo_total(e["audio"], audios[e["id"]].duracao_seg)
                for e in secao["exercicios"]
                if e["id"] in audios
            )
            if total > duracao_seg(secao):
                self.notify(
                    f"Os áudios de {secao['titulo']} não cabem no tempo da seção.",
                    severity="warning",
                    timeout=15,
                    markup=False,
                )

    def abrir_prova(self, audios: dict) -> None:
        try:
            prova = Prova.abrir(self.simulado, self.app.pastas, agora_utc())
        except (OSError, ValueError, KeyError, TypeError) as erro:
            arquivo = caminho_do_andamento(self.simulado["id"], self.app.pastas)
            self.notify(
                f"Não foi possível abrir a prova ({erro}). O arquivo {arquivo} foi mantido.",
                severity="error",
                timeout=15,
                markup=False,
            )
            return
        self.app.switch_screen(TelaProva(prova, audios))


class TelaConfirmacao(ModalScreen[bool]):
    BINDINGS = [Binding("escape", "dismiss(False)", "Cancelar")]

    def __init__(self, pergunta: str, confirmar: str):
        super().__init__()
        self.pergunta = pergunta
        self.confirmar = confirmar

    def compose(self) -> ComposeResult:
        with Vertical(id="caixa"):
            yield texto_puro(self.pergunta)
            with Horizontal(classes="botoes"):
                yield Button("Cancelar", id="cancelar")
                yield Button(self.confirmar, id="confirmar", variant="warning")

    def on_button_pressed(self, evento: Button.Pressed) -> None:
        self.dismiss(evento.button.id == "confirmar")


class TelaProva(Screen):
    """Mostra uma questão por vez, com o texto do exercício ao lado."""

    BINDINGS = [
        Binding("f5", "gravar", "Gravar/parar", priority=True),
        Binding("f7", "mudar(-1)", "Anterior", priority=True),
        Binding("f8", "mudar(1)", "Próxima", priority=True),
        Binding("f9", "encerrar", "Encerrar seção", priority=True),
        Binding("escape", "sair", "Sair"),
    ]

    def __init__(self, prova: Prova, audios: dict | None = None):
        super().__init__()
        self.prova = prova
        self.audios = audios or {}
        self.audicao_tocando = None  # (id do exercício, número da audição)
        self.etapa_da_fala = None  # None, "examinador" ou "gravando"
        self.inicio_da_gravacao = 0.0
        self.indice = 0
        self.exercicio_na_tela = None
        self.ultimo_tique = time.monotonic()
        self.ha_mudancas = False
        self.concluida = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="topo"):
            yield texto_puro("", id="titulo-secao")
            yield Static("", id="relogio")
        yield texto_puro("", id="faixa-audio")
        with Horizontal(id="corpo"):
            yield VerticalScroll(id="painel-texto")
            yield VerticalScroll(id="painel-questao")
        with Horizontal(classes="botoes"):
            yield Button("Anterior", id="anterior")
            yield Button("Próxima", id="proxima", variant="primary")
            yield Button("Encerrar seção", id="encerrar", variant="warning")
        yield Footer()

    async def on_mount(self) -> None:
        if self.prova.terminada:
            self.concluir()
            return
        await self.mostrar_questao()
        self.mostrar_relogio()
        self.set_interval(1, self.tique)

    # --- desenho ---------------------------------------------------------

    @property
    def questoes(self) -> list[tuple[dict, dict]]:
        return self.prova.questoes_da_secao()

    @property
    def questao(self) -> dict:
        return self.questoes[self.indice][1]

    def mostrar_relogio(self) -> None:
        restantes = self.prova.segundos_restantes(agora_utc())
        relogio = self.query_one("#relogio", Static)
        relogio.update(formatar_tempo(restantes))
        relogio.set_class(restantes <= 60, "urgente")

    async def mostrar_questao(self) -> None:
        questoes = self.questoes
        exercicio, questao = questoes[self.indice]
        secao = self.prova.secao_atual
        self.query_one("#titulo-secao", Static).update(
            f"{secao['titulo']}  |  Questão {self.indice + 1} de {len(questoes)}"
        )
        self.query_one("#anterior", Button).disabled = self.indice == 0
        self.query_one("#proxima", Button).disabled = self.indice == len(questoes) - 1

        with self.app.batch_update():
            # O texto só é redesenhado ao trocar de exercício, para não perder
            # a posição da leitura entre questões do mesmo texto.
            if self.exercicio_na_tela != exercicio["id"]:
                self.exercicio_na_tela = exercicio["id"]
                partes = [
                    texto_puro(exercicio["titulo"], classes="titulo"),
                    texto_puro(exercicio["instrucoes"], classes="instrucoes"),
                ]
                for texto in exercicio.get("textos") or []:
                    if texto["titulo"]:
                        partes.append(texto_puro(texto["titulo"], classes="titulo"))
                    partes.append(texto_puro(texto["corpo"], classes="texto"))
                painel = self.query_one("#painel-texto")
                await painel.remove_children()
                await painel.mount(*partes)
                painel.scroll_home(animate=False)

            painel = self.query_one("#painel-questao")
            campo = self.criar_campo(questao)
            await painel.remove_children()
            await painel.mount(texto_puro(questao["enunciado"], classes="enunciado"), campo)
            if questao["tipo"] == "redacao":
                await painel.mount(Static("", id="contador"))
                self.mostrar_contador()
            elif questao["tipo"] in TIPOS_DE_FALA:
                if questao["tipo"] == "leitura_em_voz_alta":
                    await painel.mount(
                        texto_puro(questao["texto_esperado"], classes="leitura"), before=campo
                    )
                await painel.mount(texto_puro("", id="situacao-fala"))
                self.mostrar_fala()
        campo.focus()
        self.refresh_bindings()
        self.atualizar_audio()

    # --- fala --------------------------------------------------------------

    def check_action(self, action: str, parameters) -> bool:
        """F5 só aparece nas questões de fala."""
        if action != "gravar":
            return True
        return bool(self.questoes) and self.questao["tipo"] in TIPOS_DE_FALA

    def mostrar_fala(self) -> None:
        """Atualiza o botão e a situação da gravação."""
        questao = self.questao
        botao = self.query_one("#gravar", Button)
        resposta = self.prova.resposta(questao["id"])
        preparo = self.prova.segundos_de_preparo(agora_utc())
        maximo = questao["duracao_max_seg"]
        rotulo = "Gravar resposta (F5)"
        if self.etapa_da_fala == "gravando":
            gravados = time.monotonic() - self.inicio_da_gravacao
            rotulo = "Parar gravação (F5)"
            situacao = f"GRAVANDO  {formatar_tempo(gravados)} de {formatar_tempo(maximo)}"
        elif self.etapa_da_fala == "examinador":
            situacao = "O examinador está falando. A gravação começa em seguida."
        elif resposta is not None:
            situacao = f"Resposta gravada ({formatar_tempo(resposta['duracao_seg'])})."
        elif preparo > 0:
            situacao = f"Preparo: a gravação será liberada em {formatar_tempo(preparo)}"
        else:
            situacao = f"Até {formatar_tempo(maximo)} de fala. Só há uma tentativa."
        botao.label = rotulo
        botao.disabled = self.etapa_da_fala != "gravando" and (
            self.etapa_da_fala == "examinador" or resposta is not None or preparo > 0
        )
        self.query_one("#situacao-fala", Static).update(situacao)

    @on(Button.Pressed, "#gravar")
    def apertar_gravar(self) -> None:
        self.action_gravar()

    def action_gravar(self) -> None:
        if self.concluida or not self.is_current or self.questao["tipo"] not in TIPOS_DE_FALA:
            return
        if self.etapa_da_fala == "gravando":
            self.terminar_fala()
            return
        if (
            self.etapa_da_fala
            or self.prova.resposta(self.questao["id"]) is not None
            or self.prova.segundos_de_preparo(agora_utc()) > 0
        ):
            return
        audio = self.audios.get(self.questao["id"])
        if audio is None:  # a leitura em voz alta não tem examinador
            self.comecar_gravacao()
            return
        self.etapa_da_fala = "examinador"
        try:
            self.app.tocador.tocar(audio.caminho)
        except ErroDeAudio as erro:
            self.notify(str(erro), severity="error", timeout=15, markup=False)
        self.espera_do_examinador = self.set_timer(audio.duracao_seg, self.comecar_gravacao)
        self.mostrar_fala()

    def comecar_gravacao(self) -> None:
        if self.concluida:
            return
        try:
            self.app.gravador.iniciar()
            self.etapa_da_fala = "gravando"
            self.inicio_da_gravacao = time.monotonic()
        except ErroDeAudio as erro:
            self.etapa_da_fala = None
            self.notify(str(erro), severity="error", timeout=15, markup=False)
        self.mostrar_fala()

    def terminar_fala(self) -> None:
        """Para o que estiver em curso. O que já foi gravado vira a resposta."""
        etapa, self.etapa_da_fala = self.etapa_da_fala, None
        if etapa == "examinador":
            self.espera_do_examinador.stop()
            self.app.tocador.parar()
        elif etapa == "gravando":
            questao_id = self.questao["id"]
            momento = datetime.now().strftime("%Y%m%d-%H%M%S")
            nome = f"{self.prova.simulado['id']}-{questao_id}-{momento}.wav"
            try:
                duracao = self.app.gravador.parar(self.app.pastas.gravacoes / nome)
                self.prova.registrar_gravacao(questao_id, nome, duracao)
            except (ErroDeAudio, OSError) as erro:
                self.notify(str(erro), severity="error", timeout=15, markup=False)
        if etapa and self.query("#situacao-fala"):
            self.mostrar_fala()

    def acompanhar_fala(self) -> None:
        """Chamada a cada segundo: respeita o limite da fala e o fim da seção."""
        if self.etapa_da_fala:
            acabando = self.prova.segundos_restantes(agora_utc()) <= 1
            gravados = time.monotonic() - self.inicio_da_gravacao
            limite = self.questao["duracao_max_seg"]
            if acabando or (self.etapa_da_fala == "gravando" and gravados >= limite):
                self.terminar_fala()
        if self.query("#situacao-fala"):
            self.mostrar_fala()

    # --- escuta ----------------------------------------------------------

    def fase_atual(self) -> Fase | None:
        """Em que ponto está o áudio do exercício na tela, se houver."""
        exercicio = self.questoes[self.indice][0]
        audio = self.audios.get(exercicio["id"])
        if audio is None:
            return None
        passados = self.prova.segundos_do_audio(exercicio["id"], agora_utc())
        return fase_do_audio(exercicio["audio"], audio.duracao_seg, passados)

    def atualizar_audio(self) -> None:
        """Toca o que for a hora de tocar e mostra a situação do áudio."""
        faixa = self.query_one("#faixa-audio", Static)
        fase = self.fase_atual()
        faixa.display = fase is not None
        if fase is None:
            return
        exercicio = self.questoes[self.indice][0]
        total = exercicio["audio"]["audicoes"]
        if fase.nome == "tocando":
            faixa.update(f"Audição {fase.audicao} de {total}: tocando")
            marca = (exercicio["id"], fase.audicao)
            if self.audicao_tocando != marca:
                self.audicao_tocando = marca
                try:
                    self.app.tocador.tocar(
                        self.audios[exercicio["id"]].caminho, fase.segundos
                    )
                except ErroDeAudio as erro:
                    self.notify(str(erro), severity="error", timeout=15, markup=False)
        elif fase.nome == "leitura":
            faixa.update(f"Leia as questões. O áudio começa em {formatar_tempo(fase.segundos)}")
        elif fase.nome == "intervalo":
            faixa.update(
                f"Audição {fase.audicao} de {total} em {formatar_tempo(fase.segundos)}"
            )
        else:
            faixa.update("Áudio encerrado. Termine as respostas e siga em frente.")

    def criar_campo(self, questao: dict):
        """Cria o campo de resposta. O `name` guarda o id da questão."""
        resposta = self.prova.resposta(questao["id"])
        nome = questao["id"]
        if questao["tipo"] == "redacao":
            return TextArea(resposta or "", name=nome, soft_wrap=True)
        if questao["tipo"] in TIPOS_DE_FALA:
            return Button("Gravar resposta (F5)", id="gravar", name=nome, variant="error")
        if questao["tipo"] == "texto_curto":
            return Input(resposta or "", name=nome, placeholder="Digite a resposta")
        if questao["tipo"] == "verdadeiro_falso":
            opcoes = [(True, "Verdadeiro"), (False, "Falso")]
        else:
            opcoes = [(k, f"{k}. {v}") for k, v in questao["opcoes"].items()]
        botoes = [
            BotaoDeOpcao(rotulo, valor, marcado=resposta == valor)
            for valor, rotulo in opcoes
        ]
        return RadioSet(*botoes, name=nome)

    def mostrar_contador(self) -> None:
        palavras = contar_palavras(self.prova.resposta(self.questao["id"]) or "")
        self.query_one("#contador", Static).update(
            f"{palavras} palavra(s), mínimo {self.questao['min_palavras']}"
        )

    # --- respostas ---------------------------------------------------------

    def guardar(self, questao_id: str, valor) -> None:
        if valor != (self.prova.resposta(questao_id) or ""):
            if self.prova.responder(questao_id, valor, agora_utc()):
                self.ha_mudancas = True

    @on(RadioSet.Changed)
    def marcar_opcao(self, evento: RadioSet.Changed) -> None:
        questao_id, valor = evento.radio_set.name, evento.pressed.valor
        if self.prova.resposta(questao_id) != valor:
            if self.prova.responder(questao_id, valor, agora_utc()):
                self.salvar()

    @on(Input.Changed)
    def digitar_curto(self, evento: Input.Changed) -> None:
        self.guardar(evento.input.name, evento.value)

    @on(Input.Submitted)
    async def enviar_curto(self) -> None:
        await self.action_mudar(1)

    @on(TextArea.Changed)
    def digitar_redacao(self, evento: TextArea.Changed) -> None:
        self.guardar(evento.text_area.name, evento.text_area.text)
        if self.query("#contador"):
            self.mostrar_contador()

    def salvar(self) -> None:
        """Grava o andamento. Uma falha de disco avisa, mas não derruba a prova."""
        try:
            self.prova.salvar()
            self.ha_mudancas = False
        except OSError as erro:
            self.notify(
                f"Não foi possível salvar: {erro}", severity="error", markup=False
            )

    def contar_tempo_da_questao(self) -> None:
        agora = time.monotonic()
        if self.questoes:
            self.prova.somar_tempo(self.questao["id"], agora - self.ultimo_tique)
        self.ultimo_tique = agora

    # --- relógio e navegação -----------------------------------------------

    async def tique(self) -> None:
        if self.concluida:
            return
        self.contar_tempo_da_questao()
        self.acompanhar_fala()  # antes de atualizar, que pode encerrar a seção
        try:
            mudou = self.prova.atualizar(agora_utc())
        except OSError as erro:
            self.notify(f"Não foi possível salvar: {erro}", severity="error", markup=False)
            mudou = True
        if mudou:
            await self.trocar_de_secao("O tempo da seção acabou.")
            return
        if self.ha_mudancas:
            self.salvar()
        self.mostrar_relogio()
        self.atualizar_audio()

    async def trocar_de_secao(self, mensagem: str) -> None:
        self.app.tocador.parar()
        # Uma confirmação aberta não vale mais para a seção nova.
        if isinstance(self.app.screen, TelaConfirmacao):
            self.app.pop_screen()
        if self.prova.terminada:
            self.concluir()
            return
        self.notify(mensagem)
        self.indice = 0
        self.exercicio_na_tela = None
        await self.mostrar_questao()
        self.mostrar_relogio()

    def concluir(self) -> None:
        self.concluida = True
        try:
            caminho, resultado = finalizar(self.prova)
        except OSError as erro:
            self.notify(
                f"Não foi possível gravar o resultado: {erro}. As respostas continuam "
                "em andamento/. Abra o simulado de novo para tentar outra vez.",
                severity="error",
                timeout=15,
                markup=False,
            )
            self.app.pop_screen()
            return
        # O resultado já está gravado; só agora a API é chamada.
        self.app.switch_screen(TelaResultado(caminho, resultado, corrigir_ja=True))

    async def action_mudar(self, passo: int) -> None:
        novo = self.indice + passo
        if self.concluida or not 0 <= novo < len(self.questoes):
            return
        if self.etapa_da_fala:
            self.notify("Termine a gravação antes de mudar de questão.")
            return
        # Sair do exercício no meio do áudio faria perder a escuta ou misturar dois.
        if self.questoes[novo][0]["id"] != self.questoes[self.indice][0]["id"]:
            fase = self.fase_atual()
            if fase is not None and fase.nome != "fim":
                self.notify("Espere o áudio terminar para mudar de exercício.")
                return
        self.contar_tempo_da_questao()
        self.salvar()
        self.indice = novo
        await self.mostrar_questao()

    @on(Button.Pressed, "#anterior")
    async def ir_para_anterior(self) -> None:
        await self.action_mudar(-1)

    @on(Button.Pressed, "#proxima")
    async def ir_para_proxima(self) -> None:
        await self.action_mudar(1)

    @on(Button.Pressed, "#encerrar")
    def pedir_encerramento(self) -> None:
        self.action_encerrar()

    def action_encerrar(self) -> None:
        if self.concluida or not self.is_current:
            return
        em_branco = sum(self.prova.resposta(q["id"]) is None for _, q in self.questoes)
        pergunta = "Encerrar esta seção? Ela não poderá ser reaberta."
        if em_branco:
            pergunta += f"\n\nQuestões em branco: {em_branco}."

        async def responder(confirmou: bool | None) -> None:
            if confirmou and not self.concluida:
                self.terminar_fala()
                self.contar_tempo_da_questao()
                self.prova.encerrar_secao(agora_utc())
                await self.trocar_de_secao("Seção encerrada. A próxima já começou.")

        self.app.push_screen(TelaConfirmacao(pergunta, "Encerrar seção"), responder)

    def action_sair(self) -> None:
        def responder(confirmou: bool | None) -> None:
            if confirmou and not self.concluida:
                self.guardar_antes_de_sair()
                self.app.pop_screen()

        self.app.push_screen(
            TelaConfirmacao(
                "Sair da prova? As respostas ficam salvas, mas o relógio continua correndo.",
                "Sair",
            ),
            responder,
        )

    def guardar_antes_de_sair(self) -> None:
        if not self.concluida:
            self.terminar_fala()
            self.app.tocador.parar()
            self.contar_tempo_da_questao()
            self.salvar()
            self.concluida = True


class TelaResultado(Screen):
    BINDINGS = [
        Binding("escape,enter", "app.pop_screen", "Voltar"),
        Binding("c", "corrigir", "Corrigir"),
    ]

    def __init__(self, caminho: Path, resultado: dict, corrigir_ja: bool = False):
        super().__init__()
        self.caminho = caminho
        self.resultado = resultado
        self.corrigir_ja = corrigir_ja

    def compose(self) -> ComposeResult:
        yield Header()
        yield texto_puro("", id="situacao-correcao")
        with VerticalScroll(classes="conteudo"):
            yield texto_puro(descrever_resultado(self.resultado), id="resultado")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(VerticalScroll).focus()
        if self.caminho in self.app.correcoes_em_curso:
            self.informar("Corrigindo com o Gemini...")
        elif self.corrigir_ja:
            self.action_corrigir()
        elif self.pendente:
            self.informar("Há respostas à espera de correção. Tecle C para corrigir.")

    @property
    def pendente(self) -> bool:
        return self.resultado["correcao"] == "pendente"

    def check_action(self, action: str, parameters) -> bool:
        return action != "corrigir" or self.pendente

    def informar(self, mensagem: str) -> None:
        self.query_one("#situacao-correcao", Static).update(mensagem)

    def action_corrigir(self) -> None:
        if not self.pendente or self.caminho in self.app.correcoes_em_curso:
            return
        try:
            configuracao = carregar_configuracao(self.app.pastas)
        except ErroGemini as erro:
            self.informar(f"Há respostas à espera de correção: {erro}")
            return
        self.informar("Corrigindo com o Gemini. Pode levar alguns minutos...")
        self.app.correcoes_em_curso.add(self.caminho)
        # daemon=True: fechar o programa não espera a resposta da internet.
        # A correção continua pendente e pode ser refeita depois.
        threading.Thread(
            target=self.corrigir_em_segundo_plano, args=(configuracao,), daemon=True
        ).start()

    def corrigir_em_segundo_plano(self, configuracao) -> None:
        resultado, mensagem = None, ""
        try:
            resultado, problemas = corrigir_resultado(
                self.caminho, self.app.pastas, configuracao
            )
            mensagem = "; ".join(problemas)
        except ErroGemini as erro:
            mensagem = str(erro)
        except Exception as erro:  # um defeito aqui não pode travar a tela
            mensagem = f"erro inesperado ({type(erro).__name__})"
        try:
            self.app.call_from_thread(self.app.correcao_terminou, self.caminho, resultado, mensagem)
        except RuntimeError:
            pass  # o programa foi fechado durante a correção

    def mostrar_correcao(self, resultado: dict | None, problema: str) -> None:
        if resultado is not None:
            self.resultado = resultado
            self.query_one("#resultado", Static).update(descrever_resultado(resultado))
        if problema:
            self.informar(f"A correção não terminou: {problema}. Tecle C para tentar de novo.")
        else:
            self.informar("Correção concluída. A nota é uma estimativa feita por IA.")
        self.refresh_bindings()


def descrever_nota(soma: dict) -> str:
    texto = f"{soma['pontos']:g} de {soma['pontuacao_maxima']:g}"
    if soma["pontos_pendentes"]:
        texto += f", com {soma['pontos_pendentes']:g} à espera de correção"
    if soma["pontos_nao_avaliados"]:
        texto += f", com {soma['pontos_nao_avaliados']:g} não avaliados"
    return texto


def descrever_resposta(valor) -> str:
    if valor is None:
        return "em branco"
    if isinstance(valor, bool):
        return "Verdadeiro" if valor else "Falso"
    if isinstance(valor, list):
        return " / ".join(valor)
    return str(valor)


def descrever_resultado(resultado: dict) -> str:
    aprovacao = resultado["aprovacao"]
    situacoes = {
        "aprovado": "Aprovação atingida",
        "reprovado": "Aprovação não atingida",
        "nao_declarada": "Aprovação não declarada",
    }
    linhas = [
        f"{resultado['prova']} {resultado['nivel']}  ({resultado['simulado_id']})",
        "",
        f"Nota{' parcial' if resultado['nota_parcial'] else ''}: "
        f"{descrever_nota(resultado['nota'])}",
        situacoes[aprovacao["situacao"]]
        + (f": {aprovacao['motivo']}" if aprovacao["motivo"] else ""),
    ]
    if "media_percentual" in aprovacao:
        linhas.append(f"Média das habilidades: {aprovacao['media_percentual']:g}%")

    linhas += ["", "POR SEÇÃO"]
    for secao in resultado["secoes"].values():
        linhas.append(
            f"- {secao['titulo']}: {descrever_nota(secao)} "
            f"(tempo {formatar_tempo(secao['tempo_usado_seg'])} "
            f"de {formatar_tempo(secao['tempo_disponivel_seg'])})"
        )

    linhas += ["", "POR HABILIDADE"]
    for nome, soma in resultado["habilidades"].items():
        linhas.append(f"- {nome.capitalize()}: {descrever_nota(soma)}")

    if resultado["tipos_de_questao"]:
        linhas += ["", "ACERTOS POR TIPO DE QUESTÃO"]
        for tipo, dados in resultado["tipos_de_questao"].items():
            linhas.append(
                f"- {NOMES_DOS_TIPOS[tipo]}: {dados['acertos']} de {dados['questoes']} "
                f"({dados['percentual']:g}%)"
            )

    linhas += ["", "QUESTÕES"]
    for questao in resultado["questoes"]:
        tempo = formatar_tempo(questao["tempo_seg"])
        inicio = f"- {questao['id']} ({NOMES_DOS_TIPOS[questao['tipo']]}, tempo {tempo}): "
        if questao["tipo"] == "redacao" or questao["tipo"] in TIPOS_DE_FALA:
            estado = "à espera de correção" if questao["situacao"] == "pendente" else (
                f"{questao['pontos']:g} de {questao['pontuacao_maxima']:g}"
            )
            if questao["tipo"] == "redacao":
                tamanho = f"{questao['palavras']} palavra(s)"
            elif questao["resposta"] is None:
                tamanho = "sem gravação"
            else:
                tamanho = f"gravação de {formatar_tempo(questao['resposta']['duracao_seg'])}"
            linhas.append(inicio + f"{tamanho}, {estado}")
        elif questao["acertou"]:
            linhas.append(inicio + f"certa ({descrever_resposta(questao['resposta'])})")
        else:
            linhas.append(
                inicio + f"errada. Sua resposta: {descrever_resposta(questao['resposta'])}. "
                f"Correta: {descrever_resposta(questao['resposta_correta'])}"
            )

    for questao in resultado["questoes"]:
        if questao.get("avaliacao"):
            linhas += ["", *descrever_avaliacao(questao)]
    return "\n".join(linhas)


def descrever_avaliacao(questao: dict) -> list[str]:
    avaliacao = questao["avaliacao"]
    nome = NOMES_DOS_TIPOS[questao["tipo"]].upper()
    linhas = [f"{nome} {questao['id']} (estimativa por IA, {avaliacao['modelo']})"]
    if questao["tipo"] == "redacao":
        linhas.append(f"{questao['palavras']} palavra(s), mínimo {questao['min_palavras']}")
    else:
        linhas += ["O que foi entendido:", questao["transcricao"] or "(nada)", ""]
    if questao["tipo"] == "leitura_em_voz_alta":
        linhas.append(
            f"Palavras certas: {avaliacao['palavras_certas']} de "
            f"{avaliacao['palavras_do_texto']}"
        )
        if avaliacao["palavras_que_faltaram"]:
            linhas.append(f"Faltaram: {', '.join(avaliacao['palavras_que_faltaram'])}")
        return linhas
    linhas.append(avaliacao["comentario"])
    if avaliacao.get("pronuncia"):
        linhas.append(f"Pronúncia (só indicativo): {avaliacao['pronuncia']}")
    for criterio in avaliacao["criterios"]:
        linhas += [
            "",
            f"{criterio['nome']}: {criterio['nota']:g} de {criterio['pontuacao_maxima']:g}",
        ]
        if criterio["trecho"]:
            linhas.append(f"  Trecho: {criterio['trecho']}")
        for erro in criterio["erros"]:
            linhas.append(
                f"  - {erro['trecho']} -> {erro['correcao']}: {erro['explicacao']}"
            )
        linhas.append(f"  Sugestão: {criterio['sugestao']}")
    if avaliacao["texto_corrigido"]:
        linhas += ["", "Texto corrigido:", avaliacao["texto_corrigido"]]
    return linhas


class Aplicativo(App):
    TITLE = "Simulados de idiomas"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [Binding("ctrl+q", "quit", "Fechar", priority=True)]
    CSS = """
    .rotulo { padding: 1 2; text-style: bold; }
    .conteudo { padding: 1 2; height: 1fr; }
    .botoes { height: auto; align-horizontal: center; }
    .botoes Button { margin: 0 1; }
    #aviso-erros { padding: 0 2; color: $warning; height: auto; }
    #situacao-correcao { padding: 1 2 0 2; color: $warning; height: auto; }
    #situacao-audio { padding: 0 2; color: $warning; height: auto; }
    #faixa-audio { padding: 0 2; color: $accent; text-style: bold; height: 1; display: none; }
    #topo { height: 3; padding: 1 2; background: $panel; }
    #titulo-secao { width: 1fr; }
    #relogio { width: auto; text-style: bold; }
    #relogio.urgente { color: $error; }
    #corpo { height: 1fr; }
    #painel-texto { width: 1fr; padding: 1 2; border-right: solid $panel; }
    #painel-questao { width: 1fr; padding: 1 2; }
    .titulo { text-style: bold; margin-bottom: 1; }
    .instrucoes { text-style: italic; margin-bottom: 1; }
    .texto, .enunciado { margin-bottom: 1; }
    #gravar { margin-bottom: 1; }
    #situacao-fala { text-style: bold; }
    .leitura { margin-bottom: 1; padding: 1 2; background: $panel; }
    RadioSet { width: 100%; }
    RadioSet > BotaoDeOpcao { width: 100%; height: auto; text-wrap: wrap; text-overflow: fold; }
    TextArea { height: 1fr; min-height: 8; }
    TelaConfirmacao { align: center middle; }
    #caixa { width: 60; height: auto; padding: 1 2; border: thick $warning; background: $surface; }
    #caixa .botoes { margin-top: 1; }
    """

    def __init__(
        self,
        pastas: Pastas | None = None,
        tocador: Tocador | None = None,
        gravador: Gravador | None = None,
    ):
        super().__init__()
        self.pastas = pastas or Pastas()
        self.tocador = tocador or Tocador(self.pastas)
        self.gravador = gravador or Gravador()
        self.correcoes_em_curso: set[Path] = set()

    def correcao_terminou(
        self, caminho: Path, resultado: dict | None, problema: str
    ) -> None:
        """Atualiza a tela, se o resultado ainda estiver aberto."""
        self.correcoes_em_curso.discard(caminho)
        for tela in self.screen_stack:
            if isinstance(tela, TelaResultado) and tela.caminho == caminho:
                tela.mostrar_correcao(resultado, problema)

    def on_mount(self) -> None:
        limpar_andamentos_finalizados(self.pastas)
        self.push_screen(TelaInicial())

    async def action_quit(self) -> None:
        for tela in self.screen_stack:
            if isinstance(tela, TelaProva):
                tela.guardar_antes_de_sair()
        self.exit()
