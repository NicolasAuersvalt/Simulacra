"""Ponto de entrada: python -m app [validar | corrigir | microfone]"""

import argparse
import sys

from app.arquivos import Pastas
from app.correcao_ia import comando_corrigir
from app.gravacao import comando_microfone
from app.validador import validar_arquivo


def comando_validar(pastas: Pastas) -> int:
    caminhos = sorted(pastas.simulados.glob("*.json"))
    if not caminhos:
        print(f"Nenhum simulado encontrado em {pastas.simulados}")
        return 0
    com_erro = 0
    for caminho in caminhos:
        _, erros = validar_arquivo(caminho)
        if not erros:
            print(f"OK    {caminho.name}")
            continue
        com_erro += 1
        print(f"ERRO  {caminho.name}")
        for erro in erros:
            print(f"      - {erro}")
    print(f"\n{len(caminhos) - com_erro} válido(s), {com_erro} com erro.")
    return 1 if com_erro else 0


def main() -> int:
    leitor = argparse.ArgumentParser(prog="python -m app", description="Simulados de idiomas")
    leitor.add_argument(
        "comando",
        nargs="?",
        choices=["validar", "corrigir", "microfone"],
        help="validar: confere os simulados; corrigir: refaz correções pendentes; "
        "microfone: testa a gravação. Sem comando, abre o programa.",
    )
    comando = leitor.parse_args().comando
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    pastas = Pastas()
    if comando == "validar":
        return comando_validar(pastas)
    if comando == "corrigir":
        return comando_corrigir(pastas)
    if comando == "microfone":
        return comando_microfone(pastas)

    from app.interface import Aplicativo

    Aplicativo(pastas).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
