"""Andamento de uma prova: relógio, respostas e gravação em andamento/.

Este módulo não conhece a tela. Quem chama informa a hora atual ("agora"),
o que permite testar o relógio sem esperar.
"""

from datetime import datetime, timedelta, timezone

from app.arquivos import Pastas, gravar_json, ler_json
from app.catalogo import duracao_seg, questoes_da_secao


def agora_utc() -> datetime:
    return datetime.now(timezone.utc)


def caminho_do_andamento(simulado_id: str, pastas: Pastas):
    return pastas.andamento / f"{simulado_id}.json"


class Prova:
    def __init__(self, simulado: dict, dados: dict, pastas: Pastas):
        self.simulado = simulado
        self.dados = dados
        self.pastas = pastas

    # --- abrir e salvar --------------------------------------------------

    @classmethod
    def abrir(cls, simulado: dict, pastas: Pastas, agora: datetime) -> "Prova":
        """Retoma a prova em andamento ou começa uma nova."""
        caminho = caminho_do_andamento(simulado["id"], pastas)
        if caminho.exists():
            dados = ler_json(caminho)
            ids = [secao["id"] for secao in simulado["sections"]]
            if dados["simulado_id"] != simulado["id"] or list(dados["secoes"]) != ids:
                raise ValueError("o simulado mudou depois que esta prova começou")
            prova = cls(simulado, dados, pastas)
            prova.atualizar(agora)
        else:
            dados = {
                "simulado_id": simulado["id"],
                "inicio": agora.isoformat(),
                "fim": None,
                "secao_atual": None,
                "secoes": {
                    secao["id"]: {
                        "estado": "nao_iniciada",
                        "inicio": None,
                        "termino_previsto": None,
                        "fim": None,
                        "motivo": None,
                    }
                    for secao in simulado["sections"]
                },
                "respostas": {},
                "tempo_por_questao_seg": {},
                "audios": {},
            }
            prova = cls(simulado, dados, pastas)
            prova._iniciar_proxima_secao(agora)
        prova.salvar()
        return prova

    def salvar(self) -> None:
        gravar_json(caminho_do_andamento(self.simulado["id"], self.pastas), self.dados)

    # --- seções e relógio --------------------------------------------------

    @property
    def terminada(self) -> bool:
        return self.dados["fim"] is not None

    @property
    def secao_atual(self) -> dict | None:
        for secao in self.simulado["sections"]:
            if secao["id"] == self.dados["secao_atual"]:
                return secao
        return None

    def _iniciar_proxima_secao(self, inicio: datetime) -> None:
        """Abre a próxima seção. Sem mais seções, a prova termina."""
        for secao in self.simulado["sections"]:
            situacao = self.dados["secoes"][secao["id"]]
            if situacao["estado"] != "nao_iniciada":
                continue
            termino = inicio + timedelta(seconds=duracao_seg(secao))
            situacao["estado"] = "em_curso"
            situacao["inicio"] = inicio.isoformat()
            situacao["termino_previsto"] = termino.isoformat()
            self.dados["secao_atual"] = secao["id"]
            return
        self.dados["secao_atual"] = None
        self.dados["fim"] = inicio.isoformat()

    def _termino_previsto(self) -> datetime:
        situacao = self.dados["secoes"][self.dados["secao_atual"]]
        return datetime.fromisoformat(situacao["termino_previsto"])

    def segundos_restantes(self, agora: datetime) -> float:
        if self.terminada:
            return 0
        return max(0, (self._termino_previsto() - agora).total_seconds())

    def _encerrar(self, fim: datetime, motivo: str) -> None:
        situacao = self.dados["secoes"][self.dados["secao_atual"]]
        situacao["estado"] = "encerrada"
        situacao["fim"] = fim.isoformat()
        situacao["motivo"] = motivo
        self._iniciar_proxima_secao(fim)

    def atualizar(self, agora: datetime) -> bool:
        """Encerra as seções cujo tempo acabou. Devolve True se algo mudou.

        A seção seguinte começa no instante em que a anterior acabou, mesmo com
        o programa fechado: a prova não tem pausa.
        """
        mudou = False
        while not self.terminada and self._termino_previsto() <= agora:
            self._encerrar(self._termino_previsto(), "tempo_esgotado")
            mudou = True
        if mudou:
            self.salvar()
        return mudou

    def encerrar_secao(self, agora: datetime) -> None:
        """A candidata decidiu encerrar a seção antes do tempo."""
        if self.atualizar(agora) or self.terminada:
            return
        self._encerrar(agora, "encerrada_pela_candidata")
        self.salvar()

    # --- escuta ---------------------------------------------------------------

    def segundos_do_audio(self, exercicio_id: str, agora: datetime) -> float:
        """Tempo desde que o exercício de escuta começou.

        A primeira chamada marca o início e grava. Como vale o horário de início,
        fechar e reabrir o programa não dá direito a ouvir de novo.
        """
        inicios = self.dados.setdefault("audios", {})
        if exercicio_id not in inicios:
            inicios[exercicio_id] = agora.isoformat()
            self.salvar()
        inicio = datetime.fromisoformat(inicios[exercicio_id])
        return max(0, (agora - inicio).total_seconds())

    # --- fala -----------------------------------------------------------------

    def segundos_de_preparo(self, agora: datetime) -> float:
        """Quanto falta do preparo. Antes disso, a fala não pode ser gravada."""
        inicio = self.dados["secoes"][self.dados["secao_atual"]]["inicio"]
        passados = (agora - datetime.fromisoformat(inicio)).total_seconds()
        return max(0, self.secao_atual["preparo_min"] * 60 - passados)

    def registrar_gravacao(self, questao_id: str, arquivo: str, duracao: float) -> None:
        """Guarda a gravação como resposta.

        Não confere o relógio: a gravação que é interrompida pelo fim do tempo
        foi feita dentro dele e tem de valer.
        """
        self.dados["respostas"][questao_id] = {
            "arquivo": arquivo,
            "duracao_seg": round(duracao, 1),
        }
        self.salvar()

    # --- respostas -----------------------------------------------------------

    def questoes_da_secao(self) -> list[tuple[dict, dict]]:
        return questoes_da_secao(self.secao_atual) if self.secao_atual else []

    def resposta(self, questao_id: str):
        return self.dados["respostas"].get(questao_id)

    def responder(self, questao_id: str, valor, agora: datetime) -> bool:
        """Guarda a resposta na memória. Recusa se a seção já acabou."""
        if self.terminada or self._termino_previsto() <= agora:
            return False
        if questao_id not in {questao["id"] for _, questao in self.questoes_da_secao()}:
            return False
        if isinstance(valor, str) and not valor.strip():
            self.dados["respostas"].pop(questao_id, None)
        else:
            self.dados["respostas"][questao_id] = valor
        return True

    def somar_tempo(self, questao_id: str, segundos: float) -> None:
        tempos = self.dados["tempo_por_questao_seg"]
        tempos[questao_id] = round(tempos.get(questao_id, 0) + segundos, 1)
