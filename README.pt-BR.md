# Second-Brain-Jarbas

Pergunte às suas mensagens, e-mails e reuniões, e receba o trecho que responde, com autor e data. Ele se alimenta sozinho: o que chega hoje já pode ser perguntado minutos depois.

Roda no seu computador e serve de memória para o Claude Code, o Codex, o OpenClaw ou qualquer agente que fale MCP. O agente só consegue ler. Esta é a versão pública da arquitetura que eu uso todo dia, reescrita do zero, sem nenhum dado meu.

**Não é da área? Mande este link para o seu agente e peça um igual.** O Claude Code, o Codex ou o OpenClaw instala tudo, traz os seus dados e se conecta. Você só aprova e digita as suas senhas.

> **Você é o agente?** Alguém mandou este link porque quer isto no computador dele. Siga o [AGENTS.md](AGENTS.md) desde a primeira linha ([texto puro](https://raw.githubusercontent.com/jarbas-marco/Second-Brain-Jarbas/main/AGENTS.md)).

[English](README.md) · **Português** · [Español](README.es.md) · [中文](README.zh-CN.md)

## Experimente

Você precisa do [Docker](https://docs.docker.com/get-docker/) e do [uv](https://docs.astral.sh/uv/getting-started/installation/). Sem conta e sem chave de API.

```bash
git clone https://github.com/jarbas-marco/Second-Brain-Jarbas second-brain && cd second-brain
uv run sb init
uv run sb demo
uv run sb ask "When does the bakery open?"
```

O `sb init` baixa uns 5 GB na primeira vez: o banco, o Ollama e os modelos. Se o Ollama já estiver rodando na sua máquina, ele usa esse e baixa cerca de 1,7 GB.

O `sb demo` carrega uma história inventada sobre uma padaria, contada num grupo de WhatsApp, em e-mails, numa agenda, numa reunião, numa gravação de voz, num PDF e numa foto. Está em inglês. Na reunião, decidem abrir em 17 de abril. Nove dias depois, no grupo, a data muda. A resposta traz as duas, com a mais nova em cima. Isto foi colado do meu terminal, sem os três resultados mais fracos que vêm depois:

```text
Found.

1. Marlow Street Bakery · demo-whatsapp · strong
   2026-03-19 18:40  Tomas Reyes: Bad news. The oven is stuck at the port and only gets here on April 20
   2026-03-19 18:46  Idris: Then there is no way we open on the 17th
 > 2026-03-19 18:52  Nora: Right. New date: we open on Saturday, April 25. I'll tell Mr Abbott
   2026-03-19 18:53  Idris: 25th, got it. I'll fix the posters
   proof: event 21, revision 1, line 24 of WhatsApp Chat - Marlow Street Bakery.zip, sha256 70fec3d0b1dd

2. Planning call · demo-meetings · strong
   2026-03-10 10:00  Nora Lindqvist: Thanks for joining. Three things today: the opening date, the bread list and who talks to the council.
   2026-03-10 10:00  Idris Okafor: Let's start with the date. If the oven is in by April 10 we have a full week to test it.
   2026-03-10 10:00  Tomas Reyes: The supplier promised the oven for April 9. I would keep some slack.
 > 2026-03-10 10:00  Nora Lindqvist: Then let's decide it. The bakery opens on Friday, April 17.
   2026-03-10 10:00  Idris Okafor: Friday the 17th works for me. I'll order the posters.
   2026-03-10 10:00  Nora Lindqvist: For the bread list, we start small: sourdough, rye and cardamom buns. No sandwiches in the first month.
   2026-03-10 10:00  Idris Okafor: And the coffee? I spoke with two roasters. I prefer the one in Leith.
   2026-03-10 10:00  Nora Lindqvist: Leith it is. Tomas, can you talk to the council about the outdoor tables?
   2026-03-10 10:00  Tomas Reyes: Yes. The permit costs 210 pounds and takes about four weeks.
   2026-03-10 10:01  Nora Lindqvist: Perfect, apply this week. That's all from me.
   proof: event 38, revision 1, seconds 26.1-30.3, segment demo:3 of vexa meeting 1.json, sha256 c0713793f0b1
   note: automatic transcript: names and numbers may be wrong
```

Dá para perguntar também o que só está na gravação (`"How much did the sign painter charge?"`), na foto (`"What is the alarm reset code?"`) ou em lugar nenhum (`"Who won the chess tournament?"`). O `uv run sb demo --remove` tira a história de lá.

Com pressa, ou sem Docker? A pasta [`lite/`](lite/) tem um arquivo Python só, que faz isso com conversas exportadas do WhatsApp.

## Ele se alimenta sozinho

Ligue as suas fontes uma vez e ative:

```bash
uv run sb auto on
```

Daí em diante, a cada cinco minutos, ele lê o que há de novo em cada fonte e faz o resto na mesma rodada: passa voz para texto, lê o texto de fotos e digitalizados, divide e indexa por palavra e por significado. Não há comando para rodar depois.

| Entra sozinho | Precisa de você |
|---|---|
| E-mail, agenda e reuniões do Vexa | A exportação do próprio WhatsApp: só o celular faz. Deixe o arquivo numa pasta que você adicionou e ele é importado dali |
| Gravações e arquivos, assim que estão na pasta | |
| WhatsApp, só com o conector opcional [wacli](#ligue-as-suas-fontes), que traz risco para o seu número | |

É um serviço do seu sistema, então volta depois de reiniciar e depois de uma falha, e não abre nenhuma porta. Uma fonte que falha não para as outras. Se alguma atrasa, o `sb doctor` e o `sb coverage` avisam, e a resposta também, porque "não encontrado" diz pouco quando a caixa de e-mail não é lida desde terça.

Eu medi: um e-mail, um evento, uma gravação de voz, um PDF e uma reunião chegaram juntos, e 4 min 48 s depois já dava para perguntar sobre os cinco, sem nenhum comando no meio. Quase tudo isso foi espera pela próxima rodada: ler e indexar levou menos de 10 segundos. Para esperar menos, `sb auto on --every 60`.

O `uv run sb auto off` desliga. No Linux ele usa o systemd, e foi isso que eu testei, inclusive reiniciando. No Mac usa o launchd, que não testei. No Windows roda dentro do WSL2, só enquanto o Windows mantém o WSL aberto.

## Como funciona

```text
FONTES, só leitura                 ARQUIVO, só cresce
WhatsApp exportado ─┐
WhatsApp (wacli) ───┤              original guardado pelo SHA-256
E-mail (IMAP) ──────┤              PostgreSQL: fonte → conversa → item → revisão
Agenda (.ics) ──────┼────────────▶ edição vira revisão, exclusão vira marca
Reuniões (Vexa) ────┤              quando aconteceu e quando foi capturado
Gravações ──────────┤                       │
PDF, fotos, txt ────┘                       ▼
                                   ÍNDICE, dá para refazer
                                   áudio → texto: faster-whisper
                                   foto e digitalizado → texto: Tesseract
                                   palavras: BM25 (ParadeDB)
                                   significado: EmbeddingGemma (Ollama) no pgvector
                                            │
                                            ▼
                                   BUSCA
                                   fontes permitidas filtradas no SQL, antes de ordenar
                                   palavras + significado → found, maybe ou not_found
                                            │
                              ┌─────────────┴─────────────┐
                              ▼                           ▼
                      você: o comando sb        seu agente: MCP por stdio,
                                                sete ferramentas, papel sem escrita
```

Quatro decisões explicam a maior parte do código:

- **O original vem primeiro.** Ele é salvo antes de qualquer leitura. Transcrição, vetores e índices podem ser jogados fora e refeitos com `sb process --rebuild`.
- **Toda resposta traz prova.** Fonte, conversa, autor, data, revisão e a linha, a página ou o segundo no original. O `sb open 21` mostra o evento inteiro e confere o original pelo hash.
- **Três respostas, não uma nota.** `found` (encontrado), `maybe` (talvez) e `not_found` (não encontrado). Os cortes pertencem ao modelo de vetores: o `sb calibrate` mede com um conjunto inventado que já vem junto, e um modelo sem calibração nunca diz `found` só por semelhança.
- **Quem decide é o agente, depois de ler.** A busca só diz o quanto um trecho é parecido. As instruções que o agente recebe mandam tentar outras palavras antes de desistir e avisam que trecho parecido não é resposta.

## O que fica e o que pode sair

Tudo roda na sua máquina, a não ser que você mude duas coisas: a peça, no `data/config.toml`, e a liberação de cada fonte para aquela peça.

| Peça | Local, o padrão | Opcional |
|---|---|---|
| Banco | PostgreSQL com ParadeDB e pgvector, no Docker | |
| Significado | EmbeddingGemma no Ollama | API compatível com a da OpenAI |
| Fala em texto | faster-whisper, CPU ou NVIDIA | API compatível com a da OpenAI |
| Texto em fotos e PDFs digitalizados | Tesseract | qualquer modelo de visão com `chat/completions` |
| Resumo escrito (`sb ask --summary`) | desligado, ou um modelo de conversa no Ollama | API compatível com a da OpenAI |

```bash
uv run sb privacy                                        # fonte por fonte, o que sai e para onde
uv run sb privacy --allow work-mail --piece embeddings   # libera uma fonte para uma peça
```

Fonte nova é sempre só local. Se os vetores usam uma API e a fonte não foi liberada, ela continua pesquisável por palavras, e a sua pergunta só sai se a busca incluir uma fonte liberada. Áudio e foto de fonte não liberada são lidos na sua máquina.

Algumas bibliotecas mandam dados de uso para quem as fez, por padrão. O `sb` desliga isso, e [um teste](tests/network.sh) acompanha as chamadas de sistema para provar que nada sai com tudo local.

Com o seu agente é diferente: os trechos que ele lê vão para o modelo que ele usa.

## Ligue as suas fontes

Cada comando lê a fonte pela primeira vez. Depois, o `sb auto on` mantém tudo em dia, ou o `uv run sb sync` faz uma leitura quando você quiser. O `uv run sb coverage` mostra o que entrou, quando cada fonte foi lida pela última vez e o que falta.

**WhatsApp exportado.** No computador, pelo WhatsApp Web ou pelo aplicativo: abra a conversa, menu, **Exportar conversa**. Vem sem mídia. O celular consegue incluir, e aí os áudios e as fotos também viram texto: no iPhone, nome da conversa, **Exportar conversa**; no Android, três pontinhos, **Mais**, **Exportar conversa**. No mês que vem, exporte de novo e importe por cima: só entra o que é novo.

```bash
uv run sb add whatsapp "WhatsApp Chat with Someone.zip"
uv run sb add whatsapp ~/WhatsApp-exports               # ou uma pasta: cada exportação nova deixada ali entra sozinha
```

Lê exportações de iPhone e Android em português, inglês, espanhol e chinês.

**E-mail.** Abre a caixa com `EXAMINE` e lê com `BODY.PEEK[]`, então nada fica marcado como lido. Ele pede a senha e guarda em `data/`, ou lê de uma linha como `MAIL_PASSWORD=...` no arquivo `data/env`, com `--secret-env MAIL_PASSWORD`. Gmail e outros exigem senha de app. Contas pessoais do Outlook e do Hotmail não aceitam mais senha vinda de outros programas.

```bash
uv run sb add imap --host imap.example.com --user you@example.com --mailbox INBOX --mailbox Sent
```

**Agenda.** Um arquivo, ou o endereço `.ics` privado que os serviços de agenda oferecem. O endereço também pode ficar no `data/env`, com `--secret-env`.

```bash
uv run sb add calendar https://calendar.example.com/private.ics
```

**Reuniões**, do seu próprio servidor [Vexa](https://github.com/Vexa-ai/vexa). Avise as pessoas antes de gravar.

```bash
uv run sb add vexa --url http://localhost:18056
```

**Gravações e arquivos.** Pastas. Os arquivos são lidos, nunca movidos. Áudio: ogg, opus, m4a, mp3, wav e outros. Arquivos: PDF, jpg, png, webp, tiff, txt e md.

```bash
uv run sb add audio ~/Recordings
uv run sb add files ~/Documents/contracts
```

**WhatsApp contínuo.** Leia isto antes: o [wacli](https://github.com/openclaw/wacli) não é feito pelo WhatsApp, os termos do WhatsApp proíbem acesso automatizado não autorizado, e **você pode perder o seu número**. O `sb` só lê o banco que o wacli mantém na sua máquina, mas o risco é o mesmo. Se a exportação mensal resolve, fique com ela.

```bash
uv run sb add wacli ~/.wacli/wacli.db --accept-risk
```

## Ligue o seu agente

```bash
uv run sb agent add my-agent --all --connect claude     # ou codex, ou openclaw
```

Ele cria um token para aquele agente e registra as ferramentas lá, sem mostrar o token. Para liberar só algumas fontes, use `--source whatsapp --source work-mail` no lugar de `--all`. Sem o `--connect`, ele mostra a linha pronta de cada programa. São assim:

```bash
# Claude Code
claude mcp add --scope user second-brain --env SB_TOKEN=sb_... -- uv run --directory /path/to/second-brain sb mcp
# Codex
codex mcp add second-brain --env SB_TOKEN=sb_... -- uv run --directory /path/to/second-brain sb mcp
# OpenClaw
openclaw mcp add second-brain --env SB_TOKEN=sb_... --command uv --arg run --arg --directory --arg /path/to/second-brain --arg sb --arg mcp
```

As ferramentas são `search`, `open_event`, `person`, `subject`, `timeline`, `coverage` e `synthesize`. A última reúne trechos com prova para várias formas da mesma pergunta; nenhum modelo escreve ali. O `uv run sb agent list` mostra quem tem acesso e quantas vezes usou. A pergunta em si nunca é registrada.

## Teste com as suas perguntas

Antes de confiar, escreva dez perguntas sobre o seu arquivo, **três delas sem resposta**, no formato de [demo/questions.json](demo/questions.json):

```json
[
  {"question": "When is the delivery?", "expect": "March 24"},
  {"question": "What is the plate of the rented car?", "expect": null}
]
```

```bash
uv run sb eval my-questions.json
```

Com resposta, ela precisa estar entre os cinco primeiros resultados. Sem resposta, a busca pode dizer `maybe`, mas não `found`. Depois faça as mesmas dez ao seu agente.

O que eu medi, em 22 de dezembro de 2026, com tudo local:

- **Do nada até aquela primeira resposta: 62 segundos**, num contêiner Ubuntu vazio, sem Python, com conexão rápida e um computador de 16 threads. A maior parte é download.
- **Busca:** 24 de 24 perguntas com resposta tinham a resposta entre os cinco primeiros resultados, 22 delas em primeiro lugar. Nenhuma das 12 sem resposta foi dada como encontrada. Isso com dois romances inteiros, *Orgulho e Preconceito* e *Drácula*, importados como se fossem conversas. Usei 18 das 36 perguntas enquanto ajustava a busca. As outras 18, em [tests/questions_unseen.json](tests/questions_unseen.json), escrevi depois.
- **Um agente de verdade**, o Claude Sonnet 5.6 só com estas ferramentas, no mesmo arquivo e nas mesmas 36 perguntas: 24 de 24 certas e nenhuma resposta inventada nas outras 12. Numa delas, ele perguntou o que eu queria dizer em vez de buscar.
- **Um agente sozinho, só com o link:** o Claude Sonnet 5.6, que nunca tinha visto isto, levou 3 min 30 s para instalar, provar que funciona, trazer três fontes inventadas, ligar a captura, se conectar e conferir um backup. Depois acertou dez perguntas de dez, três delas sem resposta. O Docker, o uv e o Ollama já estavam lá.
- **300 mil mensagens sintéticas:** 27 segundos para importar, 12 para indexar as palavras. A busca levou 153 ms na mediana e menos de 212 ms em 95% dos casos, sem contar o tempo de transformar a pergunta em vetor.
- **A parte lenta é criar os vetores**, uma vez por texto. Aqui, com placa de vídeo, 6.581 textos levaram uns dois minutos, então 300 mil mensagens levariam umas duas horas. Sem placa, demora várias vezes mais. Dá para buscar por palavras enquanto isso roda.

Para repetir o teste da busca, com a demonstração carregada:

```bash
uv run python tests/novels.py && uv run sb add whatsapp tests/books --source novels
uv run sb eval demo/questions.json && uv run sb eval tests/questions_unseen.json
```

São histórias inventadas, em inglês bem escrito. O seu arquivo é mais bagunçado, então as suas dez perguntas valem mais que os meus números.

## Pessoas

O mesmo e-mail ou o mesmo telefone junta a pessoa entre as fontes sozinho. Nome parecido é só sugestão, e quem confirma é você:

```bash
uv run sb person "Nora"
uv run sb person --suggest
uv run sb person --link 3 7
```

## Backup, restauração e esquecimento

```bash
uv run sb backup                          # banco e originais, cifrados com age
uv run sb restore --check data/backups/sb-....tar.age
```

O `--check` restaura num banco separado, compara cada linha e cada hash e depois o remove. Sem `--check`, ele restaura numa instalação nova e vazia.

**Copie o `data/backup-key.txt` para outro lugar.** Sem ele ninguém abre o backup, nem você. As senhas das fontes não vão no backup: você digita de novo.

```bash
uv run sb forget whatsapp --chat "Someone" --yes      # uma conversa, com o original
uv run sb forget work-mail --yes                      # uma fonte inteira
```

## Segurança e limites

- **Nada escuta fora de `127.0.0.1`.** As senhas são geradas pelo `sb init` e ficam em `data/`, que só você lê. O arquivo não é cifrado no disco: use a cifra de disco do seu sistema.
- **O agente não escreve.** Ele se conecta com um papel do banco que só tem leitura e só vê as fontes do token dele. O token separa os agentes que usam o servidor MCP. Ele não segura um programa que roda como você e consegue ler `data/`.
- **O que você lê foi escrito por outros.** Uma mensagem pode trazer uma ordem para o seu agente. Todo resultado avisa que aquilo é dado, o que ajuda e não garante nada. Não dê a esse mesmo agente o poder de enviar ou pagar sem perguntar a você.
- **Conversa exportada pode mentir.** Alguém pode mandar uma mensagem de duas linhas em que a segunda imita outra mensagem. Data fora de ordem fica marcada; do mesmo dia, não. Para assunto sério, confira no celular.
- **Texto automático tem erro**, principalmente em nomes e números. Os resultados que vêm de áudio, foto e reunião avisam.
- **Não são lidos:** fotos HEIC, vídeo, documentos do Office e figurinhas. Eles contam no `sb coverage`. Evento que se repete na agenda fica como um evento só, com a regra.
- **Tem outras pessoas aí dentro.** Uso pessoal é uma coisa; no trabalho, vale a lei de proteção de dados. O `sb forget` existe para quando alguém pedir.
- **Testado no Linux** (Ubuntu, x86-64, no WSL2 e em contêineres). Deve funcionar no Mac, mas isso eu não testei. No Windows, use dentro do WSL2. O Vexa foi testado contra um servidor simulado, escrito a partir da documentação dele, e as APIs também contra um servidor simulado.

O meu sistema tem ainda uma página web, um grafo, fichas escritas por modelo e conectores de CRM e financeiro. Eles não estão aqui.

## E o msgvault?

O [msgvault](https://github.com/kenn-io/msgvault) é um produto mais amplo: mais fontes, interface web e de terminal, contatos, análises, um executável só para instalar e nada de Docker. Se você quer um aplicativo pronto para o seu arquivo, comece por ele.

Este aqui é menor e tem outro foco: o que o agente faz com o arquivo. Tem três respostas com cortes medidos para cada modelo, um comando que testa a busca com as suas perguntas, inclusive as sem resposta, liberação por fonte e por peça antes de qualquer coisa ir para uma API, um token por agente, e transcrição e OCR na sua máquina. São também poucos milhares de linhas de Python, feitas para ler e mudar.

## Testes

```bash
uv run pytest                    # sobe PostgreSQL e servidor IMAP próprios e depois remove
sh tests/network.sh              # lista todo endereço contatado, com strace
uv run python tests/novels.py    # dois romances como distração para o sb eval
uv run python tests/volume.py    # 300 mil mensagens sintéticas
```

O [STATUS.md](STATUS.md) tem cada prova, o resultado e o que não foi testado.

## Licença

MIT, © 2026 Marco André Naves. As peças têm as delas: o ParadeDB é AGPL-3.0, o EmbeddingGemma segue os termos do Gemma, o psycopg é LGPL-3.0. Confira antes de uso comercial.
