# Second brain for calls

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![Platform: Linux with an NVIDIA GPU](https://img.shields.io/badge/platform-Linux%20%2B%20NVIDIA%20GPU-lightgrey.svg)
![Self-hosted](https://img.shields.io/badge/self--hosted-yes-brightgreen.svg)
![Transcription: local Whisper large-v3](https://img.shields.io/badge/transcription-local%20Whisper%20large--v3-orange.svg)
![Meeting bot: Vexa v1.0.2](https://img.shields.io/badge/meeting%20bot-Vexa%20v1.0.2-8250df.svg)
![Answers: Claude Code](https://img.shields.io/badge/answers-Claude%20Code-d97757.svg)

English · [Srpski](README.sr.md)

A panel on your own machine that shows a live transcript of a Google Meet call and, at
the press of a button, gives you Claude's answer: what to ask next, what to watch out
for, a rough solution sketch, or facts. Every call stays in an archive with its final
transcript and all answers.

- Panel: <http://127.0.0.1:8700> (from a phone or laptop through your Tailscale address, see below).
- A visible bot named **Beležnik** ("note-taker") joins the call (Vexa, running locally in Docker).
- Transcription is local (Whisper large-v3 on your GPU). Audio never leaves the machine.
- Claude is called as `claude -p` under your subscription login. No API key is used.

**Language.** The panel, its messages and the prompts sent to Claude are in Serbian, and
Claude always answers in Serbian. The call itself can be Serbian, English or
auto-detected. Button labels and messages are quoted below in Serbian, as they appear on
screen, with an English gloss.

## How it works

**Who talks to whom.** Everything inside the large box runs on your machine. Only two
things leave it: the call itself, which goes to Google Meet like any other call, and the
text you send to Claude when you press a button.

```mermaid
flowchart LR
    subgraph machine["Your Linux machine"]
        sb["second-brain service<br/>127.0.0.1:8700"]
        cc["Claude Code<br/>claude -p"]
        subgraph docker["Docker"]
            vexa["Vexa API<br/>127.0.0.1:18056"]
            whisper["Whisper unit<br/>large-v3 on the GPU"]
            bot["Bot container<br/>joins as Beležnik"]
        end
    end
    panel["The panel<br/>browser, any device"]
    meet["Google Meet<br/>you and the client"]
    claude["Claude<br/>Anthropic"]

    sb <-->|"HTTPS, Tailscale"| panel
    sb -->|"bot, transcript, audio"| vexa
    sb -->|"prompt, answer"| cc
    vexa <-->|"starts it, gets text"| bot
    whisper <-->|"audio in, text out"| bot
    bot <-->|"joins the call"| meet
    cc <-->|"transcript, knowledge,<br/>your question"| claude
```

The service also keeps the archive and the knowledge folder on disk, and after the call it
makes the final transcript itself (Whisper large-v3 on the GPU, in the same process).

**One call, start to finish.**

```mermaid
sequenceDiagram
    actor U as You
    participant P as Panel
    participant S as second-brain
    participant V as Vexa
    participant B as Bot (Beležnik)
    participant M as Google Meet
    participant W as Whisper unit
    participant C as Claude Code

    U->>M: open the call and join
    U->>P: paste the link, name the client
    P->>S: send the bot
    S->>V: POST /bots
    V->>B: start the bot container
    B->>M: ask to join
    U->>M: admit Beležnik

    loop every 2 seconds while the call runs
        B->>W: call audio
        W-->>B: text segments
        B->>V: segments
        S->>V: read the transcript
        S-->>P: new lines, live
    end

    U->>P: press a button, for example Pitanja
    P->>S: ask
    S->>C: rules, knowledge, client brief, transcript
    C-->>S: answer, streamed
    S-->>P: answer, streamed

    U->>P: press Završi
    S->>V: stop the bot
    B->>M: leave the call
    S->>V: download the audio, delete Vexa's copy
    S->>S: second pass, final transcript
    S-->>P: call finished, after-call buttons unlocked
```

**The states of a call.** A failure anywhere on this path never touches the Meet call
itself.

```mermaid
stateDiagram-v2
    [*] --> waiting: bot sent
    waiting --> live: bot admitted
    waiting --> error: not admitted for 16 minutes, or no call on that link
    live --> finalizing: Završi pressed, or the bot left or was stopped
    finalizing --> done: final transcript ready
    done --> [*]
    error --> [*]
```

If the second pass fails, the call still reaches `done` and the archive keeps the live
transcript.

## What you need

- A Linux machine with an 8 GB NVIDIA GPU (built and measured on an RTX 4060) and about 45 GB of disk.
- Docker with the NVIDIA Container Toolkit (`docker run --gpus all …` must work).
- [Vexa](https://github.com/Vexa-ai/vexa) v1.0.2, self-hosted, with its own Whisper unit.
- [Claude Code](https://claude.com/claude-code) logged in with a subscription (`claude auth login`).
  `ANTHROPIC_API_KEY` must not be set in the environment; the app also strips it from the subprocess.
- Python 3.11 or newer, `ffmpeg`, and Tailscale if you open the panel from other devices.

This is a tool for one person on their own machine. The panel has no login: it listens
only on `127.0.0.1` and accepts requests only from that address and from your Tailscale
network. Do not expose it to the internet.

## Installation

These steps assume the repo is in `~/second-brain` and Vexa in `~/vexa`; if not, fix the
paths in `deploy/second-brain.service`.

```bash
git clone --branch v1.0.2 https://github.com/Vexa-ai/vexa.git ~/vexa && cd ~/vexa && make all
```

`make all` prints an API key. Then bring up the Whisper unit (`MODEL_SIZE=large-v3`,
`COMPUTE_TYPE=int8` and an `API_TOKEN` in its `.env`) and put its address and token into
Vexa's `.env` (`TRANSCRIPTION_SERVICE_URL`, `TRANSCRIPTION_SERVICE_TOKEN`). The exact
steps and pitfalls are in `docs/spikes.md`, section "Vexa" (in Serbian).

```bash
cd ~/vexa/meetings/transcription/deploy && docker compose up -d --build
```

```bash
cd ~/second-brain && python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

```bash
cp .env.example .env && chmod 600 .env && cp -r znanje.primer znanje
```

In `.env`, set `SB_VEXA_KEY` and `SB_MY_NAMES` (your name as Meet displays it). Run the
tests, then start the service (section "Service" below):

```bash
.venv/bin/pytest -q
```

## Running a call

1. Schedule or open a Meet call as you normally would.
2. In the panel, paste the call link, type the client's name and press **Pošalji beležnika** (send the note-taker).
3. Beležnik asks to join the call. Admit it.
4. At the start, tell the client the conversation is being transcribed for notes and ask
   whether that is all right.
5. The transcript flows in the panel. Press the buttons when you need them.
6. When the call ends (or you press **Završi**, finish), the bot leaves and the recording
   is processed once more into the final transcript. After that **Rezime** (summary),
   **Predlog arhitekture** (architecture proposal) and **Follow-up mejl** become available.

Buttons during the call: **Pitanja** (next questions), **Na šta paziti** (what to watch
out for), **Skica** (solution sketch), **Činjenice** (facts) and a field for your own
question. The scope **poslednjih 5 min** sends Claude only the recent part of the
conversation; **ceo poziv** sends everything. **Činjenice** is the only button that
searches the web, so it is slower.

Every answer starts with what the client actually said, quoted with a timestamp.
Anything that does not come from the transcript or the knowledge folder is marked
**PROVERITI** (verify).

### Before a call with a client

Open the panel five minutes early. If there is no red message under the form, everything
works: Vexa, transcription and the Claude login. A red message says what is down.

- **Send the bot once you are in the call**, at most 20 minutes before anyone speaks.
  The bot leaves by itself if it hears no one for 20 minutes.
- **The bot stays for at most 4 hours** (a Vexa limit).
- **The Claude login expires** on the date shown by `claude auth status`
  (`loginExpiresAt`). The panel warns five days ahead; renew with `claude auth login`.
- **The computer must not go to sleep** during a call; turn off suspend on AC power.

### The 60-minute limit

On a free Google account a call with three or more participants is cut off at 60
minutes, and Beležnik counts as a participant. The panel shows how long the call has
been running and warns at minute 50. For a longer conversation, open a new call and send
the bot again; both calls stay in the archive under the same client.

## Knowledge folder

`znanje/` holds plain text files you edit in any editor. They are read on every button
press, so a change takes effect immediately. The folder is outside git (`.gitignore`) so
that prices and client notes never end up in the repo; starter templates are in
`znanje.primer/`.

| File | What it is |
|---|---|
| `znanje/usluge.md` | what you offer, what you don't do, how you charge, references |
| `znanje/playbook-erp.md`, `playbook-crm.md`, `playbook-ecommerce.md` | questions you always ask, common risks, typical solutions |
| `znanje/klijenti/<slug>.md` | a brief about one client before the call |

The templates contain headings only; the real content is yours to write. Every `.md`
file in the root of `znanje/` goes into each answer.

**Client brief.** Copy `znanje/klijenti/_primer.md` to `znanje/klijenti/<slug>.md`. The
slug is the client's name as you type it in the panel, in lower case, without
diacritics, with a hyphen in place of spaces and dots: `Petrović d.o.o.` becomes
`petrovic-d-o-o.md`. Earlier calls with the same client are attached by the same name,
so always spell it the same way (the panel suggests names from earlier calls).

## What the messages mean

| Message | What happened | What to do |
|---|---|---|
| Ovo nije Google Meet link | The link is not of the form `meet.google.com/abc-defg-hij`. No bot was sent. | Paste a Meet call link. |
| Već postoji poziv u toku | Only one call runs at a time. | Finish the current call, then send the bot. |
| Beležnik nije poslat: … | Vexa did not accept the request and no bot is running. (If a bot is running after all, the call opens on top of it.) | Check Vexa (below), then try again. |
| Beležnik čeka da ga pustite u poziv | The bot is knocking at the call. | Admit it in Meet. |
| Beležnik nije pušten u poziv | Nobody admitted it for 16 minutes, or it was denied. | Send it again. |
| Poziv na tom linku nije pronađen. … | Vexa found no Meet call with that code. | Check the link and send the bot again. |
| Beležnik je sam izašao iz poziva jer dugo nikoga nije čuo. … | The call was silent for 20 minutes, or everyone left and you did not press Završi. | If the call is still going, send the bot again. The transcript is saved. |
| Vexa ne radi: … / Transkripcija ne radi: … | System check every 30 s: Vexa or the Whisper unit is not responding. | Start Vexa (below) before sending the bot. |
| Prijava na Claude ističe za N dana. … | The subscription login is about to expire. | Run `claude auth login` in a terminal. |
| Panel ne dobija odgovor od servisa na računaru. | The `second-brain` service is down or unreachable. | Check Tailscale; on the machine, `systemctl --user status second-brain`. |
| Veza je prekinuta. Odgovor se i dalje piše; sačekajte. | The connection dropped mid-answer. Claude keeps writing it on the machine. | Nothing; the answer appears by itself when done. |
| Poziv nema transkript | Nobody spoke in the finished call. | There is nothing to summarise. |
| Transkripcija trenutno ne radi. Poziv se nastavlja normalno. | Vexa is not responding. The conversation with the client is unaffected. | Carry on; the transcript resumes by itself when Vexa is back. |
| Beležnik više nije u pozivu. Sprema se konačan transkript. | The bot has left; the recording is being processed. | Wait (up to about a minute for a long call). You can start a new call right away. |
| Beležnik je prekinut pre kraja poziva (…) | The bot was stopped or removed and you did not press Završi. | The transcript up to that point is saved. If the call is still going, send the bot again. |
| Konačan transkript nije napravljen (…) / je ispao prazan | The second pass failed (for example, no room on the GPU). | The archive keeps the live transcript. The audio stays in `data/calls/<id>/audio.webm` for 30 days. |
| Još nema transkripta | No finished sentences in the chosen scope. Claude was not called. | Wait until someone says something, or choose "ceo poziv". |
| Odgovor je u toku | The previous answer is still arriving. | Wait for it to finish. |
| Dostupno posle poziva | Rezime, Predlog arhitekture and Follow-up mejl work only once the final transcript is ready. | Wait for the call to end. |
| Claude nije odgovorio za 90 s (ili 180 s) | Claude Code stayed silent too long. The limit is 90 s for in-call buttons, 180 s for Činjenice and the after-call buttons. | Press again, or use **Kopiraj za Claude**. |
| A red message in English under the buttons | Claude's own message (usage limit reached, login expired). | **Kopiraj za Claude** (copy for Claude) puts the same prompt on the clipboard; paste it into the Claude app. |
| Claude nije prijavljen pretplatom. … | `claude auth status` does not show a subscription login. | Run `claude auth login` in a terminal. |
| Poziv traje 50 minuta. … | The free-account limit is near. | Wrap up, or prepare a new call. |
| Veza sa panelom je prekinuta. Pokušavam ponovo… | The panel gets no response from the service (restart, network). | Nothing; the panel reconnects by itself every 3 s. |

If **Završi** does not remove the bot from the call, press it once more: the call is
then closed on our side and the final transcript is made from what was recorded.

A failure of the bot, the transcription or Claude does not affect the call with the
client.

## Service

The panel runs as a systemd user service and starts by itself after a reboot.

```bash
systemctl --user status second-brain
```

```bash
systemctl --user stop second-brain
```

```bash
systemctl --user start second-brain
```

```bash
journalctl --user -u second-brain -n 50
```

First installation:

```bash
mkdir -p ~/.config/systemd/user && cp deploy/second-brain.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now second-brain && loginctl enable-linger "$USER"
```

Settings live in `.env` (all variables and their defaults are in `.env.example`).
Restart the service after changing `.env`. `.env` must not contain `ANTHROPIC_API_KEY`
or `ANTHROPIC_AUTH_TOKEN`.

### Vexa

Vexa and its Whisper unit are Docker containers that start with the machine.

```bash
docker ps --format '{{.Names}}\t{{.Status}}' | grep -E 'vexa|transcription'
```

If they are not running:

```bash
cd ~/vexa && make all
```

```bash
cd ~/vexa/meetings/transcription/deploy && docker compose up -d
```

`make all` prints a new API key every time; the old one stays valid, so `.env` does not
need to change.

### From a phone or laptop

The panel listens only on `127.0.0.1`. Other devices reach it over Tailscale: install
Tailscale on the phone and laptop, sign in with the same account, then on this machine:

```bash
tailscale serve --bg 8700
```

```bash
tailscale serve status
```

The second command prints the HTTPS address (`https://<machine>.<tailnet>.ts.net`) where
the panel opens from your devices. The address is not reachable from the internet.

## What the machine can run alongside

Measured on an RTX 4060 (8 GB) with 64 GB of RAM; the numbers are in `docs/spikes.md`,
the build log from that machine (in Serbian).

- During a call the system holds about 2 GB of GPU memory and about 5 GB of RAM. That
  leaves enough for Meet in a browser, video and light development.
- The final transcript after a call raises GPU use to about 6.6 GB: around ten seconds
  for a 7.5-minute call (measured), an estimated minute for a one-hour call. Do not start
  anything GPU-heavy during that time.
- `SB_FINAL_COMPUTE=int8_float16` is the default because `float16` does not fit on an
  8 GB card while Vexa's Whisper unit is loaded.

## Data

- Calls are in `data/calls/<id>/`: `meta.json`, `live.jsonl`, `final.jsonl`,
  `answers.jsonl`, `audio.webm`.
- Transcripts and answers stay until you delete them (**Obriši**, delete, next to a call
  in the "Raniji pozivi" list removes the whole call).
- After a call the audio is downloaded to `audio.webm` and Vexa's copy is deleted right
  away. Our file is deleted automatically after 30 days.
- **Vexa keeps its own copy of the live transcript** in its database (a Docker volume on
  the same machine). **Obriši** in the panel does not touch it. Vexa deletes it 30 days
  after the call ends if you set `MEETING_RETENTION_DAYS=30` in
  `~/vexa/meetings/shared/deploy/compose/.env` (empty by default, so Vexa deletes
  nothing). After changing it, run this in the same folder:
  `docker compose -p vexa-v012 -f docker-compose.yml up -d --no-build`.

## Development

```bash
.venv/bin/pytest -q
```

The design is in `docs/superpowers/specs/`, the build plan in `docs/superpowers/plans/`,
and the spike findings and acceptance results in `docs/spikes.md`. All three are in
Serbian.

## License

MIT, see [LICENSE](LICENSE). Vexa, Whisper and Claude Code are separate projects with
their own licenses and terms; this repo contains none of their code.
