"""Usa o programa como uma pessoa usaria, com teclado e cliques simulados."""

from datetime import timedelta

from textual.widgets import Input, OptionList, RadioButton, RadioSet, Static, TextArea

import app.interface as interface
from app.arquivos import gravar_json, ler_json
from app.interface import (
    Aplicativo,
    TelaConfirmacao,
    TelaInicial,
    TelaInstrucoes,
    TelaProva,
    TelaResultado,
    TelaSimulados,
)
from app.prova import agora_utc, caminho_do_andamento


async def abrir_prova(piloto):
    """Aba do idioma > nível > simulado > começar."""
    aplicativo = piloto.app
    await piloto.pause()
    assert isinstance(aplicativo.screen, TelaInicial)
    aplicativo.screen.query_one("#niveis-English", OptionList).focus()
    await piloto.press("down", "enter")
    await piloto.pause()
    assert isinstance(aplicativo.screen, TelaSimulados)
    await piloto.press("down", "enter")
    await piloto.pause()
    assert isinstance(aplicativo.screen, TelaInstrucoes)
    await piloto.click("#comecar")
    await piloto.pause()


async def test_prova_inteira_com_fechamento_no_meio(simulado, pastas):
    andamento = caminho_do_andamento(simulado["id"], pastas)

    async with Aplicativo(pastas).run_test(size=(110, 35)) as piloto:
        await abrir_prova(piloto)
        tela = piloto.app.screen
        assert isinstance(tela, TelaProva)
        await piloto.press("down", "enter")  # segunda opção
        await piloto.pause()
        assert ler_json(andamento)["respostas"] == {"q1": "B"}
        await piloto.press("f8", "down", "enter")
        await piloto.press("f8")
        await piloto.pause()
        await piloto.press(*"l'été")
        await piloto.press("ctrl+q")
    termino = ler_json(andamento)["secoes"]["leitura"]["termino_previsto"]
    assert ler_json(andamento)["respostas"] == {"q1": "B", "q2": False, "q3": "l'été"}

    async with Aplicativo(pastas).run_test(size=(110, 35)) as piloto:
        await abrir_prova(piloto)
        tela = piloto.app.screen
        assert tela.prova.dados["secoes"]["leitura"]["termino_previsto"] == termino
        assert tela.query_one(RadioSet).pressed_button.valor == "B"
        await piloto.press("f8", "f8")
        await piloto.pause()
        assert tela.query_one(Input).value == "l'été"

        await piloto.press("f9")
        await piloto.pause()
        assert isinstance(piloto.app.screen, TelaConfirmacao)
        await piloto.click("#confirmar")
        await piloto.pause()
        assert tela.prova.secao_atual["id"] == "escrita"
        await piloto.press(*"um dois")
        await piloto.pause()
        assert tela.query_one(TextArea).text == "um dois"
        assert "2 palavra(s)" in str(tela.query_one("#contador", Static).render())
        await piloto.press("f9")
        await piloto.pause()
        await piloto.click("#confirmar")
        await piloto.pause()
        assert isinstance(piloto.app.screen, TelaResultado)
        texto = str(piloto.app.screen.query_one("#resultado", Static).render())
        assert "Nota parcial: 10 de 20" in texto
        assert "correção pendente" in texto

        # De volta ao início, o simulado saiu da lista.
        await piloto.press("escape")
        await piloto.pause()
        assert piloto.app.screen.query_one(OptionList).get_option_at_index(0).disabled

    assert not andamento.exists()
    resultado = ler_json(pastas.resultados / "001-results.json")
    assert resultado["simulado_id"] == simulado["id"]
    assert resultado["correcao"] == "pendente"


async def test_tempo_esgotado_troca_a_secao_e_fecha_a_confirmacao(pastas, monkeypatch):
    async with Aplicativo(pastas).run_test(size=(110, 35)) as piloto:
        await abrir_prova(piloto)
        tela = piloto.app.screen
        await piloto.press("f9")
        await piloto.pause()
        assert isinstance(piloto.app.screen, TelaConfirmacao)

        monkeypatch.setattr(
            interface, "agora_utc", lambda: agora_utc() + timedelta(minutes=10)
        )
        await tela.tique()
        await piloto.pause()
        assert piloto.app.screen is tela
        assert tela.prova.secao_atual["id"] == "escrita"

        monkeypatch.setattr(
            interface, "agora_utc", lambda: agora_utc() + timedelta(minutes=31)
        )
        await tela.tique()
        await piloto.pause()
        assert isinstance(piloto.app.screen, TelaResultado)
    assert (pastas.resultados / "001-results.json").exists()


async def test_opcao_longa_aparece_inteira(simulado, pastas):
    longa = "palavra " * 20 + "fim"
    questao = simulado["sections"][0]["exercicios"][0]["questoes"][0]
    questao["opcoes"]["A"] = longa
    gravar_json(pastas.simulados / f"{simulado['id']}.json", simulado)
    async with Aplicativo(pastas).run_test(size=(80, 30)) as piloto:
        await abrir_prova(piloto)
        botao = piloto.app.screen.query(RadioButton).first()
        linhas = [botao.render_line(y).text for y in range(botao.size.height)]
        assert " ".join(" ".join(linhas).split()).count("palavra") == 20
        assert "fim" in linhas[-1]


async def test_andamento_estragado_avisa_e_nao_apaga(simulado, pastas):
    andamento = caminho_do_andamento(simulado["id"], pastas)
    andamento.parent.mkdir()
    andamento.write_text("{estragado", encoding="utf-8")
    async with Aplicativo(pastas).run_test(size=(110, 35)) as piloto:
        await abrir_prova(piloto)
        assert isinstance(piloto.app.screen, TelaInstrucoes)
    assert andamento.read_text(encoding="utf-8") == "{estragado"


async def test_arquivo_invalido_aparece_como_aviso(pastas):
    (pastas.simulados / "ruim-b1-001.json").write_text("{", encoding="utf-8")
    async with Aplicativo(pastas).run_test(size=(110, 35)) as piloto:
        await piloto.pause()
        aviso = str(piloto.app.screen.query_one("#aviso-erros", Static).render())
        assert "1 arquivo(s)" in aviso
