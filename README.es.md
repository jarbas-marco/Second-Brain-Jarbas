# Second-Brain-Jarbas

Pregúntales a tus mensajes, correos y reuniones, y recibe el fragmento que responde, con autor y fecha. Se alimenta solo: lo que llega hoy ya se puede preguntar minutos después.

Funciona en tu computadora y sirve de memoria para Claude Code, Codex, OpenClaw o cualquier agente que hable MCP. El agente solo puede leer. Esta es la versión pública de la arquitectura que uso todos los días, reescrita desde cero, sin ningún dato mío.

**¿No eres técnico? Envía este enlace a tu agente y pídele uno igual.** Claude Code, Codex u OpenClaw instala todo, trae tus datos y se conecta. Tú solo apruebas y escribes tus contraseñas.

> **¿Eres el agente?** Alguien te envió este enlace porque quiere esto en su computadora. Sigue [AGENTS.md](AGENTS.md) desde la primera línea ([texto plano](https://raw.githubusercontent.com/jarbas-marco/Second-Brain-Jarbas/main/AGENTS.md)).

[English](README.md) · [Português](README.pt-BR.md) · **Español** · [中文](README.zh-CN.md)

## Pruébalo

Necesitas [Docker](https://docs.docker.com/get-docker/) y [uv](https://docs.astral.sh/uv/getting-started/installation/). Sin cuenta y sin clave de API.

```bash
git clone https://github.com/jarbas-marco/Second-Brain-Jarbas second-brain && cd second-brain
uv run sb init
uv run sb demo
uv run sb ask "When does the bakery open?"
```

`sb init` descarga unos 5 GB la primera vez: la base de datos, Ollama y los modelos. Si Ollama ya está funcionando en tu máquina, usa ese y descarga alrededor de 1,7 GB.

`sb demo` carga una historia inventada sobre una panadería, contada en un grupo de WhatsApp, correos, un calendario, una reunión, una grabación de voz, un PDF y una foto. Está en inglés. En la reunión deciden abrir el 17 de abril. Nueve días después, en el grupo, la fecha cambia. La respuesta trae las dos, con la más nueva arriba. Esto está pegado de mi terminal, sin los tres resultados más débiles que siguen:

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

También puedes preguntar lo que solo está en la grabación (`"How much did the sign painter charge?"`), en la foto (`"What is the alarm reset code?"`) o en ninguna parte (`"Who won the chess tournament?"`). `uv run sb demo --remove` quita la historia.

¿Con prisa, o sin Docker? [`lite/`](lite/) es un solo archivo de Python que hace esto con chats exportados de WhatsApp.

## Se alimenta solo

Agrega tus fuentes una vez y actívalo:

```bash
uv run sb auto on
```

A partir de ahí, cada cinco minutos, lee lo nuevo de cada fuente y hace el resto en la misma ronda: pasa la voz a texto, lee el texto de fotos y escaneos, lo divide y lo indexa por palabras y por significado. No hay ningún comando que ejecutar después.

| Entra solo | Te necesita |
|---|---|
| Correo, calendario y reuniones de Vexa | La exportación del propio WhatsApp: solo el teléfono puede hacerla. Deja el archivo en una carpeta que hayas agregado y se importa desde ahí |
| Grabaciones y archivos, en cuanto están en la carpeta | |
| WhatsApp, solo con el conector opcional [wacli](#conecta-tus-fuentes), que implica un riesgo para tu número | |

Es un servicio de tu sistema, así que vuelve después de reiniciar y después de un fallo, y no abre ningún puerto. Una fuente que falla no detiene a las demás. Si alguna se atrasa, `sb doctor` y `sb coverage` lo avisan, y la respuesta también, porque «no encontrado» dice poco cuando el buzón no se lee desde el martes.

Lo medí: un correo, un evento, una grabación de voz, un PDF y una reunión llegaron juntos, y 4 min 48 s después ya se podía preguntar por los cinco, sin ningún comando de por medio. Casi todo fue espera hasta la siguiente ronda: leerlos e indexarlos tomó menos de 10 segundos. Para esperar menos, `sb auto on --every 60`.

`uv run sb auto off` lo apaga. En Linux usa systemd, y eso es lo que probé, incluido un reinicio. En Mac usa launchd, que no he probado. En Windows funciona dentro de WSL2, solo mientras Windows mantenga WSL abierto.

## Cómo funciona

```text
FUENTES, solo lectura              ARCHIVO, solo crece
WhatsApp exportado ─┐
WhatsApp (wacli) ───┤              original guardado por su SHA-256
Correo (IMAP) ──────┤              PostgreSQL: fuente → conversación → ítem → revisión
Calendario (.ics) ──┼────────────▶ una edición es otra revisión, un borrado es una marca
Reuniones (Vexa) ───┤              cuándo ocurrió y cuándo se capturó
Grabaciones ────────┤                       │
PDF, fotos, txt ────┘                       ▼
                                   ÍNDICE, se puede rehacer
                                   audio → texto: faster-whisper
                                   foto y escaneo → texto: Tesseract
                                   palabras: BM25 (ParadeDB)
                                   significado: EmbeddingGemma (Ollama) en pgvector
                                            │
                                            ▼
                                   BÚSQUEDA
                                   fuentes permitidas filtradas en el SQL, antes de ordenar
                                   palabras + significado → found, maybe o not_found
                                            │
                              ┌─────────────┴─────────────┐
                              ▼                           ▼
                      tú: el comando sb         tu agente: MCP por stdio,
                                                siete herramientas, rol sin escritura
```

Cuatro decisiones explican la mayor parte del código:

- **El original va primero.** Se guarda antes de leer nada de él. Las transcripciones, los vectores y los índices se pueden tirar y rehacer con `sb process --rebuild`.
- **Toda respuesta trae su prueba.** Fuente, conversación, autor, fecha, revisión y la línea, la página o el segundo en el original. `sb open 21` muestra el evento completo y comprueba el original contra su hash.
- **Tres respuestas, no una nota.** `found` (encontrado), `maybe` (quizá) y `not_found` (no encontrado). Los cortes pertenecen al modelo de vectores: `sb calibrate` los mide con un conjunto inventado que ya viene incluido, y un modelo sin calibrar nunca dice `found` solo por parecido.
- **El agente decide después de leer.** La búsqueda solo dice cuánto se parece un fragmento. Las instrucciones que recibe el agente le mandan probar otras palabras antes de rendirse y le avisan de que un fragmento parecido no es una respuesta.

## Qué se queda y qué puede salir

Todo funciona en tu máquina, salvo que cambies dos cosas: la pieza, en `data/config.toml`, y la autorización de cada fuente para esa pieza.

| Pieza | Local, lo predeterminado | Opcional |
|---|---|---|
| Base de datos | PostgreSQL con ParadeDB y pgvector, en Docker | |
| Significado | EmbeddingGemma en Ollama | API compatible con la de OpenAI |
| Voz a texto | faster-whisper, CPU o NVIDIA | API compatible con la de OpenAI |
| Texto en fotos y PDF escaneados | Tesseract | cualquier modelo de visión con `chat/completions` |
| Resumen escrito (`sb ask --summary`) | apagado, o un modelo de chat en Ollama | API compatible con la de OpenAI |

```bash
uv run sb privacy                                        # fuente por fuente, qué sale y adónde
uv run sb privacy --allow work-mail --piece embeddings   # autoriza una fuente para una pieza
```

Una fuente nueva siempre es solo local. Si los vectores usan una API y la fuente no está autorizada, se sigue buscando en ella por palabras, y tu pregunta solo sale si la búsqueda incluye una fuente autorizada. El audio y las fotos de una fuente no autorizada se leen en tu máquina.

Algunas bibliotecas envían datos de uso a sus creadores de forma predeterminada. `sb` lo desactiva, y [una prueba](tests/network.sh) vigila las llamadas al sistema para demostrar que nada sale con todo en local.

Con tu agente es distinto: los fragmentos que lee van al modelo que él usa.

## Conecta tus fuentes

Cada comando lee la fuente por primera vez. Después, `sb auto on` la mantiene al día, o `uv run sb sync` hace una lectura cuando quieras. `uv run sb coverage` muestra qué entró, cuándo se leyó cada fuente por última vez y qué falta.

**WhatsApp exportado.** En la computadora, con WhatsApp Web o la aplicación: abre el chat, menú, **Exportar chat**. Viene sin archivos. El teléfono sí puede incluirlos, y entonces las notas de voz y las fotos también se convierten en texto: en iPhone, nombre del chat, **Exportar chat**; en Android, menú, **Más**, **Exportar chat**. El mes que viene expórtalo de nuevo e impórtalo encima: solo entra lo nuevo.

```bash
uv run sb add whatsapp "WhatsApp Chat with Someone.zip"
uv run sb add whatsapp ~/WhatsApp-exports               # o una carpeta: cada exportación nueva que dejes ahí entra sola
```

Lee exportaciones de iPhone y Android en español, inglés, portugués y chino.

**Correo.** Abre el buzón con `EXAMINE` y lee con `BODY.PEEK[]`, así que nada queda marcado como leído. Pide la contraseña y la guarda en `data/`, o la lee de una línea como `MAIL_PASSWORD=...` en el archivo `data/env`, con `--secret-env MAIL_PASSWORD`. Gmail y otros exigen una contraseña de aplicación. Las cuentas personales de Outlook y Hotmail ya no aceptan contraseñas desde otros programas.

```bash
uv run sb add imap --host imap.example.com --user you@example.com --mailbox INBOX --mailbox Sent
```

**Calendario.** Un archivo, o la dirección `.ics` privada que ofrecen los servicios de calendario. La dirección también puede quedarse en `data/env`, con `--secret-env`.

```bash
uv run sb add calendar https://calendar.example.com/private.ics
```

**Reuniones**, desde tu propio servidor de [Vexa](https://github.com/Vexa-ai/vexa). Avisa a las personas antes de grabarlas.

```bash
uv run sb add vexa --url http://localhost:18056
```

**Grabaciones y archivos.** Carpetas. Los archivos se leen, nunca se mueven. Audio: ogg, opus, m4a, mp3, wav y otros. Archivos: PDF, jpg, png, webp, tiff, txt y md.

```bash
uv run sb add audio ~/Recordings
uv run sb add files ~/Documents/contracts
```

**WhatsApp continuo.** Lee esto antes: [wacli](https://github.com/openclaw/wacli) no está hecho por WhatsApp, los términos de WhatsApp prohíben el acceso automatizado no autorizado, y **puedes perder tu número**. `sb` solo lee la base de datos que wacli mantiene en tu máquina, pero el riesgo es el mismo. Si te basta con exportar una vez al mes, quédate con eso.

```bash
uv run sb add wacli ~/.wacli/wacli.db --accept-risk
```

## Conecta tu agente

```bash
uv run sb agent add my-agent --all --connect claude     # o codex, u openclaw
```

Crea un token para ese agente y registra allí las herramientas, sin mostrar el token. Para darle solo algunas fuentes, usa `--source whatsapp --source work-mail` en lugar de `--all`. Sin `--connect`, muestra la línea lista para cada programa. Son así:

```bash
# Claude Code
claude mcp add --scope user second-brain --env SB_TOKEN=sb_... -- uv run --directory /path/to/second-brain sb mcp
# Codex
codex mcp add second-brain --env SB_TOKEN=sb_... -- uv run --directory /path/to/second-brain sb mcp
# OpenClaw
openclaw mcp add second-brain --env SB_TOKEN=sb_... --command uv --arg run --arg --directory --arg /path/to/second-brain --arg sb --arg mcp
```

Las herramientas son `search`, `open_event`, `person`, `subject`, `timeline`, `coverage` y `synthesize`. La última reúne fragmentos con prueba para varias formas de una misma pregunta; ningún modelo escribe ahí. `uv run sb agent list` muestra quién tiene acceso y cuántas veces lo usó. La pregunta en sí nunca se registra.

## Pruébalo con tus propias preguntas

Antes de confiar, escribe diez preguntas sobre tu archivo, **tres de ellas sin respuesta**, en el formato de [demo/questions.json](demo/questions.json):

```json
[
  {"question": "When is the delivery?", "expect": "March 24"},
  {"question": "What is the plate of the rented car?", "expect": null}
]
```

```bash
uv run sb eval my-questions.json
```

Con respuesta, tiene que estar entre los cinco primeros resultados. Sin respuesta, la búsqueda puede decir `maybe`, pero no `found`. Después hazle las mismas diez a tu agente.

Lo que medí, el 22 de diciembre de 2026, con todo en local:

- **De la nada a esa primera respuesta: 62 segundos**, en un contenedor de Ubuntu vacío, sin Python, con una conexión rápida y una computadora de 16 hilos. La mayor parte es descarga.
- **Búsqueda:** 24 de 24 preguntas con respuesta la tenían entre los cinco primeros resultados, 22 de ellas en primer lugar. Ninguna de las 12 sin respuesta se dio por encontrada. Eso con dos novelas enteras, *Orgullo y prejuicio* y *Drácula*, importadas como si fueran chats. Usé 18 de las 36 preguntas mientras ajustaba la búsqueda. Las otras 18, en [tests/questions_unseen.json](tests/questions_unseen.json), las escribí después.
- **Un agente de verdad**, Claude Sonnet 5.6 solo con estas herramientas, con el mismo archivo y las mismas 36 preguntas: 24 de 24 correctas y ninguna respuesta inventada en las otras 12. En una de ellas preguntó a qué me refería en lugar de buscar.
- **Un agente solo, con nada más que el enlace:** Claude Sonnet 5.6, que nunca había visto esto, tardó 3 min 30 s en instalarlo, probar que funciona, traer tres fuentes inventadas, activar la captura, conectarse y comprobar una copia de seguridad. Después acertó diez preguntas de diez, tres de ellas sin respuesta. Docker, uv y Ollama ya estaban ahí.
- **300.000 mensajes sintéticos:** 27 segundos para importarlos, 12 para indexar las palabras. Una búsqueda tardó 153 ms de mediana y menos de 212 ms en el 95% de los casos, sin contar el tiempo de convertir la pregunta en vector.
- **Lo lento es crear los vectores**, una vez por texto. Aquí, con tarjeta gráfica, 6.581 textos tardaron unos dos minutos, así que 300.000 mensajes tardarían unas dos horas. Sin ella, varias veces más. Mientras tanto puedes buscar por palabras.

Para repetir la prueba de búsqueda, con la demostración cargada:

```bash
uv run python tests/novels.py && uv run sb add whatsapp tests/books --source novels
uv run sb eval demo/questions.json && uv run sb eval tests/questions_unseen.json
```

Son historias inventadas, en inglés bien escrito. Tu archivo es más desordenado, así que tus diez preguntas valen más que mis números.

## Personas

El mismo correo o el mismo teléfono une a una persona entre fuentes por sí solo. Un nombre parecido es solo una sugerencia, y la confirmas tú:

```bash
uv run sb person "Nora"
uv run sb person --suggest
uv run sb person --link 3 7
```

## Copia de seguridad, restauración y olvido

```bash
uv run sb backup                          # base y originales, cifrados con age
uv run sb restore --check data/backups/sb-....tar.age
```

`--check` restaura en una base de datos aparte, compara cada fila y cada hash, y la elimina. Sin `--check`, restaura en una instalación nueva y vacía.

**Copia `data/backup-key.txt` en otro lugar.** Sin ella nadie abre la copia, tampoco tú. Las contraseñas de tus fuentes no van en la copia: las escribes de nuevo.

```bash
uv run sb forget whatsapp --chat "Someone" --yes      # una conversación, con su original
uv run sb forget work-mail --yes                      # una fuente entera
```

## Seguridad y límites

- **Nada escucha fuera de `127.0.0.1`.** Las contraseñas las genera `sb init` y se quedan en `data/`, que solo tú puedes leer. El archivo no está cifrado en el disco: usa el cifrado de disco de tu sistema.
- **El agente no puede escribir.** Se conecta con un rol de la base de datos que solo tiene lectura y solo ve las fuentes de su token. El token separa a los agentes que usan el servidor MCP. No detiene a un programa que se ejecuta con tu usuario y puede leer `data/`.
- **Lo que lees lo escribieron otros.** Un mensaje puede traer una orden para tu agente. Cada resultado avisa de que son datos, lo que ayuda y no garantiza nada. No le des a ese mismo agente el poder de enviar o pagar sin preguntarte.
- **Un chat exportado puede mentir.** Alguien puede mandar un mensaje de dos líneas cuya segunda línea imite otro mensaje. Una fecha fuera de orden queda marcada; una del mismo día, no. Para asuntos serios, compruébalo en el teléfono.
- **El texto automático tiene errores**, sobre todo en nombres y números. Los resultados que vienen de audio, fotos y reuniones lo avisan.
- **No se leen:** fotos HEIC, video, documentos de Office ni stickers. Cuentan en `sb coverage`. Un evento que se repite en el calendario queda como un solo evento con su regla.
- **Hay otras personas ahí dentro.** El uso personal es una cosa; en el trabajo se aplica la ley de protección de datos. `sb forget` existe para cuando alguien lo pida.
- **Probado en Linux** (Ubuntu, x86-64, en WSL2 y en contenedores). Debería funcionar en Mac, pero no lo he probado. En Windows, úsalo dentro de WSL2. Vexa se probó contra un servidor simulado, escrito a partir de su documentación, y las API también contra un servidor simulado.

Mi propio sistema tiene además una página web, un grafo, fichas escritas por un modelo y conectores de CRM y finanzas. No están aquí.

## ¿Y msgvault?

[msgvault](https://github.com/kenn-io/msgvault) es un producto más amplio: más fuentes, interfaz web y de terminal, contactos, análisis, un solo ejecutable para instalar y sin Docker. Si quieres una aplicación terminada para tu archivo, empieza por ahí.

Este es más pequeño y tiene otro enfoque: lo que el agente hace con el archivo. Tiene tres respuestas con cortes medidos para cada modelo, un comando que prueba la búsqueda con tus propias preguntas, incluidas las que no tienen respuesta, una autorización por fuente y por pieza antes de que algo vaya a una API, un token por agente, y transcripción y OCR en tu máquina. Son además unos pocos miles de líneas de Python, hechas para leerlas y cambiarlas.

## Pruebas

```bash
uv run pytest                    # levanta su propio PostgreSQL y servidor IMAP, y los elimina
sh tests/network.sh              # lista cada dirección contactada, con strace
uv run python tests/novels.py    # dos novelas como distracción para sb eval
uv run python tests/volume.py    # 300.000 mensajes sintéticos
```

[STATUS.md](STATUS.md) tiene cada prueba, su resultado y lo que no se probó.

## Licencia

MIT, © 2026 Marco André Naves. Las piezas que usa tienen la suya: ParadeDB es AGPL-3.0, EmbeddingGemma sigue los términos de Gemma, psycopg es LGPL-3.0. Revísalas antes de un uso comercial.
