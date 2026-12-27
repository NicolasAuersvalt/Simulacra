"""Interface gráfica, em janela própria, feita com CustomTkinter.

Cada tela é uma classe que ocupa a janela inteira. As regras da prova estão em
app/sessao.py, e os textos comuns ao terminal, em app/textos.py.

O Tk só pode ser usado pela linha de execução principal. Por isso o que demora
(gerar áudio, corrigir, testar o microfone) roda em `em_segundo_plano`, e o que
precisa mudar na tela volta pela fila da janela.
"""

import ctypes
import queue
import threading
import tkinter
from collections.abc import Callable
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

from app.arquivos import Pastas, gravar_json, ler_json
from app.audio import ErroDeAudio, Tocador, falas_do_simulado, preparar_audios
from app.catalogo import carregar_simulados, nao_finalizados
from app.correcao import contar_palavras
from app.correcao_ia import corrigir_com_mensagem
from app.gemini import ErroGemini, carregar_configuracao
from app.gravacao import Gravador, testar_microfone
from app.prova import Prova, agora_utc, caminho_do_andamento
from app.registro import ainda_respondendo, parar_vigilancia, registrar, vigiar_quedas
from app.resultados import limpar_andamentos_finalizados, listar_resultados
from app.sessao import Sessao
from app.textos import (
    NOMES_DOS_IDIOMAS,
    PERGUNTA_AO_SAIR,
    TIPOS_DE_FALA,
    descrever_nota,
    descrever_resultado,
    formatar_tempo,
    instrucoes_da_prova,
    secoes_com_audio_longo,
    tem_fala,
)

# Cada cor é um par (tema claro, tema escuro).
FUNDO = ("#F3F4F7", "#15181D")
CARTAO = ("#FFFFFF", "#1F232B")
BORDA = ("#CFD5DE", "#3A414D")
TEXTO = ("#1B1F26", "#E9EBEF")
SUAVE = ("#525B69", "#A3ACBA")
DESTAQUE = ("#2B59C3", "#3F6FDB")
DESTAQUE_ESCURO = ("#214799", "#5583E8")
MARCADO = ("#E2EAFC", "#263863")
PERIGO = ("#B83232", "#C44545")
PERIGO_ESCURO = ("#942626", "#D95B5B")
AVISO = ("#7A4B00", "#F2C066")
URGENTE = ("#B83232", "#FF8A8A")

FONTE = "Segoe UI"
TAMANHO_MINIMO, TAMANHO_PADRAO, TAMANHO_MAXIMO = 12, 16, 26


class Preferencias:
    """Tamanho da letra e tema, guardados em preferencias.json."""

    def __init__(self, pastas: Pastas):
        self.caminho = pastas.raiz / "preferencias.json"
        try:
            dados = ler_json(self.caminho)
            tamanho, tema = dados["tamanho"], dados["tema"]
        except (OSError, ValueError, KeyError, TypeError):
            tamanho, tema = None, None
        valido = type(tamanho) is int and TAMANHO_MINIMO <= tamanho <= TAMANHO_MAXIMO
        self.tamanho = tamanho if valido else TAMANHO_PADRAO
        self.tema = tema if tema in ("light", "dark") else "light"

    def salvar(self) -> None:
        try:
            gravar_json(self.caminho, {"tamanho": self.tamanho, "tema": self.tema})
        except OSError:
            pass  # perder a preferência não pode atrapalhar a prova


class Fontes:
    """Fontes compartilhadas: mudar o tamanho aqui muda todos os textos."""

    def __init__(self, tamanho: int):
        self.normal = ctk.CTkFont(FONTE, tamanho)
        self.negrito = ctk.CTkFont(FONTE, tamanho, "bold")
        self.titulo = ctk.CTkFont(FONTE, tamanho + 5, "bold")
        self.relogio = ctk.CTkFont(FONTE, tamanho + 10, "bold")

    def mudar(self, tamanho: int) -> None:
        self.normal.configure(size=tamanho)
        self.negrito.configure(size=tamanho)
        self.titulo.configure(size=tamanho + 5)
        self.relogio.configure(size=tamanho + 10)


# --- peças --------------------------------------------------------------------


def quebrar_linhas(rotulo: ctk.CTkLabel, recipiente, margem: int) -> None:
    """Faz o texto do rótulo ocupar várias linhas, conforme a largura do recipiente.

    O recipiente não pode ser a janela inteira: ela recebe também os eventos de
    tamanho de todas as peças, e cada ajuste provocaria outro, sem fim.
    """

    def ajustar(evento) -> None:
        if rotulo.winfo_exists():
            largura = evento.width / ctk.ScalingTracker.get_widget_scaling(rotulo)
            rotulo.configure(wraplength=max(120, int(largura) - margem))

    recipiente.bind("<Configure>", ajustar, add="+")


def botao(pai, texto: str, comando, fontes: Fontes, estilo: str = "neutro") -> ctk.CTkButton:
    cores = {
        "principal": (DESTAQUE, DESTAQUE_ESCURO, "#FFFFFF", 0),
        "perigo": (PERIGO, PERIGO_ESCURO, "#FFFFFF", 0),
        "neutro": (CARTAO, MARCADO, TEXTO, 1),
    }[estilo]
    fundo, sobre, letra, borda = cores
    return ctk.CTkButton(
        pai,
        text=texto,
        command=comando,
        font=fontes.negrito if estilo != "neutro" else fontes.normal,
        fg_color=fundo,
        hover_color=sobre,
        text_color=letra,
        text_color_disabled=("#8A93A0", "#7C8593"),
        border_width=borda,
        border_color=BORDA,
        height=40,
        corner_radius=8,
    )


class Leitura(ctk.CTkTextbox):
    """Texto só para ler, com rolagem. Recebe pares (texto, estilo)."""

    def __init__(self, pai, fontes: Fontes):
        super().__init__(
            pai,
            font=fontes.normal,
            fg_color=CARTAO,
            text_color=TEXTO,
            border_width=1,
            border_color=BORDA,
            corner_radius=10,
            wrap="word",
            activate_scrollbars=True,
        )
        self.fontes = fontes
        self._textbox.configure(padx=14, pady=12, spacing2=4, spacing3=4)
        self._estilizar()
        self.configure(state="disabled")

    def mostrar(self, partes: list[tuple[str, str]]) -> None:
        self.configure(state="normal")
        self.delete("1.0", "end")
        for texto, estilo in partes:
            self.insert("end", texto, estilo)
        self.configure(state="disabled")
        self.yview_moveto(0)

    def texto(self) -> str:
        return self.get("1.0", "end").strip()

    def _estilizar(self) -> None:
        # O CTkTextbox não aceita fonte por trecho, porque ela não seguiria a
        # escala do Windows. Aqui a escala é aplicada a cada mudança.
        for estilo in ("titulo", "negrito"):
            fonte = self._apply_font_scaling(getattr(self.fontes, estilo))
            self._textbox.tag_configure(estilo, font=fonte)

    def _update_font(self) -> None:
        super()._update_font()
        self._estilizar()

    def _set_scaling(self, *argumentos, **nomeados) -> None:
        super()._set_scaling(*argumentos, **nomeados)
        self._estilizar()


class Opcoes(ctk.CTkFrame):
    """Alternativas de uma questão. Cada uma é uma faixa clicável por inteiro."""

    def __init__(self, pai, fontes: Fontes, opcoes: list, marcada, ao_marcar: Callable):
        super().__init__(pai, fg_color="transparent")
        self.ao_marcar = ao_marcar
        self.faixas = {}
        for tecla, valor, texto in opcoes:
            faixa = ctk.CTkFrame(self, border_width=1, corner_radius=8)
            faixa.pack(fill="x", pady=5)
            sinal = ctk.CTkLabel(faixa, text="○", font=fontes.negrito, text_color=DESTAQUE)
            sinal.pack(side="left", padx=(14, 8), pady=10, anchor="n")
            rotulo = ctk.CTkLabel(
                faixa, text=texto, font=fontes.normal, text_color=TEXTO,
                justify="left", anchor="w",
            )
            rotulo.pack(side="left", fill="x", expand=True, padx=(0, 14), pady=10)
            quebrar_linhas(rotulo, faixa, 70)
            for peca in (faixa, sinal, rotulo):
                peca.bind("<Button-1>", lambda _, v=valor: self.marcar(v))
                peca.configure(cursor="hand2")
            self.faixas[valor] = (tecla, faixa, sinal)
        self.pintar(marcada)

    def pintar(self, marcada) -> None:
        for valor, (_, faixa, sinal) in self.faixas.items():
            # `is` separa False de None: questão em branco não marca "Falso".
            ativa = marcada is not None and valor == marcada
            faixa.configure(
                fg_color=MARCADO if ativa else CARTAO,
                border_color=DESTAQUE if ativa else BORDA,
            )
            sinal.configure(text="●" if ativa else "○")

    def marcar(self, valor) -> None:
        self.pintar(valor)
        self.ao_marcar(valor)

    def tecla(self, letra: str) -> None:
        for valor, (tecla, _, _) in self.faixas.items():
            if tecla.upper() == letra.upper():
                self.marcar(valor)


# --- telas --------------------------------------------------------------------


class Tela(ctk.CTkFrame):
    def __init__(self, janela: "Janela"):
        super().__init__(janela.corpo, fg_color="transparent")
        self.janela = janela
        self.fontes = janela.fontes
        self.agendados: set[str] = set()

    def agendar(self, milissegundos: int, funcao: Callable) -> None:
        """Como `after`, mas cancelado se a tela fechar antes."""

        def executar() -> None:
            self.agendados.discard(identificador)
            funcao()

        identificador = self.after(milissegundos, executar)
        self.agendados.add(identificador)

    def destroy(self) -> None:
        for identificador in self.agendados:
            self.after_cancel(identificador)
        self.agendados.clear()
        super().destroy()

    def tecla(self, evento) -> None:
        """Atalhos de teclado da tela."""

    def pode_fechar(self) -> bool:
        return True


class TelaInicial(Tela):
    """Idioma, nível e simulados por fazer; e a lista de resultados."""

    RESULTADOS = "Resultados"

    def __init__(self, janela: "Janela"):
        super().__init__(janela)
        simulados, self.com_erro = carregar_simulados(janela.pastas)
        self.disponiveis = nao_finalizados(simulados, janela.pastas)

        abas = [*NOMES_DOS_IDIOMAS.values(), self.RESULTADOS]
        if janela.aba not in abas:
            com_simulado = [
                nome
                for idioma, nome in NOMES_DOS_IDIOMAS.items()
                if any(s["language"] == idioma for s in self.disponiveis)
            ]
            janela.aba = (com_simulado or abas)[0]
        self.abas = self.seletor(abas, janela.aba, self.escolher_aba)
        self.abas.pack(anchor="w", pady=(0, 12))
        self.area = ctk.CTkFrame(self, fg_color="transparent")
        self.area.pack(fill="both", expand=True)
        if self.com_erro:
            botao(
                self, f"{len(self.com_erro)} arquivo(s) de simulados com erro. Ver detalhes",
                self.mostrar_erros, self.fontes,
            ).pack(anchor="w", pady=(10, 0))
        self.desenhar()

    def seletor(self, valores: list[str], escolhido: str, comando) -> ctk.CTkSegmentedButton:
        seletor = ctk.CTkSegmentedButton(
            self if valores[-1] == self.RESULTADOS else self.area,
            values=valores, command=comando, font=self.fontes.normal, height=40,
            fg_color=BORDA, selected_color=DESTAQUE, selected_hover_color=DESTAQUE_ESCURO,
            unselected_color=CARTAO, unselected_hover_color=MARCADO, text_color=TEXTO,
        )
        seletor.set(escolhido)
        self.colorir(seletor, escolhido)
        return seletor

    @staticmethod
    def colorir(seletor: ctk.CTkSegmentedButton, escolhido: str) -> None:
        """Letra branca só na parte escolhida, para ler bem no tema claro."""
        for valor, parte in seletor._buttons_dict.items():
            parte.configure(text_color="#FFFFFF" if valor == escolhido else TEXTO)

    def escolher_aba(self, aba: str) -> None:
        self.janela.aba = aba
        self.colorir(self.abas, aba)
        self.desenhar()

    def escolher_nivel(self, nivel: str) -> None:
        self.janela.nivel = nivel
        self.desenhar()

    def desenhar(self) -> None:
        for peca in self.area.winfo_children():
            peca.destroy()
        if self.janela.aba == self.RESULTADOS:
            self.desenhar_resultados()
        else:
            self.desenhar_simulados()

    def lista(self) -> ctk.CTkScrollableFrame:
        lista = ctk.CTkScrollableFrame(self.area, fg_color="transparent")
        lista.pack(fill="both", expand=True)
        return lista

    def vazio(self, mensagem: str) -> None:
        ctk.CTkLabel(
            self.area, text=mensagem, font=self.fontes.normal, text_color=SUAVE
        ).pack(anchor="w", pady=20)

    def cartao(self, lista, titulo, detalhe, situacao, acao, comando) -> None:
        cartao = ctk.CTkFrame(
            lista, fg_color=CARTAO, border_width=1, border_color=BORDA, corner_radius=10
        )
        cartao.pack(fill="x", pady=6, padx=(0, 8))
        cartao.grid_columnconfigure(0, weight=1)
        linhas = [(titulo, self.fontes.negrito, TEXTO), (detalhe, self.fontes.normal, SUAVE)]
        if situacao:
            linhas.append((situacao, self.fontes.negrito, AVISO))
        for numero, (texto, fonte, cor) in enumerate(linhas):
            rotulo = ctk.CTkLabel(
                cartao, text=texto, font=fonte, text_color=cor, justify="left", anchor="w"
            )
            borda = (12 if numero == 0 else 2, 12 if numero == len(linhas) - 1 else 2)
            rotulo.grid(row=numero, column=0, sticky="ew", padx=16, pady=borda)
            quebrar_linhas(rotulo, cartao, 210)
        botao(cartao, acao, comando, self.fontes, "principal").grid(
            row=0, column=1, rowspan=len(linhas), padx=16, pady=12
        )

    def desenhar_simulados(self) -> None:
        do_idioma = [
            s for s in self.disponiveis
            if NOMES_DOS_IDIOMAS[s["language"]] == self.janela.aba
        ]
        niveis = sorted({s["level"] for s in do_idioma})
        if not niveis:
            self.vazio("Nenhum simulado por fazer neste idioma.")
            return
        if self.janela.nivel not in niveis:
            self.janela.nivel = niveis[0]
        self.seletor(niveis, self.janela.nivel, self.escolher_nivel).pack(anchor="w")
        lista = self.lista()
        for simulado in do_idioma:
            if simulado["level"] != self.janela.nivel:
                continue
            andamento = caminho_do_andamento(simulado["id"], self.janela.pastas).exists()
            self.cartao(
                lista,
                f"{simulado['exam']} {simulado['level']}  ({simulado['id']})",
                simulado["descricao"],
                "Em andamento: o relógio está correndo" if andamento else "",
                "Continuar" if andamento else "Abrir",
                lambda s=simulado: self.janela.abrir(TelaInstrucoes, s),
            )

    def desenhar_resultados(self) -> None:
        resultados = listar_resultados(self.janela.pastas)
        if not resultados:
            self.vazio("Nenhuma prova finalizada.")
            return
        lista = self.lista()
        for caminho, resultado in reversed(resultados):
            pendente = resultado["correcao"] == "pendente"
            self.cartao(
                lista,
                f"{resultado['prova']} {resultado['nivel']}  ({resultado['simulado_id']})",
                f"Nota: {descrever_nota(resultado['nota'])}",
                "Há respostas à espera de correção" if pendente else "",
                "Ver",
                lambda c=caminho, r=resultado: self.janela.abrir(TelaResultado, c, r),
            )

    def mostrar_erros(self) -> None:
        # As mensagens do validador nunca mostram respostas.
        linhas = []
        for nome, erros in self.com_erro.items():
            linhas += [nome, *(f"  - {erro}" for erro in erros[:5])]
        messagebox.showwarning("Simulados com erro", "\n".join(linhas), parent=self.janela)


class TelaInstrucoes(Tela):
    """Resumo da prova antes de o relógio começar."""

    def __init__(self, janela: "Janela", simulado: dict):
        super().__init__(janela)
        self.simulado = simulado
        em_andamento = caminho_do_andamento(simulado["id"], janela.pastas).exists()

        barra = ctk.CTkFrame(self, fg_color="transparent")
        barra.pack(side="bottom", fill="x", pady=(12, 0))
        self.comecar = botao(
            barra, "Continuar prova" if em_andamento else "Começar prova",
            self.preparar, self.fontes, "principal",
        )
        self.comecar.pack(side="left")
        self.microfone = None
        if tem_fala(simulado):
            self.microfone = botao(barra, "Testar microfone", self.testar, self.fontes)
            self.microfone.pack(side="left", padx=10)
        self.voltar = botao(barra, "Voltar", self.sair, self.fontes)
        self.voltar.pack(side="right")
        self.situacao = ctk.CTkLabel(
            self, text="", font=self.fontes.negrito, text_color=AVISO, anchor="w",
            justify="left",
        )
        self.situacao.pack(side="bottom", fill="x", pady=(10, 0))
        quebrar_linhas(self.situacao, self, 10)

        linhas = instrucoes_da_prova(simulado, "Teste antes com o botão abaixo.")
        self.leitura = Leitura(self, self.fontes)
        self.leitura.pack(fill="both", expand=True)
        self.leitura.mostrar(
            [(linhas[0] + "\n", "titulo"), ("\n".join(linhas[1:]), "normal")]
        )

    def sair(self) -> None:
        self.janela.abrir(TelaInicial)

    def ocupar(self, ocupada: bool) -> None:
        for peca in (self.comecar, self.microfone):
            if peca is not None:
                peca.configure(state="disabled" if ocupada else "normal")

    def informar(self, mensagem: str) -> None:
        self.situacao.configure(text=mensagem)

    def testar(self) -> None:
        self.ocupar(True)
        self.voltar.configure(state="disabled")  # o teste usa o som e o microfone

        def terminar(_) -> None:
            self.ocupar(False)
            self.voltar.configure(state="normal")

        self.janela.em_segundo_plano(
            self,
            lambda informar: testar_microfone(self.janela.pastas, informar),
            terminar,
        )

    def preparar(self) -> None:
        if not falas_do_simulado(self.simulado):
            self.abrir_prova({})
            return
        # Os áudios ficam prontos antes de o relógio começar.
        self.ocupar(True)
        self.informar("Preparando os áudios...")

        def gerar(informar):
            def progresso(numero: int, total: int) -> None:
                informar(f"Preparando áudio {numero} de {total}...")

            try:
                return preparar_audios(self.simulado, self.janela.pastas, progresso), ""
            except ErroDeAudio as erro:
                return None, str(erro)

        self.janela.em_segundo_plano(self, gerar, self.audios_prontos)

    def audios_prontos(self, retorno: tuple[dict | None, str]) -> None:
        audios, problema = retorno
        self.ocupar(False)
        if audios is None:
            self.informar(f"A prova não começou: {problema}")
            return
        self.informar("")
        for aviso in secoes_com_audio_longo(self.simulado, audios):
            self.janela.avisar(aviso, True)
        self.abrir_prova(audios)

    def abrir_prova(self, audios: dict) -> None:
        try:
            prova = Prova.abrir(self.simulado, self.janela.pastas, agora_utc())
        except (OSError, ValueError, KeyError, TypeError) as erro:
            arquivo = caminho_do_andamento(self.simulado["id"], self.janela.pastas)
            self.informar(
                f"Não foi possível abrir a prova ({erro}). O arquivo {arquivo} foi mantido."
            )
            return
        self.janela.abrir(TelaProva, prova, audios)


class TelaProva(Tela):
    """Uma questão por vez, com o texto do exercício ao lado."""

    def __init__(self, janela: "Janela", prova: Prova, audios: dict):
        super().__init__(janela)
        self.prova = prova
        self.sessao = Sessao(
            prova, audios, janela.tocador, janela.gravador,
            agora=lambda: agora_utc(), avisar=janela.avisar,
        )
        self.exercicio_na_tela = None
        self.opcoes: Opcoes | None = None
        self.editor: ctk.CTkTextbox | None = None
        self.contador = self.gravar = self.situacao_fala = None
        self.montar()
        if prova.terminada:
            # A troca de tela só pode acontecer depois que esta terminar de abrir.
            self.agendar(1, self.concluir)
            return
        self.mostrar_questao()
        self.mostrar_relogio()
        self.agendar(1000, self.bater)

    def montar(self) -> None:
        topo = ctk.CTkFrame(self, fg_color="transparent")
        topo.pack(fill="x")
        self.titulo = ctk.CTkLabel(topo, text="", font=self.fontes.negrito, text_color=TEXTO)
        self.titulo.pack(side="left")
        self.relogio = ctk.CTkLabel(topo, text="", font=self.fontes.relogio, text_color=TEXTO)
        self.relogio.pack(side="right")

        self.faixa_audio = ctk.CTkLabel(
            self, text="", font=self.fontes.negrito, text_color=TEXTO, fg_color=MARCADO,
            corner_radius=8, height=38,
        )

        # A barra é posta antes do corpo para nunca sumir em janelas baixas.
        barra = ctk.CTkFrame(self, fg_color="transparent")
        barra.pack(side="bottom", fill="x", pady=(12, 0))
        self.anterior = botao(barra, "Anterior (F7)", lambda: self.mudar(-1), self.fontes)
        self.anterior.pack(side="left")
        self.proxima = botao(
            barra, "Próxima (F8)", lambda: self.mudar(1), self.fontes, "principal"
        )
        self.proxima.pack(side="left", padx=10)
        botao(barra, "Sair", self.pedir_saida, self.fontes).pack(side="right")
        botao(
            barra, "Encerrar seção (F9)", self.pedir_encerramento, self.fontes
        ).pack(side="right", padx=10)

        self.miolo = ctk.CTkFrame(self, fg_color="transparent")
        self.miolo.pack(fill="both", expand=True, pady=(10, 0))
        self.miolo.grid_columnconfigure((0, 1), weight=1, uniform="metades")
        self.miolo.grid_rowconfigure(0, weight=1)
        self.leitura = Leitura(self.miolo, self.fontes)
        self.leitura.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        # A redação usa o painel fixo, para o editor ocupar toda a altura.
        self.painel_fixo = ctk.CTkFrame(self.miolo, fg_color="transparent")
        self.painel_rolante = ctk.CTkScrollableFrame(self.miolo, fg_color="transparent")

    # --- desenho -----------------------------------------------------------

    def mostrar_relogio(self) -> None:
        restantes = self.sessao.segundos_restantes()
        self.relogio.configure(
            text=formatar_tempo(restantes), text_color=URGENTE if restantes <= 60 else TEXTO
        )

    def mostrar_questao(self) -> None:
        sessao = self.sessao
        exercicio, questao = sessao.exercicio, sessao.questao
        self.titulo.configure(text=sessao.titulo)
        ultima = sessao.indice == len(sessao.questoes) - 1
        self.anterior.configure(state="disabled" if sessao.indice == 0 else "normal")
        self.proxima.configure(
            state="disabled" if ultima else "normal", fg_color=BORDA if ultima else DESTAQUE
        )

        # O texto só é redesenhado ao trocar de exercício, para não perder a
        # posição da leitura entre questões do mesmo texto.
        if self.exercicio_na_tela != exercicio["id"]:
            self.exercicio_na_tela = exercicio["id"]
            partes = [(exercicio["titulo"] + "\n", "titulo"), (exercicio["instrucoes"], "normal")]
            for texto in exercicio.get("textos") or []:
                partes.append(("\n\n", "normal"))
                if texto["titulo"]:
                    partes.append((texto["titulo"] + "\n", "negrito"))
                partes.append((texto["corpo"], "normal"))
            self.leitura.mostrar(partes)

        for painel in (self.painel_fixo, self.painel_rolante):
            for peca in painel.winfo_children():
                peca.destroy()
        self.opcoes = self.editor = self.contador = self.gravar = self.situacao_fala = None
        redacao = questao["tipo"] == "redacao"
        painel, outro = self.painel_rolante, self.painel_fixo
        if redacao:
            painel, outro = outro, painel
        outro.grid_forget()
        painel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        self.rotulo(painel, questao["enunciado"], self.fontes.negrito)
        if redacao:
            self.criar_editor(painel, questao)
        elif questao["tipo"] in TIPOS_DE_FALA:
            self.criar_fala(painel, questao)
        elif questao["tipo"] == "texto_curto":
            self.criar_texto_curto(painel, questao)
        else:
            self.criar_opcoes(painel, questao)
        if not redacao:
            painel._parent_canvas.yview_moveto(0)
        if self.editor is None and questao["tipo"] != "texto_curto":
            self.focus_set()  # assim as teclas A, B e C respondem a questão
        self.mostrar_audio()

    def rotulo(self, painel, texto: str, fonte) -> ctk.CTkLabel:
        rotulo = ctk.CTkLabel(
            painel, text=texto, font=fonte, text_color=TEXTO, justify="left", anchor="w"
        )
        rotulo.pack(fill="x", pady=(4, 12))
        quebrar_linhas(rotulo, painel, 16)
        return rotulo

    def criar_opcoes(self, painel, questao: dict) -> None:
        if questao["tipo"] == "verdadeiro_falso":
            opcoes = [("V", True, "Verdadeiro"), ("F", False, "Falso")]
        else:
            opcoes = [(k, k, f"{k}. {v}") for k, v in questao["opcoes"].items()]
        self.opcoes = Opcoes(
            painel, self.fontes, opcoes, self.prova.resposta(questao["id"]),
            lambda valor: self.sessao.marcar(questao["id"], valor),
        )
        self.opcoes.pack(fill="x")

    def criar_texto_curto(self, painel, questao: dict) -> None:
        self.texto_curto = tkinter.StringVar(self, self.prova.resposta(questao["id"]) or "")
        self.texto_curto.trace_add(
            "write",
            lambda *_: self.sessao.digitar(questao["id"], self.texto_curto.get()),
        )
        campo = ctk.CTkEntry(
            painel, font=self.fontes.normal, height=42, fg_color=CARTAO,
            border_color=BORDA, text_color=TEXTO, textvariable=self.texto_curto,
        )
        campo.pack(fill="x")
        campo.bind("<Return>", lambda _: self.mudar(1))
        self.campo_curto = campo
        campo.focus_set()

    def criar_editor(self, painel, questao: dict) -> None:
        self.contador = ctk.CTkLabel(painel, text="", font=self.fontes.normal, text_color=SUAVE)
        self.contador.pack(side="bottom", anchor="w", pady=(8, 0))
        self.editor = ctk.CTkTextbox(
            painel, font=self.fontes.normal, fg_color=CARTAO, text_color=TEXTO,
            border_width=1, border_color=BORDA, corner_radius=10, wrap="word", undo=True,
        )
        self.editor._textbox.configure(padx=12, pady=10, spacing2=4, spacing3=4)
        self.editor.pack(fill="both", expand=True)
        self.editor.insert("1.0", self.prova.resposta(questao["id"]) or "")
        self.editor.edit_reset()  # Ctrl+Z não pode apagar o texto recuperado
        self.editor.edit_modified(False)
        self.editor.bind("<<Modified>>", lambda _: self.redacao_mudou())
        self.editor.focus_set()
        self.redacao_mudou()

    def redacao_mudou(self) -> None:
        """Vale para digitação, colar, recortar e desfazer."""
        texto = self.editor.get("1.0", "end-1c")
        self.sessao.digitar(self.sessao.questao["id"], texto)
        minimo = self.sessao.questao["min_palavras"]
        self.contador.configure(text=f"{contar_palavras(texto)} palavra(s), mínimo {minimo}")
        self.editor.edit_modified(False)

    def criar_fala(self, painel, questao: dict) -> None:
        if questao["tipo"] == "leitura_em_voz_alta":
            quadro = ctk.CTkFrame(
                painel, fg_color=CARTAO, border_width=1, border_color=BORDA, corner_radius=8
            )
            quadro.pack(fill="x", pady=(0, 12))
            texto = ctk.CTkLabel(
                quadro, text=questao["texto_esperado"], font=self.fontes.normal,
                text_color=TEXTO, justify="left", anchor="w",
            )
            texto.pack(fill="x", padx=16, pady=14)
            quebrar_linhas(texto, quadro, 40)
        self.gravar = botao(painel, "", self.apertar_gravar, self.fontes, "perigo")
        self.gravar.pack(anchor="w", pady=(0, 12))
        self.situacao_fala = self.rotulo(painel, "", self.fontes.negrito)
        self.mostrar_fala()

    def mostrar_fala(self) -> None:
        if self.gravar is None:
            return
        situacao = self.sessao.situacao_da_fala()
        self.gravar.configure(
            text=situacao.botao,
            state="normal" if situacao.pode_apertar else "disabled",
            fg_color=PERIGO if situacao.pode_apertar else BORDA,
        )
        self.situacao_fala.configure(text=situacao.texto)

    def mostrar_audio(self) -> None:
        texto = self.sessao.acompanhar_audio()
        if texto is None:
            self.faixa_audio.pack_forget()
            return
        self.faixa_audio.configure(text=texto)
        if not self.faixa_audio.winfo_manager():
            self.faixa_audio.pack(fill="x", pady=(10, 0), before=self.miolo)

    # --- fala ----------------------------------------------------------------

    def apertar_gravar(self) -> None:
        espera = self.sessao.apertar_gravar()
        if espera is not None:
            self.agendar(int(espera * 1000), self.comecar_gravacao)
        self.mostrar_fala()

    def comecar_gravacao(self) -> None:
        self.sessao.comecar_gravacao()
        self.mostrar_fala()

    # --- relógio e navegação ---------------------------------------------------

    def bater(self) -> None:
        """Um tique por segundo, enquanto a tela existir."""
        self.agendar(1000, self.bater)
        self.tique()

    def tique(self) -> None:
        if self.sessao.concluida:
            return
        if self.sessao.tique():
            self.trocar_de_secao("O tempo da seção acabou.")
            return
        self.mostrar_relogio()
        self.mostrar_audio()
        self.mostrar_fala()

    def trocar_de_secao(self, mensagem: str) -> None:
        if self.prova.terminada:
            self.concluir()
            return
        self.janela.avisar(mensagem, False)
        self.exercicio_na_tela = None
        self.mostrar_questao()
        self.mostrar_relogio()

    def concluir(self) -> None:
        final = self.sessao.finalizar()
        if final is None:
            self.janela.abrir(TelaInicial)
            return
        self.janela.esconder_aviso()  # o que ele dizia era sobre a seção anterior
        # O resultado já está gravado; só agora a API é chamada.
        self.janela.abrir(TelaResultado, *final, True)

    def mudar(self, passo: int) -> None:
        if self.sessao.mudar(passo):
            self.mostrar_questao()

    def pedir_encerramento(self) -> None:
        if self.sessao.concluida:
            return
        # O relógio continua durante a pergunta. Se a seção acabar enquanto ela
        # está aberta, a resposta não vale para a seção seguinte.
        secao = self.prova.dados["secao_atual"]
        confirmou = self.janela.perguntar(
            "Encerrar seção", self.sessao.pergunta_de_encerramento()
        )
        mesma_secao = self.prova.dados["secao_atual"] == secao
        if confirmou and mesma_secao and not self.sessao.concluida:
            self.sessao.encerrar_secao()
            self.trocar_de_secao("Seção encerrada. A próxima já começou.")

    def pode_fechar(self) -> bool:
        if self.sessao.concluida:
            return True
        if not self.janela.perguntar("Sair da prova", PERGUNTA_AO_SAIR):
            return False
        self.sessao.sair()
        return True

    def pedir_saida(self) -> None:
        # Se a prova acabou durante a pergunta, o resultado já está na tela.
        if self.pode_fechar() and self.janela.tela is self:
            self.janela.abrir(TelaInicial)

    def tecla(self, evento) -> None:
        if evento.keysym == "F5":
            self.apertar_gravar()
        elif evento.keysym == "F7":
            self.mudar(-1)
        elif evento.keysym == "F8":
            self.mudar(1)
        elif evento.keysym == "F9":
            self.pedir_encerramento()
        elif self.opcoes is not None and evento.char and not evento.state & 0x4:
            self.opcoes.tecla(evento.char)


class TelaResultado(Tela):
    """Nota, estatísticas e correção. Permite tentar a correção de novo."""

    def __init__(
        self, janela: "Janela", caminho: Path, resultado: dict, corrigir_ja: bool = False
    ):
        super().__init__(janela)
        self.caminho = caminho
        self.resultado = resultado

        barra = ctk.CTkFrame(self, fg_color="transparent")
        barra.pack(side="bottom", fill="x", pady=(12, 0))
        botao(
            barra, "Voltar ao início", lambda: janela.abrir(TelaInicial), self.fontes
        ).pack(side="right")
        self.corrigir = botao(barra, "Corrigir agora", self.pedir_correcao, self.fontes, "principal")
        self.situacao = ctk.CTkLabel(
            self, text="", font=self.fontes.negrito, text_color=AVISO, anchor="w", justify="left"
        )
        self.situacao.pack(fill="x", pady=(0, 10))
        quebrar_linhas(self.situacao, self, 10)
        self.leitura = Leitura(self, self.fontes)
        self.leitura.pack(fill="both", expand=True)
        self.mostrar_resultado()

        if caminho in janela.correcoes_em_curso:
            self.informar("Corrigindo com o Gemini...", False)
        elif self.pendente and corrigir_ja:
            self.pedir_correcao()
        elif self.pendente:
            self.informar("Há respostas à espera de correção.", True)

    @property
    def pendente(self) -> bool:
        return self.resultado["correcao"] == "pendente"

    def mostrar_resultado(self) -> None:
        partes = []
        for numero, linha in enumerate(descrever_resultado(self.resultado).split("\n")):
            cabecalho = linha.isupper() and not linha.startswith(("-", " "))
            estilo = "titulo" if numero == 0 else "negrito" if cabecalho else "normal"
            if linha.startswith("Nota"):
                estilo = "negrito"
            partes.append((linha + "\n", estilo))
        self.leitura.mostrar(partes)

    def informar(self, mensagem: str, pode_corrigir: bool) -> None:
        self.situacao.configure(text=mensagem)
        if pode_corrigir:
            self.corrigir.pack(side="left")
        else:
            self.corrigir.pack_forget()

    def pedir_correcao(self) -> None:
        if self.caminho in self.janela.correcoes_em_curso:
            return
        try:
            configuracao = carregar_configuracao(self.janela.pastas)
        except ErroGemini as erro:
            self.informar(f"Há respostas à espera de correção: {erro}", True)
            return
        self.informar("Corrigindo com o Gemini. Pode levar alguns minutos...", False)
        self.janela.corrigir(self.caminho, configuracao)

    def correcao_terminou(self, resultado: dict | None, problema: str) -> None:
        if resultado is not None:
            self.resultado = resultado
            self.mostrar_resultado()
        if problema:
            self.informar(f"A correção não terminou: {problema}", True)
        else:
            self.informar("Correção concluída. A nota é uma estimativa feita por IA.", False)


# --- janela ---------------------------------------------------------------------


class Janela(ctk.CTk):
    def __init__(
        self,
        pastas: Pastas | None = None,
        tocador: Tocador | None = None,
        gravador: Gravador | None = None,
        perguntar: Callable[[str, str], bool] | None = None,
    ):
        super().__init__(fg_color=FUNDO)
        self.pastas = pastas or Pastas()
        self.tocador = tocador or Tocador(self.pastas)
        self.gravador = gravador or Gravador()
        self.perguntar = perguntar or self.perguntar_na_tela
        self.preferencias = Preferencias(self.pastas)
        self.fontes = Fontes(self.preferencias.tamanho)
        self.fila: queue.Queue = queue.Queue()
        self.correcoes_em_curso: set[Path] = set()
        self.aba = self.nivel = None
        self.fim_do_aviso = None
        self.tela: Tela | None = None

        ctk.set_appearance_mode(self.preferencias.tema)
        self.title("Simulacra: simulados de idiomas")
        self.geometry("1180x700")
        self.minsize(860, 560)
        self.montar()
        self.bind("<Key>", lambda evento: self.tecla(evento))
        self.protocol("WM_DELETE_WINDOW", self.fechar)
        limpar_andamentos_finalizados(self.pastas)
        self.abrir(TelaInicial)
        self.leitor_da_fila = self.after(100, self.ler_fila)

    def montar(self) -> None:
        topo = ctk.CTkFrame(self, fg_color="transparent")
        topo.pack(fill="x", padx=20, pady=(12, 8))
        ctk.CTkLabel(
            topo, text="Simulacra", font=self.fontes.titulo, text_color=TEXTO
        ).pack(side="left")
        self.botao_tema = botao(topo, "", self.trocar_tema, self.fontes)
        self.botao_tema.pack(side="right")
        for texto, passo in (("A+", 1), ("A-", -1)):
            peca = botao(topo, texto, lambda p=passo: self.mudar_letra(p), self.fontes)
            peca.configure(width=48)
            peca.pack(side="right", padx=(0, 8))
        self.nomear_tema()

        self.faixa_de_aviso = ctk.CTkLabel(
            self, text="", font=self.fontes.negrito, corner_radius=8, justify="left", height=38
        )
        self.corpo = ctk.CTkFrame(self, fg_color="transparent")
        quebrar_linhas(self.faixa_de_aviso, self.corpo, 40)
        self.corpo.pack(fill="both", expand=True, padx=20, pady=(0, 16))

    # --- telas ---------------------------------------------------------------

    def abrir(self, classe: type[Tela], *argumentos) -> None:
        if self.tela is not None:
            self.tela.destroy()
        self.tela = classe(self, *argumentos)
        self.tela.pack(fill="both", expand=True)

    def tecla(self, evento) -> None:
        self.tela.tecla(evento)

    def fechar(self) -> None:
        if self.tela.pode_fechar():
            self.destroy()

    def destroy(self) -> None:
        self.after_cancel(self.leitor_da_fila)
        if self.fim_do_aviso:
            self.after_cancel(self.fim_do_aviso)
        super().destroy()

    def report_callback_exception(self, tipo, valor, rastro) -> None:
        """Sem terminal, um defeito numa ação precisa aparecer em algum lugar."""
        if tipo is not KeyboardInterrupt:
            registrar(self.pastas, valor)
            self.avisar(
                f"Erro inesperado ({tipo.__name__}). Os detalhes estão em erros.log.", True
            )

    # --- avisos ----------------------------------------------------------------

    def avisar(self, mensagem: str, grave: bool) -> None:
        self.faixa_de_aviso.configure(
            text=mensagem,
            fg_color=PERIGO if grave else MARCADO,
            text_color="#FFFFFF" if grave else TEXTO,
        )
        self.faixa_de_aviso.pack(fill="x", padx=20, pady=(0, 10), before=self.corpo)
        if self.fim_do_aviso:
            self.after_cancel(self.fim_do_aviso)
        self.fim_do_aviso = self.after(15000 if grave else 5000, self.esconder_aviso)

    def esconder_aviso(self) -> None:
        if self.fim_do_aviso:
            self.after_cancel(self.fim_do_aviso)
            self.fim_do_aviso = None
        self.faixa_de_aviso.pack_forget()

    def perguntar_na_tela(self, titulo: str, pergunta: str) -> bool:
        return messagebox.askyesno(
            titulo, pergunta, parent=self, icon="warning", default="no"
        )

    # --- aparência ---------------------------------------------------------------

    def mudar_letra(self, passo: int) -> None:
        tamanho = self.preferencias.tamanho + passo
        if TAMANHO_MINIMO <= tamanho <= TAMANHO_MAXIMO:
            self.preferencias.tamanho = tamanho
            self.fontes.mudar(tamanho)
            self.preferencias.salvar()

    def trocar_tema(self) -> None:
        escuro = self.preferencias.tema == "dark"
        self.preferencias.tema = "light" if escuro else "dark"
        ctk.set_appearance_mode(self.preferencias.tema)
        self.nomear_tema()
        self.preferencias.salvar()

    def nomear_tema(self) -> None:
        escuro = self.preferencias.tema == "dark"
        self.botao_tema.configure(text="Tema claro" if escuro else "Tema escuro")

    # --- trabalho em segundo plano -------------------------------------------------

    def em_segundo_plano(self, tela: Tela, trabalho: Callable, ao_terminar: Callable) -> None:
        """Roda `trabalho(informar)` sem travar a janela.

        `informar` e `ao_terminar` só têm efeito se a tela ainda estiver aberta.
        """

        def na_tela(funcao: Callable, valor) -> None:
            if self.tela is tela:
                funcao(valor)

        def rodar() -> None:
            def informar(mensagem: str) -> None:
                self.fila.put(lambda: na_tela(tela.informar, mensagem))

            retorno = trabalho(informar)
            self.fila.put(lambda: na_tela(ao_terminar, retorno))

        # daemon=True: fechar o programa não espera o trabalho terminar.
        threading.Thread(target=rodar, daemon=True).start()

    def corrigir(self, caminho: Path, configuracao) -> None:
        """A correção continua mesmo que a tela do resultado seja fechada."""
        self.correcoes_em_curso.add(caminho)

        def terminar(resultado: dict | None, problema: str) -> None:
            self.correcoes_em_curso.discard(caminho)
            if isinstance(self.tela, TelaResultado) and self.tela.caminho == caminho:
                self.tela.correcao_terminou(resultado, problema)

        def rodar() -> None:
            retorno = corrigir_com_mensagem(caminho, self.pastas, configuracao)
            self.fila.put(lambda: terminar(*retorno))

        threading.Thread(target=rodar, daemon=True).start()

    def ler_fila(self) -> None:
        self.leitor_da_fila = self.after(100, self.ler_fila)
        ainda_respondendo()
        while True:
            try:
                acao = self.fila.get_nowait()
            except queue.Empty:
                return
            acao()


def ja_esta_aberto() -> bool:
    """Duas janelas na mesma prova gravariam uma por cima da outra."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    # O Windows solta o nome sozinho quando o programa termina.
    kernel.CreateMutexW(None, False, "Simulacra-janela")
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def abrir(pastas: Pastas) -> None:
    if ja_esta_aberto():
        raiz = tkinter.Tk()
        raiz.withdraw()
        messagebox.showinfo("Simulacra", "O programa já está aberto.")
        raiz.destroy()
        return
    vigiar_quedas(pastas)
    try:
        Janela(pastas).mainloop()
    finally:
        parar_vigilancia()
