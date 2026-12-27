"""Interface no terminal, feita com Textual."""

import threading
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
from app.audio import ErroDeAudio, Tocador, falas_do_simulado, preparar_audios
from app.catalogo import carregar_simulados, nao_finalizados
from app.correcao import contar_palavras
from app.correcao_ia import corrigir_com_mensagem
from app.gemini import ErroGemini, carregar_configuracao
from app.gravacao import Gravador
from app.prova import Prova, agora_utc, caminho_do_andamento
from app.registro import registrar
from app.resultados import limpar_andamentos_finalizados, listar_resultados
from app.sessao import Sessao
from app.textos import (
    NOMES_DOS_IDIOMAS,
    PERGUNTA_AO_SAIR,
    TIPOS_DE_FALA,
    descrever_resultado,
    formatar_tempo,
    instrucoes_da_prova,
    secoes_com_audio_longo,
)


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
        linhas = instrucoes_da_prova(
            simulado, "Para testar antes, rode: python -m app microfone"
        )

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
        for aviso in secoes_com_audio_longo(self.simulado, audios):
            self.notify(aviso, severity="warning", timeout=15, markup=False)
        self.abrir_prova(audios)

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
    """Mostra uma questão por vez. As regras da prova estão em app/sessao.py."""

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
        self.exercicio_na_tela = None
        self.sessao: Sessao | None = None  # criada quando a tela abre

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
        self.sessao = Sessao(
            self.prova,
            self.audios,
            self.app.tocador,
            self.app.gravador,
            agora=lambda: agora_utc(),
            avisar=self.avisar,
        )
        if self.prova.terminada:
            self.concluir()
            return
        await self.mostrar_questao()
        self.mostrar_relogio()
        self.set_interval(1, self.tique)

    def avisar(self, mensagem: str, grave: bool) -> None:
        self.notify(
            mensagem,
            severity="error" if grave else "information",
            timeout=15 if grave else 5,
            markup=False,
        )

    # --- desenho ---------------------------------------------------------

    @property
    def questao(self) -> dict:
        return self.sessao.questao

    def mostrar_relogio(self) -> None:
        restantes = self.sessao.segundos_restantes()
        relogio = self.query_one("#relogio", Static)
        relogio.update(formatar_tempo(restantes))
        relogio.set_class(restantes <= 60, "urgente")

    async def mostrar_questao(self) -> None:
        sessao = self.sessao
        exercicio, questao = sessao.exercicio, sessao.questao
        self.query_one("#titulo-secao", Static).update(sessao.titulo)
        self.query_one("#anterior", Button).disabled = sessao.indice == 0
        self.query_one("#proxima", Button).disabled = (
            sessao.indice == len(sessao.questoes) - 1
        )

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
        self.mostrar_audio()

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

    def mostrar_audio(self) -> None:
        texto = self.sessao.acompanhar_audio()
        faixa = self.query_one("#faixa-audio", Static)
        faixa.display = texto is not None
        faixa.update(texto or "")

    def mostrar_fala(self) -> None:
        situacao = self.sessao.situacao_da_fala()
        botao = self.query_one("#gravar", Button)
        botao.label = situacao.botao
        botao.disabled = not situacao.pode_apertar
        self.query_one("#situacao-fala", Static).update(situacao.texto)

    # --- fala --------------------------------------------------------------

    def check_action(self, action: str, parameters) -> bool:
        """F5 só aparece nas questões de fala."""
        return action != "gravar" or (self.sessao is not None and self.sessao.eh_fala)

    @on(Button.Pressed, "#gravar")
    def apertar_gravar(self) -> None:
        self.action_gravar()

    def action_gravar(self) -> None:
        if not self.is_current or not self.sessao.eh_fala:
            return
        espera = self.sessao.apertar_gravar()
        if espera is not None:
            self.set_timer(espera, self.comecar_gravacao)
        self.mostrar_fala()

    def comecar_gravacao(self) -> None:
        self.sessao.comecar_gravacao()
        if self.query("#situacao-fala"):
            self.mostrar_fala()

    # --- respostas ---------------------------------------------------------

    @on(RadioSet.Changed)
    def marcar_opcao(self, evento: RadioSet.Changed) -> None:
        self.sessao.marcar(evento.radio_set.name, evento.pressed.valor)

    @on(Input.Changed)
    def digitar_curto(self, evento: Input.Changed) -> None:
        self.sessao.digitar(evento.input.name, evento.value)

    @on(Input.Submitted)
    async def enviar_curto(self) -> None:
        await self.action_mudar(1)

    @on(TextArea.Changed)
    def digitar_redacao(self, evento: TextArea.Changed) -> None:
        self.sessao.digitar(evento.text_area.name, evento.text_area.text)
        if self.query("#contador"):
            self.mostrar_contador()

    # --- relógio e navegação -----------------------------------------------

    async def tique(self) -> None:
        if self.sessao.concluida:
            return
        if self.sessao.tique():
            await self.trocar_de_secao("O tempo da seção acabou.")
            return
        self.mostrar_relogio()
        self.mostrar_audio()
        if self.query("#situacao-fala"):
            self.mostrar_fala()

    async def trocar_de_secao(self, mensagem: str) -> None:
        # Uma confirmação aberta não vale mais para a seção nova.
        if isinstance(self.app.screen, TelaConfirmacao):
            self.app.pop_screen()
        if self.prova.terminada:
            self.concluir()
            return
        self.notify(mensagem)
        self.exercicio_na_tela = None
        await self.mostrar_questao()
        self.mostrar_relogio()

    def concluir(self) -> None:
        final = self.sessao.finalizar()
        if final is None:
            self.app.pop_screen()
            return
        # O resultado já está gravado; só agora a API é chamada.
        self.app.switch_screen(TelaResultado(*final, corrigir_ja=True))

    async def action_mudar(self, passo: int) -> None:
        if self.sessao.mudar(passo):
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
        if self.sessao.concluida or not self.is_current:
            return

        async def responder(confirmou: bool | None) -> None:
            if confirmou and not self.sessao.concluida:
                self.sessao.encerrar_secao()
                await self.trocar_de_secao("Seção encerrada. A próxima já começou.")

        pergunta = self.sessao.pergunta_de_encerramento()
        self.app.push_screen(TelaConfirmacao(pergunta, "Encerrar seção"), responder)

    def action_sair(self) -> None:
        def responder(confirmou: bool | None) -> None:
            if confirmou and not self.sessao.concluida:
                self.sessao.sair()
                self.app.pop_screen()

        self.app.push_screen(TelaConfirmacao(PERGUNTA_AO_SAIR, "Sair"), responder)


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
        resultado, mensagem = corrigir_com_mensagem(
            self.caminho, self.app.pastas, configuracao
        )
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

    def _handle_exception(self, error: Exception) -> None:
        """O Textual fecha o programa e mostra o erro; aqui ele também é registrado."""
        registrar(self.pastas, error)
        super()._handle_exception(error)

    def on_mount(self) -> None:
        limpar_andamentos_finalizados(self.pastas)
        self.push_screen(TelaInicial())

    async def action_quit(self) -> None:
        for tela in self.screen_stack:
            if isinstance(tela, TelaProva):
                tela.sessao.sair()
        self.exit()
