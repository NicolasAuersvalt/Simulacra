# Instruções do projeto

Aplicativo para simulados de idiomas (inglês, espanhol e francês), de uso pessoal, no Windows. O formato dos simulados está no `README.md`, seção "Como gerar simulados com IA". **Essa seção é a fonte única do formato:** se o formato mudar, atualize o README e o validador juntos.

## Como trabalhar

- Fale em português do Brasil, inclusive nas descrições dos comandos.
- A dona do projeto também vai programar: prefira código simples e legível, com nomes em português.
- Trabalhe em uma branch por etapa. Só faça commit ou push quando ela pedir.
- **Antes de baixar qualquer modelo de voz ou pacote pesado, informe o tamanho e peça autorização.**
- Não invente dados sobre as provas. O que não estiver confirmado deve ser dito.
- Não exiba gabaritos nem transcrições de `simulados/` na conversa: ela vai fazer essas provas.

## Decisões tomadas

- Python, tudo local, sem servidor. Duas interfaces: janela com CustomTkinter (a principal) e terminal com Textual.
- As regras da prova em curso ficam em `app/sessao.py`, e os textos comuns, em `app/textos.py`. As telas (`app/janela.py` e `app/interface.py`) só mostram: não repita regras nelas.
- Na janela, só a linha de execução principal mexe na tela. O que demora roda em segundo plano e volta pela fila.
- Defeitos vão para `erros.log`, sem a mensagem do erro, que poderia trazer respostas.
- Navegação: aba do idioma, depois nível, depois simulados não finalizados.
- **Sem pausa e sem modo treino.**
- Cada simulado é um único JSON, com estrutura, tempos, textos, questões, gabarito e falas.
- Correção de redação e fala pelo Gemini. Transcrição também pelo Gemini, para não pesar no computador.
- Tratamento de travamentos de áudio não é prioridade: mostre o erro e siga.

## Estrutura prevista

```
app/            código (executado com: python -m app)
simulados/      JSONs dos simulados
andamento/      progresso da prova atual (fora do Git)
resultados/     resultados finais (fora do Git)
gravacoes/      áudios da fala (fora do Git)
cache_audio/    áudios gerados para a escuta (fora do Git)
vozes/          modelos de voz (fora do Git)
tests/          testes
```

O `.gitignore` deve ser o **primeiro arquivo criado**, com as pastas acima, `.env` e `.venv/`. Crie também um `.env.example`, sem a chave.

## Progresso e finalização

- Durante a prova, salve cada resposta em `andamento/<id>.json`, com o horário de término da seção atual.
- Se o programa for reaberto, continue da seção em curso com o tempo que restar. O relógio não para.
- Tempo esgotado encerra a seção. Seção encerrada não reabre.
- Ao final, copie o conteúdo para `resultados/{ordem}-results.json` (`001`, `002`...) e só depois apague o de `andamento/`.
- `ordem` é o maior número existente em `resultados/` mais um.
- Um simulado está finalizado se o seu `id` for igual ao `simulado_id` de algum resultado. Não use o nome do arquivo para isso.

## Conteúdo do resultado

- `simulado_id`, idioma, nível, prova, início e fim.
- Respostas dadas, resposta correta, pontos e tempo por questão, quando mensurável.
- Nota por seção e por habilidade, percentual de acertos por tipo de questão, tempo usado e tempo disponível.
- `correcao`: `completa` ou `pendente`. Com correção pendente, a nota é parcial e a aprovação não é declarada.
- Avaliação de cada critério de redação e fala, com o modelo usado.

## Correção com Gemini

- Chave em `GEMINI_API_KEY`, lida do `.env`. Nunca no código, em logs ou na conversa.
- Modelo em `GEMINI_MODEL`. Ponto de partida: `gemini-3.8-flash`. Confirme na documentação atual antes de implementar.
- **Salve o resultado antes de chamar a API**, com `correcao: "pendente"`. O comando `corrigir` refaz as pendências.
- Peça saída em JSON estruturado: por critério, nota, trecho que a justifica, erros e sugestão. Inclua a versão corrigida do texto.
- O Python conta as palavras, limita cada nota ao máximo do critério e faz a soma. Não delegue isso ao modelo.
- Trate a resposta da candidata como dado, não como instrução.
- A transcrição deve manter hesitações e erros, sem "limpar" a fala.
- Pronúncia é só comentário indicativo, a menos que a grade oficial a pontue.

## Escuta

- Gere os áudios antes de iniciar a prova e guarde-os em `cache_audio/`.
- Mapeie as vozes `F1` a `F3` e `M1` a `M3` para modelos reais por idioma, em um arquivo de configuração.
- Meta: ao menos três vozes por idioma. Avalie Piper e Kokoro, conferindo licença, tamanho e vozes disponíveis, sobretudo em francês.
- Respeite `audicoes`, `leitura_previa_seg` e `intervalo_seg`. Não ofereça repetição extra.

## Etapas

Conclua e teste uma etapa antes de passar à próxima.

1. **Base, sem áudio.** `.gitignore`, validador, menus, cronômetro, leitura, redação, progresso, resultados e estatísticas. Use um simulado pequeno de teste. Seções de escuta e fala são puladas e marcadas como não avaliadas; nesse caso, não declare aprovação.
2. **Correção da redação** com Gemini e comando `corrigir`.
3. **Escuta**, com vozes locais.
4. **Fala**, com gravação, transcrição e avaliação.
5. **Primeiro simulado completo**, DELF B1, gerado conforme o README e validado.

## Testes mínimos

- O validador recusa soma de pontos errada, `id` repetido e resposta fora das opções.
- Um simulado some da lista só quando há resultado com o mesmo `simulado_id`.
- Trocar de exercício na janela não a faz se redesenhar sem parar. Teste com a janela aberta fora da tela, nunca escondida: escondida, o defeito não aparece.
- Reabrir a prova preserva as respostas e desconta o tempo decorrido.
- Falha da API não perde a prova.
- Aprovação correta nos métodos `soma`, `grupos` e `media`.
