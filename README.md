# Simulados de Idiomas

Aplicativo para Windows, em Python, para fazer simulados de provas de proficiência em inglês, espanhol e francês (Cambridge, DELE, DELF e outras), com tempo e ordem próximos aos do exame real.

> **Situação:** as cinco etapas do `CLAUDE.md` estão implementadas, e há uma interface gráfica. O primeiro simulado completo é o `delf-b1-001`.

## Como funciona

1. Cada simulado é um arquivo JSON na pasta `simulados/`.
2. O programa mostra uma aba por idioma. Você escolhe o nível e vê os simulados ainda não finalizados.
3. A prova segue a ordem e o tempo definidos no JSON. **Não há pausa.**
4. As respostas são salvas durante a prova em `andamento/`.
5. Ao final, o conteúdo é copiado para `resultados/`, com nota e estatísticas.

Um simulado está finalizado quando o seu `id` aparece no campo `simulado_id` de algum arquivo em `resultados/`. Para refazê-lo, mova o resultado para fora dessa pasta.

## Instalação (Windows, PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Para a escuta, baixe as vozes (cerca de 710 MB) para a pasta `vozes/`, que não vai para o Git:

```powershell
.\.venv\Scripts\python.exe -m piper_tts.download_voices --data-dir vozes fr_FR-siwis-medium fr_FR-upmc-medium fr_FR-gilles-medium en_GB-cori-medium en_GB-alba-medium en_GB-northern_english_male-medium en_US-john-medium es_ES-sharvard-medium es_ES-davefx-medium es_AR-daniela-high
```

O arquivo `vozes.json` diz qual voz real corresponde a `F1`, `M1` e às demais em cada idioma.

Para a correção de redação e fala, crie na raiz do projeto um arquivo `.env`:

```
GEMINI_API_KEY=sua_chave_aqui
```

O `.env` não vai para o Git. No plano gratuito do Gemini, o Google pode usar o conteúdo enviado para melhorar seus produtos: não inclua dados pessoais nem sigilosos nas respostas.

## Uso

```powershell
.\.venv\Scripts\python.exe -m app janela      # abre a janela do programa
.\.venv\Scripts\python.exe -m app             # abre a versão de terminal
.\.venv\Scripts\python.exe -m app validar     # confere os JSONs de simulados/
.\.venv\Scripts\python.exe -m app corrigir    # refaz correções pendentes
.\.venv\Scripts\python.exe -m app microfone   # grava 5 segundos e toca de volta
```

### Janela

Para abrir com dois cliques, sem terminal, crie uma vez o atalho **Simulacra** na Área de Trabalho. Rode na pasta do projeto:

```powershell
$atalho = (New-Object -ComObject WScript.Shell).CreateShortcut("$([Environment]::GetFolderPath('Desktop'))\Simulacra.lnk")
$atalho.TargetPath = "$pwd\.venv\Scripts\pythonw.exe"
$atalho.Arguments = "-m app janela"
$atalho.WorkingDirectory = "$pwd"
$atalho.Save()
```

- **A-**, **A+** e o botão de tema mudam a letra e as cores. A escolha fica em `preferencias.json`, fora do Git.
- Nas questões objetivas, clique na alternativa ou aperte a letra dela (`V` ou `F` em verdadeiro ou falso).
- `F7` e `F8` mudam de questão, `F9` encerra a seção e `F5` grava a fala.
- A janela e o terminal usam as mesmas provas e resultados. Não abra a mesma prova nos dois ao mesmo tempo.

### Se algo der errado

O programa mostra uma mensagem e registra o defeito em `erros.log`, na pasta do projeto e fora do Git. O arquivo guarda só a hora, o tipo do erro e as linhas do código, sem respostas nem gabarito.

## Escuta

Os áudios são gerados no próprio computador antes de a prova começar e ficam guardados em `cache_audio/`. Durante a prova, o áudio toca sozinho quando o exercício aparece, com a leitura prévia, o intervalo e o número de audições do JSON. Não há repetição extra, e o tempo da seção continua correndo.

As vozes são do projeto [Piper](https://github.com/OHF-Voice/piper1-gpl) (GPL-3.0). Há quatro por idioma; `F3` e `M3` repetem `F1` e `M1`.

| Voz | Origem da gravação | Licença |
|---|---|---|
| fr_FR siwis | [SIWIS, Universidade de Edimburgo](https://datashare.ed.ac.uk/handle/10283/2353) | CC BY 4.0 |
| fr_FR upmc | [Jessica](https://github.com/marytts/upmc-jessica-data) e [Pierre](https://github.com/marytts/upmc-pierre-data), MaryTTS | CC BY-SA 4.0 |
| fr_FR gilles | [CSS10, LibriVox](https://www.kaggle.com/datasets/bryanpark/french-single-speaker-speech-dataset) | CC0 |
| en_GB cori | [Hi-Fi TTS, NVIDIA](https://www.openslr.org/109/) | CC BY 4.0 |
| en_GB alba | [Universidade de Edimburgo](https://datashare.ed.ac.uk/handle/10283/3270) | CC BY 4.0 |
| en_GB northern_english_male | [OpenSLR 83](http://www.openslr.org/83/) | CC BY-SA 4.0 |
| en_US john | [LibriVox](https://librivox.org) | Domínio público |
| es_ES sharvard | [Universidade de Edimburgo](https://datashare.ed.ac.uk/handle/10283/574) | CC BY 3.0 |
| es_ES davefx | [OHF-Voice](https://github.com/OHF-Voice/voice-datasets) | CC0 |
| es_AR daniela | [OpenSLR 61](https://www.openslr.org/61/) | CC BY-SA 4.0 |

## Fala

Cada resposta é gravada uma única vez. Na fala livre, o examinador fala primeiro e a gravação começa em seguida; ela para com F5, no limite da questão ou no fim da seção. Se a seção tiver preparo, a gravação só é liberada depois dele.

As gravações ficam em `gravacoes/`, fora do Git, e são **enviadas ao Gemini** ao terminar a prova: uma vez para transcrever e, na fala livre, outra para avaliar, junto com a proposta e os critérios. O aviso sobre o plano gratuito, acima, vale também para a sua voz. O programa não apaga as gravações; apague-as quando não precisar mais delas.

A leitura em voz alta é pontuada pela proporção de palavras do texto reconhecidas na transcrição. Hesitações a mais não descontam.

## Sobre a nota

A nota das questões objetivas é exata em relação ao gabarito do JSON. A de redação e fala é uma **estimativa feita por IA**, sem valor oficial. Enquanto houver correção pendente, o resultado aparece como parcial.

---

# Como gerar simulados com IA

Esta parte foi escrita para ser entregue a uma IA. Envie a ela **esta seção inteira** e o pedido abaixo, preenchido.

## Pedido pronto para copiar

```text
Gere um simulado completo seguindo rigorosamente a especificação em anexo.

Idioma: French
Prova: DELF
Nível: B1
Número do simulado: 001
Temas a evitar (já usados): nenhum

Antes de escrever, confira o formato atual da prova no site oficial. Se não
conseguir consultar, avise antes do JSON quais dados não foram confirmados.
Faça a revisão final da especificação. Entregue um único JSON válido.
```

Salve o arquivo como `simulados/<id>.json` (por exemplo, `simulados/delf-b1-001.json`) e rode o comando `validar`. Evite ler o arquivo: ele contém o gabarito.

## Regras para a IA

1. **Conteúdo original.** Não copie nem adapte textos, áudios ou questões de provas oficiais, livros ou sites. Reproduza o formato, nunca o conteúdo.
2. **Formato fiel.** Respeite a ordem das provas, o tempo, a quantidade de exercícios, a extensão dos textos e os tipos de questão do exame e do nível.
3. **Nível correto.** Vocabulário, gramática e complexidade devem corresponder ao nível do Quadro Europeu (CEFR).
4. **Língua.** Textos, enunciados e opções ficam no idioma da prova. As chaves do JSON ficam como nesta especificação. `justificativa` e `descricao` ficam em português do Brasil.
5. **Uma única resposta correta** nas questões objetivas, demonstrável pelo texto ou pelo áudio. Os distratores devem ser plausíveis e claramente errados.
6. **Gabarito distribuído.** Varie a posição da resposta certa, sem padrão. A opção correta não deve ser sempre a mais longa.
7. **Sem pistas.** Enunciados e títulos não podem revelar a resposta nem o conteúdo do áudio.
8. **Áudio para ser falado.** Escreva como fala natural, sem indicações de cena, abreviações ou símbolos que a voz sintética leria mal.
9. **Sem invenção silenciosa.** Se um dado do formato oficial não foi confirmado, registre-o em `avisos`.

## Referência de formatos

Dados consultados em dezembro de 2026. Confirme no site oficial antes de gerar.

| Prova | Ordem e duração | Aprovação |
|---|---|---|
| DELF B1 | Oral 25 min; leitura 45 min; escrita 45 min (160 palavras ou mais); fala 15 min, com 10 de preparo e 3 partes | 50/100, com ao menos 5/25 em cada prova |
| DELF B2 | Oral 30 min; leitura 60 min; escrita 60 min (250 palavras ou mais); fala 20 min, com 30 de preparo | 50/100, com ao menos 5/25 em cada prova |
| Cambridge B2 First | Reading and Use of English 75 min (7 partes, 52 questões); Writing 80 min (2 textos); Listening cerca de 40 min (4 partes, 30 questões); Speaking 14 min (4 partes) | Média de cinco notas: Reading, Use of English, Writing, Listening e Speaking |
| DELE B2 | **A confirmar** no guia do Instituto Cervantes | 60/100, com 30 em cada grupo de provas |

- No DELF B1 circulam oficialmente **dois modelos** das provas de compreensão, com número de exercícios diferente. Escolha um e informe-o em `format`.
- Para qualquer prova fora da tabela, consulte a fonte oficial.

## Estrutura do JSON

```json
{
  "schema_version": 1,
  "id": "delf-b1-001",
  "language": "French",
  "level": "B1",
  "exam": "DELF",
  "format": "identificação do modelo da prova",
  "descricao": "Simulado 001: temas de trabalho, viagem e meio ambiente",
  "avisos": [],
  "aprovacao": {
    "metodo": "soma",
    "minimo_total": 50,
    "minimo_por_secao": 5
  },
  "sections": []
}
```

| Campo | Regra |
|---|---|
| `id` | `prova-nivel-numero`, em minúsculas, sem acentos ou espaços. Único no projeto e igual ao nome do arquivo |
| `language` | `English`, `Spanish` ou `French` |
| `aprovacao.metodo` | `soma`, `grupos` ou `media` |

**Métodos de aprovação**

- `soma` (DELF): use `minimo_total` e `minimo_por_secao`.
- `grupos` (DELE): use `minimo_total` e `grupos`, no formato `[{"secoes": ["leitura", "escrita"], "minimo": 30}]`.
- `media` (Cambridge): média dos percentuais por `habilidade`. Use `"minimo_total": null`, pois a conversão oficial varia entre edições. O programa mostra o percentual, sem declarar aprovação.

### Seção

As seções aparecem na ordem do exame.

```json
{
  "id": "oral",
  "titulo": "Compréhension de l'oral",
  "duracao_min": 25,
  "preparo_min": 0,
  "pontuacao_maxima": 25,
  "exercicios": []
}
```

### Exercício

`audio` e `textos` são opcionais. `habilidade` deve ser `leitura`, `gramatica`, `escrita`, `escuta` ou `fala`.

```json
{
  "id": "oral-1",
  "titulo": "Exercice 1",
  "habilidade": "escuta",
  "instrucoes": "Vous allez écouter un document deux fois. Lisez d'abord les questions.",
  "audio": {
    "audicoes": 2,
    "leitura_previa_seg": 30,
    "intervalo_seg": 30,
    "falas": [
      {"personagem": "Claire", "voz": "F1", "sotaque": "fr-FR", "texto": "Salut Marc, tu as trouvé un appartement ?"},
      {"personagem": "Marc", "voz": "M1", "sotaque": "fr-FR", "texto": "Oui, mais il est assez loin de mon travail."}
    ]
  },
  "textos": [],
  "questoes": []
}
```

- `voz`: `F1`, `F2`, `F3` (femininas) ou `M1`, `M2`, `M3` (masculinas). Mantenha a mesma voz para cada personagem e varie entre os exercícios.
- `leitura_previa_seg` é o tempo antes da primeira audição; `intervalo_seg`, entre uma audição e a seguinte. Tudo isso, somado às audições, precisa caber em `duracao_min`, com sobra para responder.
- `sotaque` é só informativo por enquanto: a voz real vem de `voz`.
- `textos`: lista no formato `{"id": "t1", "titulo": "...", "corpo": "..."}`. Use `\n\n` para separar parágrafos.
- A transcrição do áudio fica só em `falas`. O programa não a mostra durante a prova.

### Questões

Todas têm `id` (único no simulado), `tipo`, `enunciado` e `pontos`.

**Múltipla escolha.** Serve também para associação e texto lacunado, repetindo as opções em cada questão.

```json
{
  "id": "q1",
  "tipo": "multipla_escolha",
  "enunciado": "Que pense Marc de son appartement ?",
  "opcoes": {"A": "Il est trop cher.", "B": "Il est mal situé.", "C": "Il est trop petit."},
  "resposta": "B",
  "justificativa": "Marc diz que o apartamento fica longe do trabalho.",
  "pontos": 1.5
}
```

**Verdadeiro ou falso**

```json
{
  "id": "q2",
  "tipo": "verdadeiro_falso",
  "enunciado": "Marc a trouvé un logement.",
  "resposta": true,
  "justificativa": "Marc responde que sim.",
  "pontos": 1
}
```

**Texto curto.** Liste todas as variantes corretas. Maiúsculas e espaços extras são ignorados; acentos contam.

```json
{
  "id": "q3",
  "tipo": "texto_curto",
  "enunciado": "Complétez : Il habite loin ___ son travail.",
  "respostas_aceitas": ["de"],
  "justificativa": "A expressão é 'loin de'.",
  "pontos": 1
}
```

**Redação.** Corrigida por IA, critério a critério.

```json
{
  "id": "q4",
  "tipo": "redacao",
  "enunciado": "Votre ville veut interdire les voitures au centre. Donnez votre opinion sur un forum.",
  "min_palavras": 160,
  "criterios": [
    {"nome": "Réalisation de la tâche", "descricao": "Cumpre a proposta e o número de palavras", "pontos": 10},
    {"nome": "Langue", "descricao": "Vocabulário, gramática e coesão", "pontos": 15}
  ],
  "pontos": 25
}
```

Os critérios acima são ilustrativos. Use os da **grade oficial de avaliação** da prova e do nível.

**Fala livre.** `falas_examinador` é o que o programa diz antes de gravar. `duracao_max_seg` vai até 420; divida em mais questões se a prova real tiver uma parte maior.

```json
{
  "id": "q5",
  "tipo": "fala_livre",
  "enunciado": "Présentez-vous et parlez de votre travail.",
  "falas_examinador": [
    {"personagem": "Examinatrice", "voz": "F2", "sotaque": "fr-FR", "texto": "Bonjour. Pouvez-vous vous présenter ?"}
  ],
  "duracao_max_seg": 150,
  "criterios": [
    {"nome": "Entretien dirigé", "descricao": "Apresenta-se com clareza e certa segurança", "pontos": 5}
  ],
  "pontos": 5
}
```

**Leitura em voz alta.** A transcrição é comparada com o texto. Use só se a prova real tiver essa tarefa.

```json
{
  "id": "q6",
  "tipo": "leitura_em_voz_alta",
  "enunciado": "Lisez le texte à voix haute.",
  "texto_esperado": "Le train part à huit heures.",
  "duracao_max_seg": 30,
  "pontos": 5
}
```

## Revisão final da IA

Antes de entregar, confira:

- [ ] O JSON é válido, sem comentários nem vírgulas sobrando.
- [ ] O `id` segue o padrão, e nenhum `id` interno se repete.
- [ ] Em cada seção, a soma dos `pontos` das questões é igual a `pontuacao_maxima`.
- [ ] Em redação e fala livre, a soma dos critérios é igual a `pontos`.
- [ ] Toda `resposta` existe entre as `opcoes`.
- [ ] Cada questão objetiva foi resolvida de novo, só com o texto ou o áudio, e o resultado bateu com o gabarito.
- [ ] Ordem, tempos e número de exercícios correspondem ao formato informado.
- [ ] O que não pôde ser confirmado está em `avisos`.
