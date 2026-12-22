# Second-Brain-Jarbas

向你的消息、邮件和会议提问，得到能回答问题的原文片段，并附上作者和日期。它会自己更新：今天收到的内容，几分钟后就能提问。

> **注意：** 这里采集的聊天来自 WhatsApp，不支持微信（WeChat）。

它运行在你的电脑上，可以作为 Claude Code、Codex、OpenClaw 或任何支持 MCP 的智能体的记忆。智能体只能读取。这是我每天使用的那套架构的公开版本，从零重写，里面没有我的任何数据。

**不懂技术？把这个链接发给你的智能体，让它照着给你搭一个。** Claude Code、Codex 或 OpenClaw 会装好一切，导入你的数据，并自己接上。你只需要批准，并输入自己的密码。

> **你就是那个智能体？** 有人把这个链接发给你，是因为想在自己的电脑上拥有它。请从第一行开始照着 [AGENTS.md](AGENTS.md) 做（[纯文本](https://raw.githubusercontent.com/jarbas-marco/Second-Brain-Jarbas/main/AGENTS.md)）。

[English](README.md) · [Português](README.pt-BR.md) · [Español](README.es.md) · **中文**

## 先试一下

你需要 [Docker](https://docs.docker.com/get-docker/) 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。不需要账号，也不需要 API 密钥。

```bash
git clone https://github.com/jarbas-marco/Second-Brain-Jarbas second-brain && cd second-brain
uv run sb init
uv run sb demo
uv run sb ask "When does the bakery open?"
```

`sb init` 第一次会下载约 5 GB：数据库、Ollama 和各个模型。如果你的电脑上已经在运行 Ollama，它会直接使用，下载量约为 1.7 GB。

`sb demo` 会载入一个虚构的面包店故事（英文），内容分散在一个 WhatsApp 群、几封邮件、一个日历、一次会议、一段录音、一份 PDF 和一张照片里。会议上决定 4 月 17 日开业。九天后，群里改了日期。回答会同时给出两条，最新的在上面。以下内容直接从我的终端粘贴，省略了后面三条较弱的结果：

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

你也可以问只在录音里的内容（`"How much did the sign painter charge?"`）、只在照片里的内容（`"What is the alarm reset code?"`），或者哪里都没有的内容（`"Who won the chess tournament?"`）。`uv run sb demo --remove` 会把这个故事移除。

赶时间，或者没有 Docker？[`lite/`](lite/) 是一个单文件的 Python 程序，可以对导出的 WhatsApp 聊天做同样的事。

## 它会自己更新

添加一次来源，然后开启：

```bash
uv run sb auto on
```

此后每五分钟，它会读取每个来源的新内容，并在同一轮里完成其余工作：把语音转成文字，读取照片和扫描件里的文字，切分，再按词语和语义建立索引。之后不需要再运行任何命令。

| 自动进入 | 需要你动手 |
|---|---|
| 邮件、日历、Vexa 会议 | WhatsApp 官方导出：只能在手机上操作。把文件放进你添加过的文件夹，它就会从那里导入 |
| 录音和文件，一放进文件夹就会读取 | |
| WhatsApp，仅限使用可选的 [wacli](#添加你的来源) 连接器，它会给你的号码带来风险 | |

它是你系统里的一个服务，因此重启或出错之后都会自行恢复，而且不打开任何端口。一个来源出错不会影响其他来源。如果某个来源落后了，`sb doctor` 和 `sb coverage` 会提示，搜索结果也会提示，因为如果邮箱从星期二起就没有读取过，“没找到”说明不了什么。

我测量过：一封邮件、一个日历事件、一段录音、一份 PDF 和一次会议同时到达，4 分 48 秒后这五项都可以提问，中间没有运行任何命令。其中几乎全部时间都在等待下一轮：读取和建立索引用了不到 10 秒。想缩短等待时间，可以用 `sb auto on --every 60`。

`uv run sb auto off` 可以关闭它。在 Linux 上它使用 systemd，这是我测试过的，包括重启。在 Mac 上它使用 launchd，我没有测试。在 Windows 上它运行在 WSL2 里，并且只在 Windows 保持 WSL 开启时运行。

## 工作原理

```text
来源（只读）
  WhatsApp 导出 · WhatsApp (wacli) · 邮件 (IMAP) · 日历 (.ics)
  会议 (Vexa) · 录音 · PDF、照片、txt
      │
      ▼
档案（只增不改）
  原始文件，以 SHA-256 命名保存
  PostgreSQL：来源 → 会话 → 条目 → 修订
  编辑成为新的修订，删除成为一个标记
  记录两个时间：发生时间和采集时间
      │
      ▼
索引（可以重建）
  声音 → 文字：faster-whisper
  照片和扫描件 → 文字：Tesseract
  词语：BM25 (ParadeDB)
  语义：EmbeddingGemma (Ollama)，存入 pgvector
      │
      ▼
搜索
  排序之前，先在 SQL 里过滤出允许访问的来源
  词语 + 语义 → found、maybe 或 not_found
      │
      ├──▶ 你：sb 命令
      └──▶ 你的智能体：通过 stdio 的 MCP，七个工具，数据库角色没有写权限
```

四个决定可以解释大部分代码：

- **原始文件优先。** 在读取任何内容之前先保存它。转写、向量和索引都可以丢掉，再用 `sb process --rebuild` 重建。
- **每个回答都带有证据。** 来源、会话、作者、日期、修订号，以及在原始文件中的行、页或秒。`sb open 21` 会显示完整的事件，并用哈希核对原始文件。
- **三种回答，而不是一个分数。** `found`（找到）、`maybe`（可能）和 `not_found`（没找到）。分界值属于向量模型本身：`sb calibrate` 用内置的虚构数据来测量，没有校准过的模型绝不会仅凭相似度就说 `found`。
- **由智能体读完之后再判断。** 搜索只说明一个片段有多相似。智能体收到的说明要求它在放弃之前换几种说法再试，并提醒它：相似的片段不等于答案。

## 什么留在本机，什么可以离开

一切都在你的电脑上运行，除非你改动两处：`data/config.toml` 里的某个环节，以及每个来源对该环节的放行。

| 环节 | 本地（默认） | 可选 |
|---|---|---|
| 数据库 | Docker 中的 PostgreSQL，带 ParadeDB 和 pgvector | |
| 语义 | Ollama 中的 EmbeddingGemma | 与 OpenAI 兼容的 API |
| 语音转文字 | faster-whisper，CPU 或 NVIDIA | 与 OpenAI 兼容的 API |
| 照片和扫描 PDF 中的文字 | Tesseract | 任何支持 `chat/completions` 的视觉模型 |
| 文字摘要（`sb ask --summary`） | 关闭，或使用 Ollama 中的对话模型 | 与 OpenAI 兼容的 API |

```bash
uv run sb privacy                                        # 逐个来源显示：什么会离开本机、去往哪里
uv run sb privacy --allow work-mail --piece embeddings   # 只为某个环节放行某个来源
```

新来源始终只在本地处理。如果向量使用 API，而某个来源没有放行，它仍然可以按词语搜索；只有当搜索范围包含已放行的来源时，你的问题才会离开本机。未放行来源的音频和照片在本机读取。

有些库默认会向其开发者发送使用数据。`sb` 会关闭这一行为，并有[一项测试](tests/network.sh)监视系统调用，证明在全部本地运行时没有任何内容离开本机。

你的智能体则不同：它读到的片段会发送给它所使用的模型。

## 添加你的来源

每条命令会首次读取该来源。之后由 `sb auto on` 保持更新，或者在需要时用 `uv run sb sync` 手动读取一次。`uv run sb coverage` 显示已收录的内容、每个来源最近一次读取的时间，以及缺少的内容。

**WhatsApp 导出。** 在电脑上，用 WhatsApp Web 或桌面应用：打开聊天，菜单，**导出聊天**。这样导出不含媒体。手机可以包含媒体，语音消息和照片也会变成文字：iPhone 点聊天名称，选择**导出聊天**；Android 点菜单，**更多**，**导出聊天**。下个月再导出一次，直接导入即可：只会加入新的内容。

```bash
uv run sb add whatsapp "WhatsApp Chat with Someone.zip"
uv run sb add whatsapp ~/WhatsApp-exports               # 或一个文件夹：放进去的新导出会自动导入
```

支持 iPhone 和 Android 导出的中文、英文、葡萄牙文和西班牙文聊天。

**邮件。** 用 `EXAMINE` 打开邮箱，用 `BODY.PEEK[]` 读取，因此不会把任何邮件标记为已读。它会询问密码并保存在 `data/` 里，也可以用 `--secret-env MAIL_PASSWORD` 从 `data/env` 文件中形如 `MAIL_PASSWORD=...` 的一行读取。Gmail 等服务需要应用专用密码。个人的 Outlook 和 Hotmail 账户已不再接受其他程序用密码登录。

```bash
uv run sb add imap --host imap.example.com --user you@example.com --mailbox INBOX --mailbox Sent
```

**日历。** 一个文件，或者日历服务提供的私有 `.ics` 地址。这个地址也可以放在 `data/env` 里，用 `--secret-env` 读取。

```bash
uv run sb add calendar https://calendar.example.com/private.ics
```

**会议**，来自你自己的 [Vexa](https://github.com/Vexa-ai/vexa) 服务器。录音之前请先告知参会者。

```bash
uv run sb add vexa --url http://localhost:18056
```

**录音和文件。** 指定文件夹。文件只会被读取，不会被移动。音频：ogg、opus、m4a、mp3、wav 等。文件：PDF、jpg、png、webp、tiff、txt 和 md。

```bash
uv run sb add audio ~/Recordings
uv run sb add files ~/Documents/contracts
```

**持续同步 WhatsApp。** 请先读这一段：[wacli](https://github.com/openclaw/wacli) 不是 WhatsApp 官方产品，WhatsApp 的条款禁止未经授权的自动化访问，**你可能会失去你的号码**。`sb` 只读取 wacli 保存在你电脑上的数据库，但风险是一样的。如果每月导出一次就够用，就用导出的方式。

```bash
uv run sb add wacli ~/.wacli/wacli.db --accept-risk
```

## 连接你的智能体

```bash
uv run sb agent add my-agent --all --connect claude     # 或者 codex、openclaw
```

它会为该智能体创建一个令牌，并直接在那个程序里注册工具，不显示令牌。如果只想开放部分来源，用 `--source whatsapp --source work-mail` 代替 `--all`。不加 `--connect` 时，它会打印出每个程序可以直接使用的命令，形式如下：

```bash
# Claude Code
claude mcp add --scope user second-brain --env SB_TOKEN=sb_... -- uv run --directory /path/to/second-brain sb mcp
# Codex
codex mcp add second-brain --env SB_TOKEN=sb_... -- uv run --directory /path/to/second-brain sb mcp
# OpenClaw
openclaw mcp add second-brain --env SB_TOKEN=sb_... --command uv --arg run --arg --directory --arg /path/to/second-brain --arg sb --arg mcp
```

工具有 `search`、`open_event`、`person`、`subject`、`timeline`、`coverage` 和 `synthesize`。最后一个会针对同一问题的多种说法收集带证据的片段，其中没有任何内容由模型撰写。`uv run sb agent list` 显示谁有访问权限以及使用了多少次。问题本身永远不会被记录。

## 用你自己的问题来测试

在信任它之前，写十个关于你自己档案的问题，**其中三个在档案里没有答案**，格式参照 [demo/questions.json](demo/questions.json)：

```json
[
  {"question": "When is the delivery?", "expect": "March 24"},
  {"question": "What is the plate of the rented car?", "expect": null}
]
```

```bash
uv run sb eval my-questions.json
```

有答案的问题，答案必须出现在前五条结果中。没有答案的问题，搜索可以说 `maybe`，但不能说 `found`。然后把同样的十个问题交给你的智能体。

以下是我在 2026 年 12 月 22 日、全部本地运行时测得的结果：

- **从零到得到第一个回答：62 秒**，环境是一个没有 Python 的空 Ubuntu 容器，网络较快，电脑有 16 个线程。大部分时间用于下载。
- **搜索：** 24 个有答案的问题，答案全部出现在前五条结果中，其中 22 个排在第一。12 个没有答案的问题，没有一个被判为找到。测试时还把两部完整的小说《傲慢与偏见》和《德古拉》当作聊天导入。36 个问题中，有 18 个在我调整搜索时用过。另外 18 个在 [tests/questions_unseen.json](tests/questions_unseen.json) 里，是之后才写的。
- **真实的智能体**：Claude Sonnet 5.6，只使用这些工具，面对同一个档案和同样的 36 个问题：24 个有答案的全部答对，另外 12 个没有编造任何答案。其中有一次，它没有搜索，而是反问我指的是什么。
- **一个只拿到链接的智能体：** Claude Sonnet 5.6 从未见过这个项目，用了 3 分 30 秒完成安装和验证，导入三个虚构来源，开启自动采集，自己接上，并检查了一次备份。之后十个问题全部答对，其中三个是没有答案的。Docker、uv 和 Ollama 当时已经装好。
- **30 万条合成消息：** 导入用 27 秒，建立词语索引用 12 秒。一次搜索的中位数为 153 毫秒，95% 的情况低于 212 毫秒，不含把问题转换成向量的时间。
- **慢的部分是生成向量**，每段文字只需一次。在这台有显卡的电脑上，6,581 段文字用了约两分钟，因此 30 万条消息大约需要两小时。没有显卡则要慢好几倍。在此期间你可以按词语搜索。

要重复搜索测试，请在载入演示数据后运行：

```bash
uv run python tests/novels.py && uv run sb add whatsapp tests/books --source novels
uv run sb eval demo/questions.json && uv run sb eval tests/questions_unseen.json
```

这些都是用规范英文写成的虚构故事。你的档案会更杂乱，所以你自己的十个问题比我的数字更有价值。

## 人物

相同的邮箱或相同的电话号码会自动把不同来源中的同一个人合并。相似的名字只是建议，由你来确认：

```bash
uv run sb person "Nora"
uv run sb person --suggest
uv run sb person --link 3 7
```

## 备份、恢复与遗忘

```bash
uv run sb backup                          # 数据库和原始文件，用 age 加密
uv run sb restore --check data/backups/sb-....tar.age
```

`--check` 会恢复到一个单独的数据库，比较每一行和每一个哈希，然后把它删除。不带 `--check` 时，它会恢复到一个全新的空安装中。

**请把 `data/backup-key.txt` 复制到别的地方。** 没有它，谁也打不开备份，包括你自己。各来源的密码不会进入备份，需要重新输入。

```bash
uv run sb forget whatsapp --chat "Someone" --yes      # 一个会话，连同原始文件
uv run sb forget work-mail --yes                      # 整个来源
```

## 安全与限制

- **没有任何服务在 `127.0.0.1` 之外监听。** 密码由 `sb init` 生成，保存在只有你能读取的 `data/` 里。档案在磁盘上没有加密：请使用操作系统的磁盘加密。
- **智能体不能写入。** 它使用只有读取权限的数据库角色，只能看到其令牌允许的来源。令牌用来区分使用 MCP 服务器的各个智能体，但挡不住以你的身份运行、能读取 `data/` 的程序。
- **你读到的内容是别人写的。** 一条消息可能藏有给你的智能体的指令。每条结果都会注明这只是数据，这有帮助，但不能保证安全。不要让同一个智能体在不询问你的情况下发送消息或付款。
- **导出的聊天可能有假。** 有人可以发一条两行的消息，让第二行模仿另一条消息。日期顺序不对的会被标记，同一天的则不会。重要的事情请在手机上核对。
- **自动生成的文字会有错误**，尤其是名字和数字。来自音频、照片和会议的结果都会注明。
- **不会读取：** HEIC 照片、视频、Office 文档和贴纸。它们会计入 `sb coverage`。重复的日历事件只保存为一个事件，并附上其重复规则。
- **里面还有别人的内容。** 个人使用是一回事；在工作中则适用隐私法规。如果有人要求删除，可以使用 `sb forget`。
- **在 Linux 上测试过**（Ubuntu，x86-64，包括 WSL2 和容器）。在 Mac 上应该也能运行，但我没有测试。在 Windows 上，请在 WSL2 里使用。Vexa 是对照其文档编写的模拟服务器测试的，各 API 也是用模拟服务器测试的。

我自己的系统还有网页界面、关系图、由模型撰写的人物资料，以及 CRM 和财务连接器。这里没有包含它们。

## 那 msgvault 呢？

[msgvault](https://github.com/kenn-io/msgvault) 是一个更全面的产品：来源更多，有网页和终端界面、联系人、分析功能，只需安装一个可执行文件，不需要 Docker。如果你想要一个现成的档案应用，请从它开始。

这个项目更小，关注点也不同：智能体如何使用档案。它有三种回答，分界值针对每个模型测量；有一条命令可以用你自己的问题测试搜索，包括没有答案的问题；任何内容发往 API 之前，都要按来源、按环节放行；每个智能体有自己的令牌；转写和 OCR 都在你的电脑上完成。它也只有几千行 Python，写出来就是为了让人阅读和修改。

## 测试

```bash
uv run pytest                    # 自行启动 PostgreSQL 和 IMAP 服务器，结束后删除
sh tests/network.sh              # 用 strace 列出所有连接过的地址
uv run python tests/novels.py    # 用两部小说给 sb eval 制造干扰
uv run python tests/volume.py    # 30 万条合成消息
```

[STATUS.md](STATUS.md) 列出了每一项验证、结果，以及没有测试的内容。

## 许可证

MIT，© 2026 Marco André Naves。所用组件各有自己的许可证：ParadeDB 是 AGPL-3.0，EmbeddingGemma 遵循 Gemma 条款，psycopg 是 LGPL-3.0。商业使用前请自行核对。
