# Status

What was proved, how, and what was not. Measured on December 22, 2026, on a desktop with 16 threads, 40 GB of RAM for Linux and an NVIDIA card that Ollama used for the vectors. Speech ran on the CPU. Nothing here used a real API key or anybody's real data.

## Proofs

| # | Proof | Command | Result | Time |
|---|---|---|---|---|
| 1 | From nothing, in an empty Ubuntu 24.04 container without Python, Docker images deleted before, bundled Ollama | the four lines of the README | answer with April 25 above April 17 | 62 s, and 39 s when repeated with the final code |
| 1b | Same machine, afterwards | `sb doctor`, `sb eval` | all `ok`; 12 of 12 and 6 of 6, in both question files | |
| 2 | Automatic tests, with real PostgreSQL and a real IMAP server (Dovecot 2.4.2) in containers; APIs, Vexa and calendar host simulated | `uv run pytest` | 117 passed; 1 more needs `strace` and is row 3 | 1 min 43 s |
| 3 | Network, everything local: every address contacted by the program and its compiled libraries | `sh tests/network.sh` | only 127.0.0.1 | 16 s |
| 3b | Network, one API on: only the released source and the questions about it are sent | `uv run pytest tests/test_privacy.py` | passed | |
| 3c | Packets leaving the database and Ollama containers while starting, indexing and idle | `tcpdump` beside them, for about two and a half minutes | none | |
| 4 | Search quality with two novels (4,699 paragraphs) as distraction | `sb eval` on the two question files | 24 of 24 in the first five, 22 in first place; 12 of 12 without an answer not claimed as found | |
| 5 | 300,000 synthetic messages | `uv run python tests/volume.py` | see below | |
| 6 | Backup restored into a separate database, rows and hashes compared | `sb backup`, `sb restore --check` | identical; damaged and cut files are refused | 2 s for the demo |
| 7 | A real agent, Claude Sonnet 5.6 through `claude -p` with only these MCP tools, novels included | 36 questions, one round | 24 of 24 right; no invented answer in the other 12. In one of them it asked what was meant instead of searching | about 7 s per question |
| 7b | MCP clients | Python SDK 2.4 in the tests, and 1.30 by hand | both work | |
| 7c | Claude Code, Codex and OpenClaw | the printed lines, and `sb agent add --connect` with the three real programs, in throwaway configurations | accepted by the three, without showing the token; Claude Code also connected | |
| 7d | An agent that had never seen this, given only the link and "I want one like it": Claude Sonnet 5.6, on a simulated computer of a person who is not technical, with invented chats, a document and a private calendar | it read AGENTS.md by itself | installed, proved, three sources in, automatic capture on, tools registered, backup checked. Ten questions, ten right, three of them with no answer | 3 min 30 s, with Docker, uv and Ollama already there |
| 8 | Sweep for names, paths, addresses, secrets and code from the private system | search over every file, and a comparison line by line | only the project's name and the author's name in the license, package and READMEs; no shared code beyond standard SQL and import lines | |
| 9 | wacli database layout | empty stores created by wacli 0.16.0 and 0.30.1 | both open, read-only | |
| 10 | Summary with a local model | `sb ask --summary` with qwen3:8b | right, with the events cited | 6 s |

The network proof found something. onnxruntime, which faster-whisper uses, reports usage to Microsoft by default. `sb` turns it off in `src/sb/__init__.py`. With that line removed, the test fails and shows the address.

### It feeds itself

In a container with systemd, after `sb auto on` and with no command afterwards:

| What happened | Interval | Could be asked about after |
|---|---|---|
| E-mail, calendar event, recording, PDF and simulated meeting, all at once | 300 s, the default | 287 s for the first four, 288 s for the recording. The round started at about 278 s, so reading and indexing took under 10 s |
| Process killed with `kill -9`, then a new file | 60 s | 17 s |
| Database stopped for 90 s and started again, then a new file | 60 s | 23 s |
| Machine and database restarted, then a new file | 60 s | 60 s |
| Mail server down, then a new file in another source | 60 s | 60 s; `sb doctor` shows the mail source failing and its last good read |

`tests/test_auto.py` repeats the five kinds of source, a broken source, a late source, a database that goes away and a file that fails and is tried again.

| System | Automatic capture |
|---|---|
| Linux, systemd | tested, as above |
| macOS, launchd | the file is generated and checked, never run |
| Windows | only inside WSL2. Not tested: starting together with Windows |

### 300,000 messages

| | First run | Final code |
|---|---|---|
| Import | 26.6 s | 26.3 s |
| Import of the same files again, nothing new | 14.1 s | 15.6 s |
| Passages and word index | 11.6 s | 11.6 s |
| Storing 361,730 vectors and building their index | 381.5 s | 342.4 s |
| Database size | 1,717 MB | 1,716 MB |
| Search in everything, median and 95% | 153 and 212 ms | 138 and 178 ms |
| Search in one source of six | 213 and 273 ms | 197 and 270 ms |
| Search in one month | 287 and 381 ms | 230 and 319 ms |
| Of the ten nearest passages, found by the vector index | 94% | 99% |
| One more message, from export to searchable | 0.8 s | 0.6 s |

The README quotes the slower run.

The vectors in this test are synthetic, so it measures the database and the search, not the model. With the real model and the graphics card, 6,581 texts took about two minutes.

## Not tested

- macOS, Windows outside WSL2, ARM.
- A real API: OpenAI's or any other. The requests follow the public format and were checked against a simulated server.
- A real Vexa server. The simulated one follows its documentation.
- WhatsApp exports made by real phones for this repository. The formats in four languages come from invented lines in the known layouts.
- wacli with real messages, and wacli running at the same time.
- Gmail, Outlook and other mail providers. Only Dovecot.
- Speech on a graphics card (`device = "cuda"`).
- Vectors without a graphics card, at volume.
- An agent installing it on a computer with nothing on it, on a Mac or on Windows. The new session that the last step asks for, either.
- A chat exported by WhatsApp Web or by the computer app. It is newer than the phone's, and WhatsApp says it comes without media.
- Quality in languages other than English beyond small tests in Portuguese and Chinese.

## Known limits

- The agent's token is checked by the MCP server. The database role cannot write, but it can read every source.
- Text taken out by `sb forget` can stay in PostgreSQL's write-ahead log until it is recycled, and stays in older backups.
- When a plan changed, the old date can come before the new one, as the first result. It happened in the agent test, and the agent got it right because the instructions tell it to read the newer ones too.
- Without a date in the name, a document gets the date of its file. The proof says so.
- OCR and transcription results are kept per file and engine. Changing the model does not redo old files.
