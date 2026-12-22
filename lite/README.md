# The one-file version

One Python file with SQLite inside. No Docker, no server, no account. It reads exported WhatsApp chats and nothing else. Use it to see the idea in a minute, or if chats are all you need.

You need [uv](https://docs.astral.sh/uv/getting-started/installation/). From this folder:

```bash
uv run sb.py import "../demo/WhatsApp Chat - Marlow Street Bakery.zip"
uv run sb.py search "when do we open"
```

To search by meaning as well, install [Ollama](https://ollama.com/download):

```bash
ollama pull embeddinggemma
uv run sb.py vectors
uv run sb.py test questions.json
```

The last line should be `With an answer: 7 of 7. Without an answer: 3 of 3.`

Your own chats: export them on the phone (iPhone: chat name, **Export chat**; Android: menu, **More**, **Export chat**), then `import` the file. Importing a newer export of the same chat adds only what is new.

| Command | What it does |
|---|---|
| `coverage` | what came in, and what has no text |
| `open 21` | one message and its neighbours |
| `transcribe` | voice messages, if you exported with media. Run it with `uv run --with faster-whisper==1.2.1 --with "av<19" sb.py transcribe` |
| `backup sb.tar`, `verify sb.tar` | copy everything, then restore it in a temporary folder and compare. The file is not encrypted |
| `forget "Chat name" --yes` | delete a chat, with the original |
| `mcp` | read-only server for your agent, with three tools |

To connect it to Claude Code, with the full path of the file:

```bash
claude mcp add --scope user second-brain-lite -- uv run /path/to/lite/sb.py mcp
```

It compares every vector on each search. That took under 2 seconds with 50,000 messages on the author's computer. Past that, or for mail, calendar, meetings and files, use the full version in the folder above.
