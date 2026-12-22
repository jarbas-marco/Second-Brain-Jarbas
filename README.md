# Second-Brain-Jarbas

Ask your messages, mail and meetings a question, and get the excerpt that answers it, with author and date. It keeps feeding itself: what arrives today can be asked about minutes later.

It runs on your computer, and works as a memory for Claude Code, Codex, OpenClaw or any agent that speaks MCP. The agent can only read. This is the public version of the architecture I use every day, rewritten from zero, with no data of mine in it.

**Not technical? Send this link to your agent and ask for one like it.** Claude Code, Codex or OpenClaw installs everything, brings in your data and connects itself. You only approve and type your passwords.

> **Are you the agent?** Somebody sent you this link because they want this on their computer. Follow [AGENTS.md](AGENTS.md) from the first line ([plain text](https://raw.githubusercontent.com/jarbas-marco/Second-Brain-Jarbas/main/AGENTS.md)).

**English** · [Português](README.pt-BR.md) · [Español](README.es.md) · [中文](README.zh-CN.md)

## Try it

You need [Docker](https://docs.docker.com/get-docker/) and [uv](https://docs.astral.sh/uv/getting-started/installation/). No account and no API key.

```bash
git clone https://github.com/jarbas-marco/Second-Brain-Jarbas second-brain && cd second-brain
uv run sb init
uv run sb demo
uv run sb ask "When does the bakery open?"
```

`sb init` downloads about 5 GB the first time: the database, Ollama and the models. If Ollama is already running on your machine, it uses that one and downloads about 1.7 GB.

`sb demo` loads an invented story about a bakery, told across a WhatsApp group, e-mails, a calendar, a meeting, a voice recording, a PDF and a photo. In the meeting they decide to open on April 17. Nine days later, in the group, the date changes. The answer brings both, newest on top. This is pasted from my terminal, without the three weaker results that follow:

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

You can also ask for what is only in the recording (`"How much did the sign painter charge?"`), in the photo (`"What is the alarm reset code?"`) or nowhere (`"Who won the chess tournament?"`). `uv run sb demo --remove` takes the story out again.

In a hurry, or without Docker? [`lite/`](lite/) is one Python file that does this for exported WhatsApp chats.

## It feeds itself

Add your sources once and turn it on:

```bash
uv run sb auto on
```

From then on, every five minutes, it reads what is new in each source and does the rest in the same round: turns voice into text, reads the text in photos and scans, splits it, and indexes it by words and by meaning. There is no command to run afterwards.

| Comes in by itself | Needs you |
|---|---|
| E-mail, calendar, meetings from Vexa | WhatsApp's own export: only the phone can make it. Leave the file in a folder you added and it is imported from there |
| Recordings and files, as soon as they are in the folder | |
| WhatsApp, only with the optional [wacli](#add-your-sources) connector, which carries a risk to your number | |

It is a service of your system, so it comes back after a restart and after a failure, and it opens no port. A source that fails does not stop the others. If one falls behind, `sb doctor` and `sb coverage` say so, and so does the answer, because "not found" means little when the mailbox has not been read since Tuesday.

I measured it: an e-mail, a calendar event, a voice recording, a PDF and a meeting arrived together, and 4 min 48 s later all five could be asked about, with no command in between. Almost all of that was waiting for the next round: reading and indexing them took under 10 seconds. For a shorter wait, `sb auto on --every 60`.

`uv run sb auto off` turns it off. On Linux it uses systemd, and that is what I tested, including a restart. On a Mac it uses launchd, which I have not tested. On Windows it runs inside WSL2, only while Windows keeps WSL open.

## How it works

```text
SOURCES, read-only                 ARCHIVE, only grows
WhatsApp export ─┐
WhatsApp (wacli)─┤                 original file, stored under its SHA-256
E-mail (IMAP) ───┤                 PostgreSQL: source → conversation → item → revision
Calendar (.ics) ─┼───────────────▶ an edit is a new revision, a deletion is a mark
Meetings (Vexa) ─┤                 when it happened and when it was captured
Recordings ──────┤                          │
PDF, photos, txt ┘                          ▼
                                   INDEX, can be rebuilt
                                   sound → text: faster-whisper
                                   photo and scan → text: Tesseract
                                   words: BM25 (ParadeDB)
                                   meaning: EmbeddingGemma (Ollama) in pgvector
                                            │
                                            ▼
                                   SEARCH
                                   allowed sources filtered in the SQL, before ranking
                                   words + meaning → found, maybe or not_found
                                            │
                              ┌─────────────┴─────────────┐
                              ▼                           ▼
                      you: the sb command       your agent: MCP over stdio,
                                                seven tools, a role that cannot write
```

Four decisions explain most of the code:

- **The original comes first.** It is saved before anything is read from it. Transcripts, vectors and indexes can be thrown away and rebuilt with `sb process --rebuild`.
- **Every answer carries proof.** Source, conversation, author, date, revision and the line, page or second in the original. `sb open 21` shows the event in full and checks the original against its hash.
- **Three answers, not one score.** `found`, `maybe` and `not_found`. The cut-offs belong to the embedding model: `sb calibrate` measures them with a built-in invented set, and a model without calibration never says `found` by similarity alone.
- **The agent decides after reading.** The search only says how similar an excerpt is. The instructions the agent receives tell it to try other words before giving up, and that a similar excerpt is not an answer.

## What stays and what can leave

Everything runs on your machine unless you change two things: the piece in `data/config.toml`, and the release of each source for that piece.

| Piece | Local, the default | Optional |
|---|---|---|
| Database | PostgreSQL with ParadeDB and pgvector, in Docker | |
| Meaning | EmbeddingGemma in Ollama | API compatible with OpenAI's |
| Speech to text | faster-whisper, CPU or NVIDIA | API compatible with OpenAI's |
| Text in photos and scanned PDFs | Tesseract | any vision model with `chat/completions` |
| Written summary (`sb ask --summary`) | off, or a chat model in Ollama | API compatible with OpenAI's |

```bash
uv run sb privacy                                        # source by source, what leaves and where to
uv run sb privacy --allow work-mail --piece embeddings   # release one source for one piece
```

A new source is always local only. If embeddings point to an API and a source is not released, that source is still searched by words, and your question does not leave unless a released source is being searched. Audio and photos of a source that is not released are read locally.

Some libraries report usage to their makers by default. `sb` turns that off, and [a test](tests/network.sh) watches the system calls to prove that nothing leaves with everything local.

Your agent is a different matter: the excerpts it reads go to the model it uses.

## Add your sources

Each command reads the source for the first time. After that `sb auto on` keeps it up to date, or `uv run sb sync` does it once, when you want. `uv run sb coverage` shows what came in, when each source was last read and what is missing.

**WhatsApp, exported.** On the computer, in WhatsApp Web or the app: open the chat, menu, **Export chat**. It comes without media. The phone can include it, and then voice messages and photos become text too: on an iPhone, chat name, **Export chat**; on Android, menu, **More**, **Export chat**. Export again next month and import on top: only what is new comes in.

```bash
uv run sb add whatsapp "WhatsApp Chat with Someone.zip"
uv run sb add whatsapp ~/WhatsApp-exports               # or a folder: each new export left there comes in by itself
```

It reads iPhone and Android exports in English, Portuguese, Spanish and Chinese.

**E-mail.** It opens the mailbox with `EXAMINE` and reads with `BODY.PEEK[]`, so nothing is marked as read. It asks for the password and keeps it in `data/`, or reads it from a line like `MAIL_PASSWORD=...` in the file `data/env`, with `--secret-env MAIL_PASSWORD`. Gmail and others need an app password. Personal Outlook and Hotmail accounts no longer accept passwords from other programs.

```bash
uv run sb add imap --host imap.example.com --user you@example.com --mailbox INBOX --mailbox Sent
```

**Calendar.** A file, or the private `.ics` address that calendar services offer. The address can also stay in `data/env`, with `--secret-env`.

```bash
uv run sb add calendar https://calendar.example.com/private.ics
```

**Meetings**, from your own [Vexa](https://github.com/Vexa-ai/vexa) server. Tell people before you record them.

```bash
uv run sb add vexa --url http://localhost:18056
```

**Recordings and files.** Folders. Files are read, never moved. Audio: ogg, opus, m4a, mp3, wav and others. Files: PDF, jpg, png, webp, tiff, txt and md.

```bash
uv run sb add audio ~/Recordings
uv run sb add files ~/Documents/contracts
```

**WhatsApp, continuous.** Read this first: [wacli](https://github.com/openclaw/wacli) is not made by WhatsApp, WhatsApp's terms forbid unauthorised automated access, and **you can lose your number**. `sb` only reads the database that wacli keeps on your machine, but the risk is the same. If the monthly export is enough for you, stay with it.

```bash
uv run sb add wacli ~/.wacli/wacli.db --accept-risk
```

## Connect your agent

```bash
uv run sb agent add my-agent --all --connect claude     # or codex, or openclaw
```

It creates a token for that agent and registers the tools there, without showing the token. To let it read only some sources, use `--source whatsapp --source work-mail` instead of `--all`. Without `--connect`, it prints the ready line for each program. They look like this:

```bash
# Claude Code
claude mcp add --scope user second-brain --env SB_TOKEN=sb_... -- uv run --directory /path/to/second-brain sb mcp
# Codex
codex mcp add second-brain --env SB_TOKEN=sb_... -- uv run --directory /path/to/second-brain sb mcp
# OpenClaw
openclaw mcp add second-brain --env SB_TOKEN=sb_... --command uv --arg run --arg --directory --arg /path/to/second-brain --arg sb --arg mcp
```

The tools are `search`, `open_event`, `person`, `subject`, `timeline`, `coverage` and `synthesize`. The last one gathers excerpts with proof for several wordings of a question; no model writes in it. `uv run sb agent list` shows who has access and how often they used it. The question itself is never logged.

## Test it with your own questions

Before trusting it, write ten questions about your own archive, **three of them with no answer in it**, in the format of [demo/questions.json](demo/questions.json):

```json
[
  {"question": "When is the delivery?", "expect": "March 24"},
  {"question": "What is the plate of the rented car?", "expect": null}
]
```

```bash
uv run sb eval my-questions.json
```

With an answer, it has to be in the first five results. Without one, the search may say `maybe` but not `found`. Then ask your agent the same ten.

What I measured, on December 22, 2026, with everything local:

- **From nothing to that first answer: 62 seconds**, in an empty Ubuntu container without Python, on a fast connection and a desktop with 16 threads. Most of it is download.
- **Search:** 24 of 24 questions with an answer had it in the first five results, 22 of them in first place. None of the 12 without an answer was claimed as found. That was with two whole novels, *Pride and Prejudice* and *Dracula*, imported as if they were chats. I used 18 of the 36 questions while adjusting the search. The other 18, in [tests/questions_unseen.json](tests/questions_unseen.json), I wrote afterwards.
- **A real agent**, Claude Sonnet 5.6 with only these tools, on the same archive and the same 36 questions: 24 of 24 right, and no invented answer in the other 12. In one of those it asked what I meant instead of searching.
- **An agent on its own, given only the link:** Claude Sonnet 5.6, which had never seen this, took 3 min 30 s to install it, prove it, bring in three invented sources, turn on the capture, connect itself and check a backup. Then it got ten questions right out of ten, three of them with no answer. Docker, uv and Ollama were already there.
- **300,000 synthetic messages:** 27 seconds to import, 12 to index the words. A search took 153 ms in the median and under 212 ms in 95% of the cases, not counting the time to turn the question into a vector.
- **The slow part is making the vectors**, once per text. Here, with a graphics card, 6,581 texts took about two minutes, so 300,000 messages would take around two hours. Without one it takes several times longer. You can search by words while it runs.

To repeat the search test, with the demo loaded:

```bash
uv run python tests/novels.py && uv run sb add whatsapp tests/books --source novels
uv run sb eval demo/questions.json && uv run sb eval tests/questions_unseen.json
```

These are invented stories in good English. Your archive is messier, so your own ten questions are worth more than my numbers.

## People

The same e-mail or the same phone number joins a person across sources on its own. A similar name is only a suggestion, and you confirm it:

```bash
uv run sb person "Nora"
uv run sb person --suggest
uv run sb person --link 3 7
```

## Backup, restore and forgetting

```bash
uv run sb backup                          # database and originals, encrypted with age
uv run sb restore --check data/backups/sb-....tar.age
```

`--check` restores into a separate database, compares every row and every hash, and removes it. Without `--check` it restores into a new, empty installation.

**Copy `data/backup-key.txt` to another place.** Without it nobody opens the backup, including you. Passwords of your sources do not go into the backup: you type them again.

```bash
uv run sb forget whatsapp --chat "Someone" --yes      # one conversation, with its original
uv run sb forget work-mail --yes                      # a whole source
```

## Security and limits

- **Nothing listens outside `127.0.0.1`.** Passwords are generated by `sb init` and stay in `data/`, readable only by you. The archive is not encrypted on disk: use your system's disk encryption.
- **The agent cannot write.** It connects with a database role that only has read access, and only sees the sources of its token. The token separates agents that use the MCP server. It does not stop a program that runs as you and can read `data/`.
- **What you read was written by others.** A message can carry an order meant for your agent. Every result says it is data, which helps and guarantees nothing. Do not give the same agent the power to send or pay without asking you.
- **An exported chat can lie.** Someone can send a two-line message whose second line imitates another message. A date out of order is flagged, one from the same day is not. For serious matters, check on the phone.
- **Automatic text has mistakes**, above all in names and numbers. Results that come from audio, photos and meetings say so.
- **Not read:** HEIC photos, video, Office documents, stickers. They count in `sb coverage`. A repeating calendar event is kept as one event with its rule.
- **Other people are in there.** Personal use is one thing; at work, privacy law applies. `sb forget` exists for when someone asks.
- **Tested on Linux** (Ubuntu, x86-64, under WSL2 and in containers). It should work on a Mac, but I have not tested that. On Windows, use it inside WSL2. Vexa was tested against a simulated server written from its documentation, and the APIs against a simulated server too.

My own system also has a web page, a graph, profiles written by a model, and connectors for CRM and finance. They are not here.

## And msgvault?

[msgvault](https://github.com/kenn-io/msgvault) is a broader product: more sources, a web and a terminal interface, contacts, analytics, one binary to install, and no Docker. If you want a finished application for your archive, start there.

This one is smaller and has another focus: what the agent does with the archive. It has three answers with cut-offs measured for each model, a command that tests the search with your own questions, including those with no answer, a release per source and per piece before anything goes to an API, a token per agent, and transcription and OCR on your machine. It is also a few thousand lines of Python, made to be read and changed.

## Tests

```bash
uv run pytest                    # starts its own PostgreSQL and IMAP server, and removes them
sh tests/network.sh              # lists every address contacted, with strace
uv run python tests/novels.py    # two novels as distraction for sb eval
uv run python tests/volume.py    # 300,000 synthetic messages
```

[STATUS.md](STATUS.md) has each proof, its result and what was not tested.

## License

MIT, © 2026 Marco André Naves. The parts it uses have their own: ParadeDB is AGPL-3.0, EmbeddingGemma follows the Gemma terms, psycopg is LGPL-3.0. Check them before commercial use.
