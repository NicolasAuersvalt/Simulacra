"""Textos mostrados ao usuário, comuns à janela e ao terminal."""

import math

from app.audio import tempo_total
from app.catalogo import duracao_seg, questoes_da_secao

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


NOMES_DAS_HABILIDADES = {
    "leitura": "Leitura",
    "gramatica": "Gramática",
    "escrita": "Escrita",
    "escuta": "Escuta",
    "fala": "Fala",
}

PERGUNTA_AO_SAIR = (
    "Sair da prova? As respostas ficam salvas, mas o relógio continua correndo."
)


def formatar_tempo(segundos: float | None) -> str:
    if segundos is None:
        return "-"
    minutos, segundos = divmod(math.ceil(segundos), 60)
    horas, minutos = divmod(minutos, 60)
    if horas:
        return f"{horas}:{minutos:02d}:{segundos:02d}"
    return f"{minutos:02d}:{segundos:02d}"


def instrucoes_da_prova(simulado: dict, como_testar_microfone: str) -> list[str]:
    """Resumo mostrado antes de o relógio começar, uma linha por item."""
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
    if tem_fala(simulado):
        linhas += [
            "",
            "Esta prova tem fala. Cada resposta é gravada uma única vez e enviada ao "
            f"Gemini para ser corrigida. {como_testar_microfone}",
        ]
    if simulado["avisos"]:
        linhas += ["", "Avisos sobre o formato:"]
        linhas += [f"- {aviso}" for aviso in simulado["avisos"]]
    return linhas


def tem_fala(simulado: dict) -> bool:
    return any(
        questao["tipo"] in TIPOS_DE_FALA
        for secao in simulado["sections"]
        for _, questao in questoes_da_secao(secao)
    )


def secoes_com_audio_longo(simulado: dict, audios: dict) -> list[str]:
    """Avisos das seções em que os áudios não cabem no tempo."""
    avisos = []
    for secao in simulado["sections"]:
        total = sum(
            tempo_total(e["audio"], audios[e["id"]].duracao_seg)
            for e in secao["exercicios"]
            if e["id"] in audios
        )
        if total > duracao_seg(secao):
            avisos.append(f"Os áudios de {secao['titulo']} não cabem no tempo da seção.")
    return avisos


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
        linhas.append(f"- {NOMES_DAS_HABILIDADES.get(nome, nome)}: {descrever_nota(soma)}")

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
