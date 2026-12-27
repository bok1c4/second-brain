# Second brain za pozive — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Web panel na Linux mašini koji prikazuje živi transkript Google Meet poziva i na dugme daje Claudeov odgovor u fiksnom formatu, uz arhivu svih poziva.

**Architecture:** Vexa (self-hosted bot) ulazi u Meet i šalje zvuk svojoj Whisper jedinici na grafičkoj kartici. Naša Python aplikacija svake 2 sekunde povlači segmente iz Vexe, čuva ih u fajlovima po pozivu i šalje ih panelu preko SSE. Dugme sastavlja upit (pravila + znanje + transkript) i pušta ga kroz `claude -p` pod prijavom pretplatom. Posle poziva snimak se još jednom transkribuje direktno preko faster-whisper.

**Tech Stack:** Python 3.11+, FastAPI, uvicorn, httpx, faster-whisper, pytest + pytest-asyncio, obični HTML/JS/CSS bez build koraka, Vexa v1.0.2 (Docker), Claude Code CLI, Tailscale, systemd (user servis).

**Spec:** `docs/superpowers/specs/2026-12-27-second-brain-design.md` (kopija fajla `second-brain-dizajn.md`). Izvršilac čita oba dokumenta.

## Global Constraints

- Sve se gradi i radi na Linux mašini (64 GB RAM, RTX 4060 8 GB). Jedan poziv u isto vreme.
- Claude se poziva isključivo kao `claude -p` pod prijavom pretplatom. Nikad `--bare` (traži API ključ). Podproces ne sme da nasledi `ANTHROPIC_API_KEY` ni `ANTHROPIC_AUTH_TOKEN`.
- Bot se u pozivu zove `Beležnik`.
- Sav tekst transkripta čuva se latinicom.
- Claudeovi odgovori su uvek na srpskom. Jezik poziva bira se po pozivu: `sr`, `en`, `auto`.
- Kvar bota, transkripcije ili Claudea ne sme da utiče na poziv; panel prikazuje jasnu poruku.
- Prvi tekst odgovora do 20 s, ceo odgovor do oko 40 s; odgovor se ispisuje kako nastaje.
- Dugmad Pitanja, Na šta paziti, Skica: bez alata i bez interneta. Dugme Činjenice: samo `WebSearch`.
- Panel sluša samo na `127.0.0.1:8700`; sa drugih uređaja se otvara preko `tailscale serve`.
- Transkripti i odgovori ostaju dok ih korisnik ne obriše; zvuk se briše posle 30 dana.
- Tekst u panelu je na srpskom, tačno kako je naveden u ovom planu.
- Ako provera iz zadataka 1–3 padne, izvršilac staje i vraća nalaz korisniku. Ne smišlja zamenu sam.

## Review Focus

1. **Link poziva u neočekivanom obliku** (sa `?authuser=`, sa razmacima, goli kod, `meet.google.com/lookup/...`, Zoom link): ispravni oblici rade, ostali daju poruku "Ovo nije Google Meet link" i bot se ne šalje. Test u zadatku 6.
2. **Dugme pritisnuto dok transkripta još nema** (bot čeka da bude pušten): Claude se ne poziva, panel prikaže "Još nema transkripta". Test u zadatku 12.
3. **Drugi pritisak dok prvi odgovor još stiže:** drugi zahtev dobija 409 i poruku "Odgovor je u toku", prvi se ne prekida. Test u zadatku 12.
4. **Claude vrati grešku** (potrošen limit, istekla prijava, `is_error: true`): panel prikaže Claudeovu poruku i dugme "Kopiraj za Claude"; ništa se ne upisuje kao odgovor. Test u zadatku 9.
5. **Restart aplikacije usred poziva:** pri pokretanju se nastavlja povlačenje za svaki poziv sa statusom `live`. Test u zadatku 12.

## File Structure

```
~/second-brain/
  pyproject.toml            zavisnosti, pytest podešavanja
  .env.example              sve SB_ promenljive sa podrazumevanim vrednostima
  README.md                 kako se koristi, šta reći klijentu
  docs/superpowers/specs/2026-12-27-second-brain-design.md
  docs/superpowers/plans/2026-12-27-second-brain.md
  docs/spikes.md            nalazi iz zadataka 0–3
  scripts/compare_models.py transkribuje jedan snimak sa dva modela
  scripts/claude_latency.py meri vreme do prvog teksta
  sb/config.py              Settings iz okruženja
  sb/models.py              Segment, CallMeta, Answer
  sb/translit.py            ćirilica -> latinica
  sb/store.py               arhiva poziva u fajlovima
  sb/vexa.py                parse_meet_id, VexaClient
  sb/poller.py              Hub, poll_once, run_poller
  sb/knowledge.py           folder sa znanjem i brief klijenta
  sb/prompts.py             dugmad, pravila, sastavljanje upita
  sb/brain.py               claude -p kao podproces, čitanje toka
  sb/secondpass.py          konačan transkript iz snimka
  sb/retention.py           brisanje starog zvuka
  sb/app.py                 FastAPI rute i SSE
  sb/static/index.html, app.js, style.css
  znanje/                   usluge.md, playbook-*.md, klijenti/_primer.md
  deploy/second-brain.service
  tests/                    po jedan test fajl za svaki modul, fixtures/
  data/                     (van gita) calls/<call_id>/...
```

Zapis jednog poziva: `data/calls/<call_id>/meta.json`, `live.jsonl`, `final.jsonl`, `answers.jsonl`, `audio.wav`.

---

### Task 0: Stanje mašine i repozitorijum

**Files:**
- Create: `~/second-brain/` (git repo), `docs/spikes.md`, oba dokumenta u `docs/superpowers/`

- [ ] **Step 1: Napravi repo i unesi dokumente**

```bash
mkdir -p ~/second-brain/docs/superpowers/{specs,plans} && cd ~/second-brain && git init
```
Kopiraj dizajn u `docs/superpowers/specs/2026-12-27-second-brain-design.md` i ovaj plan u `docs/superpowers/plans/2026-12-27-second-brain.md`. Napravi `.gitignore` sa redovima `data/`, `.env`, `.venv/`, da ključevi i snimci nikad ne uđu u git.

- [ ] **Step 2: Snimi stanje mašine u `docs/spikes.md`, odeljak "Mašina"**

Pokreni i zapiši izlaz: `lsb_release -a`, `python3 --version`, `docker --version`, `nvidia-smi`, `docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi`, `claude --version`, `claude auth status`, `env | grep -c ANTHROPIC`.
Expected: Python >= 3.11, Docker >= 26, `nvidia-smi` radi i u kontejneru, `authMethod` je `claude.ai` ili `oauth_token`, broj ANTHROPIC promenljivih je 0. U `nvidia-smi` zapiši koliko memorije kartice već troše drugi procesi.

- [ ] **Step 3: Nedostajuće stavke**

Ako nešto od navedenog nedostaje, napiši korisniku tačne komande za instalaciju (traže `sudo`) i sačekaj. Prijavu `claude auth login` i Tailscale nalog radi korisnik.

- [ ] **Step 4: Commit**

```bash
git add .gitignore docs && git commit -m "docs: design, plan and machine survey"
```

---

### Task 1: Proba — Vexa bot i transkripcija uživo (provere 1 i 4 iz dizajna)

**Files:**
- Create: `tests/fixtures/vexa_transcript.json`, `tests/fixtures/vexa_bots_status.json`, `tests/fixtures/vexa_recordings.json`, `tests/fixtures/vexa_recording_master.json`
- Modify: `docs/spikes.md` (odeljak "Vexa")

**Interfaces:**
- Produces: četiri fixture fajla sa stvarnim odgovorima Vexe. Zadaci 6 i 10 čitaju imena polja iz njih.

- [ ] **Step 1: Instaliraj Vexu**

```bash
git clone --branch v1.0.2 https://github.com/Vexa-ai/vexa.git ~/vexa && cd ~/vexa && make all
```
Expected: ispisan red `API key : vxa_...`. Zapiši ključ u `~/second-brain/.env` kao `SB_VEXA_KEY=` (fajl je van gita).

- [ ] **Step 2: Podigni Whisper jedinicu na kartici**

U `~/vexa/meetings/transcription/deploy`: `cp .env.example .env`, postavi `API_TOKEN=$(openssl rand -hex 32)`, `MODEL_SIZE=large-v3`, `COMPUTE_TYPE=int8`, pa `docker compose up -d --build`.
Run: `curl http://localhost:8083/health`
Expected: uspešan odgovor. U glavnom Vexa `.env` postavi `TRANSCRIPTION_SERVICE_URL=http://<LAN IP mašine>:8083` i `TRANSCRIPTION_SERVICE_TOKEN=<API_TOKEN>`, pa ponovo `make all`.

- [ ] **Step 3: Proveri srpski**

Run: `curl -H "X-API-Key: $SB_VEXA_KEY" http://127.0.0.1:18056/transcription/languages`
Expected: lista sadrži `sr`. Ako ne sadrži, stani i javi korisniku.

- [ ] **Step 4: Pravi poziv**

Korisnik otvori Meet sa besplatnog naloga i da link. Pošalji bota:
```bash
curl -X POST http://127.0.0.1:18056/bots -H "X-API-Key: $SB_VEXA_KEY" -H "Content-Type: application/json" \
  -d '{"platform":"google_meet","native_meeting_id":"<kod>","bot_name":"Beležnik","language":"sr","recording_enabled":true}'
```
Korisnik pusti bota i govori dva minuta na srpskom sa engleskim terminima.

- [ ] **Step 5: Snimi odgovore kao fixture**

Dok poziv traje: `GET /transcripts/google_meet/<kod>` u `vexa_transcript.json`, `GET /bots/status` u `vexa_bots_status.json`. Posle `DELETE /bots/google_meet/<kod>`: `GET /recordings` u `vexa_recordings.json`, `GET /recordings/{id}/master?type=audio` u `vexa_recording_master.json`. Skini zvuk sa `raw_url` u `~/second-brain/data/proba.wav`. Zameni lična imena u fixture fajlovima sa "Klijent" i "Marko".

- [ ] **Step 6: Zapiši nalaze u `docs/spikes.md`**

Zapiši: kašnjenje od izgovorene rečenice do segmenta (cilj: do 10 s), zauzeće memorije kartice iz `nvidia-smi`, da li je `bots/status` prikazivao bota dok je čekao ulazak, ime polja sa vremenom početka snimka, i da li je tekst ćirilicom ili latinicom.
Prolaz: segmenti stižu, zvuk je skinut. Ako ne, stani i javi korisniku (rezerva iz dizajna je Attendee, odluka je korisnikova).

- [ ] **Step 7: Proba limita od 60 minuta (ne blokira dalje zadatke)**

Korisnik jednom ostavi poziv sa botom da traje preko 60 minuta i javi šta se desilo u 55. i 60. minutu. Upiši u `docs/spikes.md`.

- [ ] **Step 8: Commit**

```bash
git add tests/fixtures docs/spikes.md && git commit -m "spike: vexa live transcription works, capture api fixtures"
```

---

### Task 2: Proba — izbor modela za srpski (provera 2)

**Files:**
- Create: `pyproject.toml`, `scripts/compare_models.py`, `sb/__init__.py`, `sb/translit.py`, `tests/test_translit.py`
- Modify: `docs/spikes.md` (odeljak "Model")

**Interfaces:**
- Produces: `to_latin(text: str) -> str` u `sb/translit.py`; vrednosti `SB_FINAL_MODEL` i `SB_FINAL_COMPUTE` u `.env`.

- [ ] **Step 1: Write the failing test**

```python
from sb.translit import to_latin

def test_cyrillic_to_latin():
    assert to_latin("Њујорк, Љубљана и Џез") == "Njujork, Ljubljana i Džez"
    assert to_latin("ERP систем, 400 фактура") == "ERP sistem, 400 faktura"
    assert to_latin("već latinica: čćžšđ") == "već latinica: čćžšđ"
    assert to_latin("") == ""
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]" && pytest tests/test_translit.py -v`
Expected: FAIL, `sb.translit` ne postoji. (`pyproject.toml`: zavisnosti `fastapi`, `uvicorn[standard]`, `httpx`, `faster-whisper`; dev: `pytest`, `pytest-asyncio`; `asyncio_mode = "auto"`.)

- [ ] **Step 3: Implement `to_latin(text: str) -> str` in `sb/translit.py`**

Tabela slovo-u-slovo za srpsku ćirilicu; `Љ`→`Lj`, `Њ`→`Nj`, `Џ`→`Dž` uvek u tom obliku. Ostali znaci prolaze nepromenjeni.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_translit.py -v`
Expected: PASS

- [ ] **Step 5: Napiši `scripts/compare_models.py`**

`python scripts/compare_models.py data/proba.wav --language sr` transkribuje snimak sa `large-v3` i sa `Sagicc/faster-whisper-large-v3-sr` (`WhisperModel(name, device="cuda", compute_type="float16")`, `beam_size=5`, `vad_filter=True`), provlači tekst kroz `to_latin` i upisuje `data/proba.large-v3.txt` i `data/proba.sagicc-sr.txt`, po jedan segment u redu sa vremenom. Ispisuje trajanje obrade i vršno zauzeće memorije kartice za svaki model. Modeli se učitavaju jedan po jedan.

- [ ] **Step 6: Pokreni dok Whisper jedinica iz zadatka 1 radi**

Run: `python scripts/compare_models.py data/proba.wav --language sr`
Expected: oba fajla postoje, bez greške o memoriji. Ako se javi `libcudnn` greška, instaliraj `nvidia-cublas-cu12` i `nvidia-cudnn-cu12` i postavi `LD_LIBRARY_PATH` kako piše u README-u faster-whisper. Ako nema dovoljno memorije sa `float16`, ponovi sa `int8_float16` i to zapiši.

- [ ] **Step 7: Korisnik bira**

Korisnik pročita oba fajla jedan pored drugog i izabere. Upiši izbor i razlog u `docs/spikes.md`, a u `.env` postavi `SB_FINAL_MODEL` i `SB_FINAL_COMPUTE`. Model uživo ostaje `large-v3` u Vexinoj jedinici.

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml sb scripts tests docs/spikes.md && git commit -m "spike: compare whisper models on a real recording, add transliteration"
```

---

### Task 3: Proba — brzina Claudea preko pretplate (provera 3)

**Files:**
- Create: `scripts/claude_latency.py`
- Modify: `docs/spikes.md` (odeljak "Claude")

**Interfaces:**
- Produces: vrednost `SB_CLAUDE_MODEL` u `.env`; potvrđen spisak opcija komande koji koristi zadatak 9.

- [ ] **Step 1: Potvrdi opcije na ovoj verziji**

Run: `claude --help`
Expected: postoje `--output-format`, `--include-partial-messages`, `--tools`, `--allowedTools`, `--system-prompt-file`, `--disable-slash-commands`, `--strict-mcp-config`, `--no-session-persistence`, `--max-turns`. Svaku koja ne postoji zapiši u `docs/spikes.md`; zadatak 9 je tada izostavlja.

- [ ] **Step 2: Napiši `scripts/claude_latency.py`**

Za svaki model iz `sonnet`, `opus`, `haiku` pokreće, iz praznog foldera `data/claude-cwd`, sa okruženjem bez `ANTHROPIC_API_KEY` i `ANTHROPIC_AUTH_TOKEN`:
```
claude -p --model <m> --output-format stream-json --verbose --include-partial-messages
  --tools "" --max-turns 1 --disable-slash-commands --strict-mcp-config --no-session-persistence
  --system-prompt-file <pravila.txt>
```
Upit ide na stdin: oko 1500 reči transkripta iz `data/proba.large-v3.txt` (ponovljenog do te dužine) i zadatak "Daj tačno 3 sledeća pitanja koja treba postaviti klijentu". Meri sekunde do prvog reda sa `.type == "stream_event"` i `.event.delta.type == "text_delta"`, i do reda sa `.type == "result"`. Tri ponavljanja po modelu, ispisuje medijanu.

- [ ] **Step 3: Pokreni i zapiši**

Run: `python scripts/claude_latency.py`
Expected: tabela u `docs/spikes.md`. Posle pokretanja `claude auth status` i dalje pokazuje `claude.ai` ili `oauth_token`.

- [ ] **Step 4: Izaberi model**

Izaberi najjači model čija je medijana do prvog teksta ispod 20 s i upiši ga u `.env` kao `SB_CLAUDE_MODEL`. Ako nijedan nije ispod 20 s, stani i odnesi brojke korisniku.

- [ ] **Step 5: Commit**

```bash
git add scripts docs/spikes.md && git commit -m "spike: measure claude -p latency on subscription login"
```

---

### Task 4: Podešavanja i tipovi

**Files:**
- Create: `sb/config.py`, `sb/models.py`, `.env.example`, `tests/test_config.py`

**Interfaces:**
- Produces:
  - `Settings` (frozen dataclass) sa poljima i podrazumevanim vrednostima: `data_dir=Path("data")`, `knowledge_dir=Path("znanje")`, `vexa_url="http://127.0.0.1:18056"`, `vexa_key=""`, `bot_name="Beležnik"`, `my_names: tuple[str, ...]=()`, `claude_bin="claude"`, `claude_model="sonnet"`, `final_model="large-v3"`, `final_compute="float16"`, `poll_seconds=2.0`, `audio_days=30`, `port=8700`.
  - `load_settings(env: Mapping[str, str]) -> Settings` čita `SB_DATA_DIR`, `SB_KNOWLEDGE_DIR`, `SB_VEXA_URL`, `SB_VEXA_KEY`, `SB_BOT_NAME`, `SB_MY_NAMES` (zarezima), `SB_CLAUDE_BIN`, `SB_CLAUDE_MODEL`, `SB_FINAL_MODEL`, `SB_FINAL_COMPUTE`, `SB_POLL_SECONDS`, `SB_AUDIO_DAYS`, `SB_PORT`.
  - `Segment(id: str, speaker: str, text: str, start: float, end: float, completed: bool)`, frozen; `start`/`end` su epoch sekunde.
  - `CallMeta(id: str, client: str, meet_id: str, language: str, started_at: float, ended_at: float | None, status: str, error: str | None)`; `status` je `"waiting" | "live" | "finalizing" | "done" | "error"`.
  - `Answer(button: str, scope: str, question: str | None, text: str, asked_at: float)`, frozen.

- [ ] **Step 1: Write the failing test**

```python
from sb.config import load_settings

def test_defaults_and_overrides():
    s = load_settings({})
    assert s.bot_name == "Beležnik" and s.port == 8700 and s.audio_days == 30
    assert s.poll_seconds == 2.0 and s.my_names == ()
    s = load_settings({"SB_MY_NAMES": "Marko Marković, Marko", "SB_PORT": "9000"})
    assert s.my_names == ("Marko Marković", "Marko") and s.port == 9000
```

- [ ] **Step 2: Run** `pytest tests/test_config.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** `sb/config.py` i `sb/models.py` po interfejsu iznad; `.env.example` nabraja sve `SB_` promenljive sa podrazumevanim vrednostima i praznim `SB_VEXA_KEY`.
- [ ] **Step 4: Run** `pytest tests/test_config.py -v` — Expected: PASS
- [ ] **Step 5: Commit** `git add -A && git commit -m "add settings and core types"`

---

### Task 5: Arhiva poziva

**Files:**
- Create: `sb/store.py`, `tests/test_store.py`

**Interfaces:**
- Consumes: `Segment`, `CallMeta`, `Answer`.
- Produces: `slugify(text: str) -> str` i klasa `Store(root: Path)` sa metodama:
  - `create_call(client: str, meet_id: str, language: str, now: float) -> CallMeta` — `id` je `YYYYMMDD-HHMM-<slug klijenta>` po lokalnom vremenu, `status="waiting"`.
  - `get_meta(call_id) -> CallMeta`, `update_meta(call_id, **changes) -> CallMeta`
  - `replace_live(call_id, segments: list[Segment]) -> None` (atomski: piše u privremeni fajl pa preimenuje)
  - `set_final(call_id, segments: list[Segment]) -> None`
  - `segments(call_id, kind: str = "best") -> list[Segment]` — `kind` je `"live" | "final" | "best"`; `"best"` vraća konačni ako postoji, inače živi.
  - `append_answer(call_id, answer: Answer) -> None`, `answers(call_id) -> list[Answer]`
  - `list_calls() -> list[CallMeta]` (najnoviji prvi), `calls_for_client(client: str, exclude: str) -> list[CallMeta]` (poređenje po slugu)
  - `audio_path(call_id) -> Path`, `delete_audio(call_id) -> bool`, `delete_call(call_id) -> None`

- [ ] **Step 1: Write the failing tests**

```python
def test_slugify():
    assert slugify("Petrović d.o.o.") == "petrovic-d-o-o"

def test_roundtrip(tmp_path):
    st = Store(tmp_path)
    m = st.create_call("Petrović d.o.o.", "abc-defg-hij", "sr", now=1766845920.0)
    assert m.id.endswith("-petrovic-d-o-o") and m.status == "waiting"
    a = Segment("1", "Klijent", "fakture kucamo ručno", 10.0, 12.0, True)
    b = Segment("2", "Ja", "koliko", 13.0, 14.0, False)
    st.replace_live(m.id, [a, b]); st.replace_live(m.id, [a])
    assert st.segments(m.id, "live") == [a]
    assert st.segments(m.id, "best") == [a]
    f = Segment("f1", "Klijent", "Fakture kucamo ručno.", 10.0, 12.0, True)
    st.set_final(m.id, [f])
    assert st.segments(m.id, "best") == [f] and st.segments(m.id, "live") == [a]

def test_answers_clients_delete(tmp_path):
    st = Store(tmp_path)
    one = st.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    two = st.create_call("petrovic", "abc-defg-hik", "sr", now=1766932320.0)
    st.create_call("Jovanović", "abc-defg-hil", "sr", now=1766932380.0)
    st.append_answer(one.id, Answer("pitanja", "5min", None, "1. ...", 1766846000.0))
    assert st.answers(one.id)[0].button == "pitanja"
    assert [c.id for c in st.calls_for_client("Petrović", exclude=two.id)] == [one.id]
    assert st.list_calls()[0].client == "Jovanović"
    st.audio_path(one.id).write_bytes(b"x")
    assert st.delete_audio(one.id) is True and st.delete_audio(one.id) is False
    st.delete_call(one.id)
    assert one.id not in [c.id for c in st.list_calls()]
```

- [ ] **Step 2: Run** `pytest tests/test_store.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** `sb/store.py`. `meta.json` je JSON objekat; `live.jsonl`, `final.jsonl`, `answers.jsonl` imaju po jedan JSON objekat u redu.
- [ ] **Step 4: Run** `pytest tests/test_store.py -v` — Expected: PASS
- [ ] **Step 5: Commit** `git add -A && git commit -m "add file-based call archive"`

---

### Task 6: Vexa klijent

**Files:**
- Create: `sb/vexa.py`, `tests/test_vexa.py`

**Interfaces:**
- Consumes: `Segment`; fixture fajlovi iz zadatka 1.
- Produces:
  - `parse_meet_id(text: str) -> str` — vraća kod oblika `abc-defg-hij`; inače `ValueError("Ovo nije Google Meet link")`.
  - `class VexaError(Exception)`
  - `class VexaClient(base_url: str, api_key: str, transport: httpx.AsyncBaseTransport | None = None)`:
    - `async start_bot(meet_id: str, bot_name: str, language: str) -> None` — `POST /bots` sa telom `{"platform":"google_meet","native_meeting_id":meet_id,"bot_name":bot_name,"language":language,"recording_enabled":true}`
    - `async stop_bot(meet_id: str) -> None` — `DELETE /bots/google_meet/{meet_id}`
    - `async transcript(meet_id: str) -> list[Segment]` — `GET /transcripts/google_meet/{meet_id}`; `Segment.id` je `segment_id`, `start`/`end` iz `start`/`end`
    - `async is_running(meet_id: str) -> bool` — `GET /bots/status`, traži `meet_id` u listi `running`
    - `async download_audio(meet_id: str, dest: Path) -> float | None` — preko `/recordings`, `/recordings/{id}/master?type=audio` i `raw_url`; vraća epoch početka snimka, ili `None` ako snimka nema
    - `async healthy() -> bool`
  - Svaki zahtev nosi zaglavlje `X-API-Key`. Odgovor 4xx/5xx i mrežna greška postaju `VexaError`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("text", [
    "abc-defg-hij", "https://meet.google.com/abc-defg-hij",
    "  https://meet.google.com/abc-defg-hij?authuser=0&hs=179  ", "meet.google.com/abc-defg-hij",
])
def test_parse_ok(text):
    assert parse_meet_id(text) == "abc-defg-hij"

@pytest.mark.parametrize("text", ["", "https://meet.google.com/lookup/xyz", "https://zoom.us/j/123", "abc-defg"])
def test_parse_bad(text):
    with pytest.raises(ValueError, match="Ovo nije Google Meet link"):
        parse_meet_id(text)

async def test_start_bot_request():
    seen = {}
    def handler(req):
        seen["key"] = req.headers["X-API-Key"]; seen["body"] = json.loads(req.content)
        return httpx.Response(201, json={"id": 1})
    c = VexaClient("http://v", "vxa_k", transport=httpx.MockTransport(handler))
    await c.start_bot("abc-defg-hij", "Beležnik", "sr")
    assert seen["key"] == "vxa_k"
    assert seen["body"] == {"platform": "google_meet", "native_meeting_id": "abc-defg-hij",
                            "bot_name": "Beležnik", "language": "sr", "recording_enabled": True}

async def test_transcript_parses_fixture():
    body = json.loads(Path("tests/fixtures/vexa_transcript.json").read_text())
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    segs = await c.transcript("abc-defg-hij")
    assert len(segs) == len(body["segments"])
    assert segs[0].text == body["segments"][0]["text"] and segs[0].end >= segs[0].start

async def test_errors_become_vexa_error():
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(VexaError):
        await c.transcript("abc-defg-hij")

async def test_no_recording_returns_none(tmp_path):
    # EMPTY = odgovor oblika kao vexa_recordings.json, ali bez ijednog snimka
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=EMPTY)))
    assert await c.download_audio("abc-defg-hij", tmp_path / "a.wav") is None
```
Dodaj i `test_is_running_reads_fixture` nad `vexa_bots_status.json` i `test_download_audio_from_fixtures` nad dva fixture fajla za snimke; oba potvrđuju vrednosti koje su u fixture fajlovima.

- [ ] **Step 2: Run** `pytest tests/test_vexa.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** `sb/vexa.py`. Imena polja za status i snimke čitaj iz fixture fajlova; početak snimka je polje zabeleženo u `docs/spikes.md`.
- [ ] **Step 4: Run** `pytest tests/test_vexa.py -v` — Expected: PASS
- [ ] **Step 5: Commit** `git add -A && git commit -m "add vexa client and meet link parsing"`

---

### Task 7: Povlačenje transkripta uživo

**Files:**
- Create: `sb/poller.py`, `tests/test_poller.py`

**Interfaces:**
- Consumes: `Store`, `VexaClient`, `to_latin`, `Settings.my_names`, `Settings.poll_seconds`.
- Produces:
  - `class Hub`: `subscribe(call_id: str) -> asyncio.Queue[dict]`, `unsubscribe(call_id, queue)`, `publish(call_id: str, event: dict) -> None`
  - `label_speaker(name: str, my_names: tuple[str, ...]) -> str` — `"Ja"` za moja imena (bez razlike u veličini slova), `"Nepoznat"` za prazno, inače ime
  - `diff_segments(old: list[Segment], new: list[Segment]) -> tuple[list[Segment], list[str]]` — (dodati ili izmenjeni, uklonjeni id-jevi)
  - `limit_warning(elapsed_s: float) -> bool` — `True` od 3000 s (50. minut)
  - `async poll_once(call_id, store, vexa, hub, my_names, now: float) -> str` — vraća novi status poziva
  - `async run_poller(call_id, store, vexa, hub, settings, on_ended: Callable[[str], Awaitable[None]], clock=time.time, sleep=asyncio.sleep) -> None`
- Događaji koje `poll_once` objavljuje: `{"type":"segments","changed":[...],"removed":[...]}` i `{"type":"status","status":...,"text":...,"elapsed_s":...,"limit_warning":bool}`.
- Tekst statusa (tačno): `waiting` → "Beležnik čeka da ga pustite u poziv"; `live` → "Beležnik u pozivu"; greška Vexe → "Transkripcija trenutno ne radi. Poziv se nastavlja normalno." (status poziva ostaje kakav je bio, povlačenje se nastavlja); nije pušten 16 minuta → status `error`, "Beležnik nije pušten u poziv".

- [ ] **Step 1: Write the failing tests**

```python
def test_label_speaker():
    assert label_speaker("marko marković", ("Marko Marković",)) == "Ja"
    assert label_speaker("", ()) == "Nepoznat" and label_speaker("Ana", ()) == "Ana"

def test_diff():
    a, b = Segment("1","K","a",1,2,True), Segment("2","K","b",3,4,False)
    b2 = Segment("2","K","b duže",3,5,True)
    assert diff_segments([a, b], [a, b2]) == ([b2], [])
    assert diff_segments([a, b], [a]) == ([], ["2"])

def test_limit_warning():
    assert limit_warning(2999) is False and limit_warning(3000) is True

async def test_poll_once_stores_latin_labelled(tmp_path):
    # FakeVexa.transcript vraća Segment("1","marko","Ћао, ERP",10,11,True); is_running True
    status = await poll_once(call.id, store, fake, hub, ("Marko",), now=call.started_at + 5)
    assert status == "live"
    assert store.segments(call.id, "live") == [Segment("1","Ja","Ćao, ERP",10,11,True)]
    assert q.get_nowait()["type"] == "segments"

async def test_vexa_error_keeps_call_alive(tmp_path):
    # FakeVexa.transcript baca VexaError
    status = await poll_once(call.id, store, failing, hub, (), now=call.started_at + 5)
    assert status == "waiting"
    assert "Poziv se nastavlja normalno" in q.get_nowait()["text"]

async def test_never_admitted_becomes_error(tmp_path):
    # is_running False, nema segmenata, prošlo 16 min
    assert await poll_once(call.id, store, idle, hub, (), now=call.started_at + 960) == "error"

async def test_run_poller_calls_on_ended_once(tmp_path):
    # is_running: True, True, False, False -> posle dva uzastopna False zove on_ended(call.id) i staje
    assert ended == [call.id] and store.get_meta(call.id).ended_at is not None
```

- [ ] **Step 2: Run** `pytest tests/test_poller.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** `sb/poller.py`. Poziv se smatra završenim kad je bio `live`, a `is_running` dva puta zaredom vrati `False`.
- [ ] **Step 4: Run** `pytest tests/test_poller.py -v` — Expected: PASS
- [ ] **Step 5: Commit** `git add -A && git commit -m "add live transcript poller and event hub"`

---

### Task 8: Znanje i sastavljanje upita

**Files:**
- Create: `sb/knowledge.py`, `sb/prompts.py`, `tests/test_prompts.py`

**Interfaces:**
- Consumes: `Segment`, `CallMeta`, `slugify`.
- Produces:
  - `load_knowledge(dir: Path) -> str` — svi `*.md` iz korena foldera, po abecedi, svaki pod naslovom `## <ime fajla>`; prazan string ako foldera nema
  - `load_brief(dir: Path, client: str) -> str | None` — `klijenti/<slug>.md`
  - `Button(id: str, label: str, task: str, live: bool, web: bool, max_words: int)` i `BUTTONS: dict[str, Button]`
  - `SYSTEM_RULES: str`
  - `select_scope(segments: list[Segment], scope: str, now: float) -> list[Segment]` — samo `completed`; `"5min"` = `end >= now - 300`, `"ceo"` = svi
  - `format_transcript(segments: list[Segment]) -> str` — red po segmentu: `[HH:MM] Govornik: tekst`, lokalno vreme
  - `build_prompt(button_id: str, segments: list[Segment], knowledge: str, brief: str | None, question: str | None, earlier: list[tuple[CallMeta, list[Segment]]]) -> str`

Dugmad (tačan tekst):

| id | label | live | web | max_words | task |
|---|---|---|---|---|---|
| `pitanja` | Pitanja | da | ne | 180 | Daj tačno 3 sledeća pitanja koja treba postaviti klijentu, najvažnije prvo, svako u jednoj rečenici. |
| `paziti` | Na šta paziti | da | ne | 180 | Navedi do 4 stvari na koje treba paziti: rizike, nejasnoće i protivrečnosti u onome što je klijent rekao. |
| `skica` | Skica | da | ne | 180 | Daj grubu skicu rešenja u najviše 6 koraka pod naslovom "Skica (pretpostavka)". Ispod nabroj pretpostavke na kojima počiva. |
| `cinjenice` | Činjenice | da | da | 180 | Pronađi na internetu do 3 korisne, proverljive činjenice o temi o kojoj se trenutno govori. Uz svaku navedi izvor (URL). |
| `svoje` | (polje za pitanje) | da | ne | 180 | Odgovori na pitanje korisnika: {question} |
| `rezime` | Rezime | ne | ne | 500 | Napiši rezime poziva: ko je klijent, šta mu treba, brojke koje je pomenuo, šta je dogovoreno i koja su pitanja ostala otvorena. |
| `predlog` | Predlog arhitekture | ne | ne | 500 | Napiši predlog arhitekture rešenja po koracima, sa pretpostavkama i spiskom stavki koje treba proveriti pre ponude. |
| `mejl` | Follow-up mejl | ne | ne | 500 | Napiši nacrt follow-up mejla klijentu: zahvalnost, šta smo razumeli, sledeći koraci, pitanja na koja čekamo odgovor. |

`SYSTEM_RULES` (tačan tekst):
```
Ti si pomoćnik u prodajnom razgovoru. Odgovaraš na srpskom, latinicom.
1. Počni odeljkom "Klijent je rekao:" sa najviše 3 doslovna citata iz transkripta, svaki sa vremenom u zagradi.
2. Sve što ne potiče iz transkripta ili iz priloženog znanja označi rečju PROVERITI.
3. Ne izmišljaj činjenice o konkretnim proizvodima, API-jima, cenama ili rokovima.
4. Skicu rešenja uvek označi kao pretpostavku i nabroj pretpostavke.
5. Drži se ograničenja dužine navedenog u zadatku.
```

Redosled delova u `build_prompt`: `# Znanje`, `# Brief o klijentu` (ako postoji), `# Raniji pozivi` (ako ih ima, svaki sa datumom), `# Transkript`, `# Zadatak` (task + "Najviše {max_words} reči.").

- [ ] **Step 1: Write the failing tests**

```python
def test_buttons_table():
    assert set(BUTTONS) == {"pitanja","paziti","skica","cinjenice","svoje","rezime","predlog","mejl"}
    assert [b.id for b in BUTTONS.values() if b.web] == ["cinjenice"]
    assert BUTTONS["rezime"].live is False and BUTTONS["rezime"].max_words == 500

def test_select_scope():
    old = Segment("1","Klijent","staro",1000,1010,True)
    new = Segment("2","Klijent","novo",1500,1510,True)
    draft = Segment("3","Klijent","nacrt",1590,1595,False)
    assert select_scope([old,new,draft], "5min", now=1600) == [new]
    assert select_scope([old,new,draft], "ceo", now=1600) == [old,new]

def test_build_prompt_parts():
    seg = Segment("1","Klijent","fakture kucamo ručno",1766845800.0,1766845805.0,True)
    p = build_prompt("pitanja", [seg], "## usluge.md\nIntegracije", "Firma Petrović, 20 zaposlenih", None, [])
    assert p.index("# Znanje") < p.index("# Brief o klijentu") < p.index("# Transkript") < p.index("# Zadatak")
    assert "] Klijent: fakture kucamo ručno" in p and "Najviše 180 reči." in p
    assert "# Raniji pozivi" not in p
    q = build_prompt("svoje", [seg], "", None, "Koji ERP koriste?", [])
    assert "Koji ERP koriste?" in q and "# Brief o klijentu" not in q

def test_knowledge(tmp_path):
    (tmp_path/"usluge.md").write_text("A"); (tmp_path/"klijenti").mkdir()
    (tmp_path/"klijenti"/"petrovic-d-o-o.md").write_text("B")
    assert load_knowledge(tmp_path) == "## usluge.md\nA"
    assert load_brief(tmp_path, "Petrović d.o.o.") == "B" and load_brief(tmp_path, "Niko") is None
    assert load_knowledge(tmp_path/"nema") == ""
```

- [ ] **Step 2: Run** `pytest tests/test_prompts.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** `sb/knowledge.py` i `sb/prompts.py` po tabeli i tekstu iznad.
- [ ] **Step 4: Run** `pytest tests/test_prompts.py -v` — Expected: PASS
- [ ] **Step 5: Commit** `git add -A && git commit -m "add knowledge loading and prompt assembly"`

---

### Task 9: Claude preko `claude -p`

**Files:**
- Create: `sb/brain.py`, `scripts/ask_once.py`, `tests/test_brain.py`, `tests/fake_claude.sh`

**Interfaces:**
- Consumes: `Settings.claude_bin`, `Settings.claude_model`, `Settings.data_dir`, `Button`, `SYSTEM_RULES`.
- Produces:
  - `class BrainError(Exception)`
  - `claude_argv(settings: Settings, button: Button, system_file: Path) -> list[str]`
  - `clean_env(env: Mapping[str, str]) -> dict[str, str]` — bez `ANTHROPIC_API_KEY` i `ANTHROPIC_AUTH_TOKEN`
  - `parse_line(line: str) -> tuple[str, str] | None` — `("delta", tekst)`, `("done", ceo tekst)`, `("error", poruka)`, ili `None` za ostale redove
  - `async stream_answer(settings: Settings, button: Button, prompt: str) -> AsyncIterator[str]` — daje delove teksta; `BrainError` kad rezultat ima `is_error: true`, kad proces izađe sa greškom bez rezultata, ili kad istekne vreme
- Komanda: `[bin, "-p", "--model", model, "--output-format", "stream-json", "--verbose", "--include-partial-messages", "--disable-slash-commands", "--strict-mcp-config", "--no-session-persistence", "--system-prompt-file", str(system_file)]`, zatim za dugme bez interneta `["--tools", "", "--max-turns", "1"]`, a za dugme sa internetom `["--tools", "WebSearch", "--allowedTools", "WebSearch", "--max-turns", "6"]`. Opcije koje je zadatak 3 zabeležio kao nepostojeće se izostavljaju.
- Upit ide na stdin. Radni folder je `data_dir / "claude-cwd"` (prazan). Vreme: 90 s za dugmad bez interneta sa `live=True`, 180 s za ostala.

- [ ] **Step 1: Write the failing tests**

```python
def test_argv_no_tools():
    argv = claude_argv(S, BUTTONS["pitanja"], Path("/x/rules.txt"))
    assert argv[:2] == ["claude", "-p"] and "--bare" not in argv
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--max-turns") + 1] == "1"

def test_argv_web_only_for_cinjenice():
    argv = claude_argv(S, BUTTONS["cinjenice"], Path("/x/rules.txt"))
    assert argv[argv.index("--tools") + 1] == "WebSearch"
    assert argv[argv.index("--allowedTools") + 1] == "WebSearch"

def test_clean_env():
    assert clean_env({"ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "t", "PATH": "/bin"}) == {"PATH": "/bin"}

def test_parse_line():
    d = '{"type":"stream_event","event":{"delta":{"type":"text_delta","text":"Zdravo"}}}'
    assert parse_line(d) == ("delta", "Zdravo")
    assert parse_line('{"type":"result","is_error":false,"result":"Zdravo svima"}') == ("done", "Zdravo svima")
    assert parse_line('{"type":"result","is_error":true,"result":"Usage limit reached"}') == ("error", "Usage limit reached")
    assert parse_line('{"type":"system","subtype":"init"}') is None and parse_line("nije json") is None

async def test_stream_answer_with_fake_binary(tmp_path):
    # tests/fake_claude.sh čita stdin i ispisuje dva delta reda i jedan result red
    s = replace(S, claude_bin=str(FAKE), data_dir=tmp_path)
    assert [c async for c in stream_answer(s, BUTTONS["pitanja"], "upit")] == ["Zdra", "vo"]

async def test_error_result_raises(tmp_path):
    # FAKE_MODE=error: ispisuje result sa is_error true
    with pytest.raises(BrainError, match="Usage limit reached"):
        [c async for c in stream_answer(s_err, BUTTONS["pitanja"], "upit")]

async def test_crash_without_result_raises(tmp_path):
    # FAKE_MODE=crash: exit 1 bez ispisa
    with pytest.raises(BrainError):
        [c async for c in stream_answer(s_crash, BUTTONS["pitanja"], "upit")]
```

- [ ] **Step 2: Run** `pytest tests/test_brain.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** `sb/brain.py`. `asyncio.create_subprocess_exec` sa `env=clean_env(os.environ)`; `SYSTEM_RULES` se upisuje u `data_dir/"rules.txt"` pre poziva.
- [ ] **Step 4: Run** `pytest tests/test_brain.py -v` — Expected: PASS
- [ ] **Step 5: Ručna provera na pravom Claudeu**

`scripts/ask_once.py <button_id>` čita upit sa stdin-a, učitava `Settings` iz okruženja i ispisuje delove iz `stream_answer` kako stižu.
Run: `printf '# Transkript\n[14:30] Klijent: fakture kucamo ručno\n# Zadatak\nDaj tačno 3 sledeća pitanja.\n' | python scripts/ask_once.py pitanja`
Expected: tekst na srpskom koji počinje sa "Klijent je rekao:".

- [ ] **Step 6: Commit** `git add -A && git commit -m "add claude -p runner with streaming and error handling"`

---

### Task 10: Konačan transkript posle poziva

**Files:**
- Create: `sb/secondpass.py`, `tests/test_secondpass.py`

**Interfaces:**
- Consumes: `Store`, `VexaClient.download_audio`, `to_latin`, `Settings.final_model`, `Settings.final_compute`.
- Produces:
  - `assign_speakers(final: list[Segment], live: list[Segment]) -> list[Segment]` — svakom konačnom segmentu daje govornika živog segmenta sa najvećim vremenskim preklapanjem; `"Nepoznat"` ako preklapanja nema
  - `transcribe_file(wav: Path, model: str, compute: str, language: str | None, base_epoch: float) -> list[Segment]` — faster-whisper, `beam_size=5`, `vad_filter=True`; `start`/`end` su `base_epoch` + pomak; `id` je `f"f{n}"`; `language=None` za `auto`
  - `async finalize_call(call_id: str, store: Store, vexa: VexaClient, settings: Settings, transcribe=transcribe_file) -> None`
- Ponašanje `finalize_call`: status `finalizing`; skine zvuk; ako zvuka nema, konačan transkript su završeni živi segmenti; inače transkribuje u posebnoj niti (`asyncio.to_thread`), preslovi, dodeli govornike, upiše; status `done`. Greška u bilo kom koraku: konačan transkript su završeni živi segmenti, status `done`, `error` nosi poruku.

- [ ] **Step 1: Write the failing tests**

```python
def test_assign_speakers_by_overlap():
    live = [Segment("1","Klijent","a",100,110,True), Segment("2","Ja","b",110,120,True)]
    final = [Segment("f1","","A",101,109,True), Segment("f2","","B",108,119,True), Segment("f3","","C",300,305,True)]
    assert [s.speaker for s in assign_speakers(final, live)] == ["Klijent", "Ja", "Nepoznat"]

async def test_finalize_without_audio_uses_live(tmp_path):
    # FakeVexa.download_audio vraća None; živi: jedan completed, jedan nacrt
    await finalize_call(call.id, store, fake, S, transcribe=boom)
    assert store.segments(call.id, "final") == [completed_seg]
    assert store.get_meta(call.id).status == "done"

async def test_finalize_with_audio(tmp_path):
    # download_audio vraća 100.0; transcribe vraća Segment("f1","","Ћао",101,109,True)
    await finalize_call(call.id, store, fake, S, transcribe=fake_transcribe)
    assert store.segments(call.id, "final") == [Segment("f1","Klijent","Ćao",101,109,True)]

async def test_finalize_survives_transcribe_error(tmp_path):
    await finalize_call(call.id, store, fake, S, transcribe=boom)
    m = store.get_meta(call.id)
    assert m.status == "done" and m.error and store.segments(call.id, "final") == [completed_seg]
```

- [ ] **Step 2: Run** `pytest tests/test_secondpass.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** `sb/secondpass.py`. Model se učitava unutar `transcribe_file` i oslobađa po završetku, da kartica ostane slobodna za sledeći poziv.
- [ ] **Step 4: Run** `pytest tests/test_secondpass.py -v` — Expected: PASS
- [ ] **Step 5: Provera na kartici**

Run: `python -c "from pathlib import Path;from sb.secondpass import transcribe_file;print(transcribe_file(Path('data/proba.wav'),'large-v3','float16','sr',0.0)[:3])"`
Expected: tri segmenta sa tekstom na srpskom, bez greške o memoriji dok Vexina jedinica radi.

- [ ] **Step 6: Commit** `git add -A && git commit -m "add post-call final transcript with speaker assignment"`

---

### Task 11: Brisanje starog zvuka

**Files:**
- Create: `sb/retention.py`, `tests/test_retention.py`

**Interfaces:**
- Consumes: `Store`.
- Produces: `purge_old_audio(store: Store, now: float, days: int) -> list[str]` — briše zvuk poziva čiji je `ended_at` stariji od `days` dana; vraća id-jeve poziva kojima je zvuk obrisan. Transkripti i odgovori ostaju.

- [ ] **Step 1: Write the failing test**

```python
def test_purge(tmp_path):
    st = Store(tmp_path); day = 86400
    old = st.create_call("A", "abc-defg-hij", "sr", now=0); st.update_meta(old.id, ended_at=100.0)
    new = st.create_call("B", "abc-defg-hik", "sr", now=29 * day); st.update_meta(new.id, ended_at=29.5 * day)
    live = st.create_call("C", "abc-defg-hil", "sr", now=31 * day)
    for c in (old, new, live): st.audio_path(c.id).write_bytes(b"x")
    st.replace_live(old.id, [Segment("1","K","t",1,2,True)])
    assert purge_old_audio(st, now=31 * day, days=30) == [old.id]
    assert not st.audio_path(old.id).exists() and st.audio_path(new.id).exists() and st.audio_path(live.id).exists()
    assert st.segments(old.id, "live") != []
```

- [ ] **Step 2: Run** `pytest tests/test_retention.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** `sb/retention.py`.
- [ ] **Step 4: Run** `pytest tests/test_retention.py -v` — Expected: PASS
- [ ] **Step 5: Commit** `git add -A && git commit -m "add 30-day audio retention"`

---

### Task 12: HTTP rute i SSE

**Files:**
- Create: `sb/app.py`, `tests/test_app.py`

**Interfaces:**
- Consumes: sve iz zadataka 4–11.
- Produces: `create_app(settings, store, vexa, hub, brain=stream_answer, finalize=finalize_call, auth_status=claude_auth_status) -> FastAPI` i `app = create_app_from_env()` na nivou modula.

| Ruta | Ponašanje |
|---|---|
| `POST /api/calls` `{meet_link, client, language}` | Proveri link, pošalji bota, napravi poziv, pokreni povlačenje. 201 `{call_id}`. Loš link ili prazan klijent: 422 sa porukom. Drugi poziv već traje: 409 "Već postoji poziv u toku". Greška Vexe: 502 "Beležnik nije poslat: ...", poziv se ne pravi. |
| `POST /api/calls/{id}/stop` | Zaustavi bota. 200. |
| `GET /api/calls` | Lista poziva, najnoviji prvi. |
| `GET /api/calls/{id}` | `{meta, segments (best), answers, earlier: [{id, started_at}]}` |
| `DELETE /api/calls/{id}` | Briše ceo poziv. 204. Poziv u toku: 409. |
| `GET /api/calls/{id}/events` | SSE: događaji iz `Hub`-a. |
| `POST /api/calls/{id}/ask` `{button, scope, question, include_earlier}` | SSE tok: `delta` po delu teksta, zatim `done` ili `error`. Po uspehu upisuje `Answer`. |
| `GET /api/calls/{id}/prompt?button=&scope=&question=&include_earlier=` | Vraća `SYSTEM_RULES` + prazan red + sastavljen upit kao običan tekst (za "Kopiraj za Claude"). |
| `GET /api/health` | `{vexa: bool, claude: <authMethod>, call_in_progress: bool}` |
| `GET /` | `sb/static/index.html` |

Pravila za `ask`: dugme sa `live=False` dozvoljeno je samo kad je status `done`, inače 409 "Dostupno posle poziva"; ta dugmad uvek koriste ceo poziv. `include_earlier` važi samo za dugmad sa `live=False`. Nema završenih segmenata u opsegu: 200 sa jednim događajem `error` i tekstom "Još nema transkripta", Claude se ne poziva. Jedan odgovor u isto vreme po pozivu: drugi zahtev dobija 409 "Odgovor je u toku". `BrainError`: događaj `error` sa porukom, odgovor se ne upisuje.

Kad povlačenje javi kraj poziva (`on_ended`), pokreće se `finalize` za taj poziv u pozadini.

Pri pokretanju aplikacije: nastavi povlačenje za svaki poziv sa statusom `waiting` ili `live`; pokreni `finalize` za svaki sa statusom `finalizing`; pokreni `purge_old_audio` odmah i zatim na svaka 24 sata.

`claude_auth_status(settings) -> str` pokreće `claude auth status` sa `clean_env` i vraća `authMethod`, ili `"none"` pri grešci.

- [ ] **Step 1: Write the failing tests** (FastAPI `TestClient`, lažni `vexa`, `brain`, `finalize`, `auth_status`)

```python
def test_create_call_and_bad_link(client, fake_vexa):
    r = client.post("/api/calls", json={"meet_link": "https://zoom.us/j/1", "client": "P", "language": "sr"})
    assert r.status_code == 422 and "Ovo nije Google Meet link" in r.text and fake_vexa.started == []
    r = client.post("/api/calls", json={"meet_link": "https://meet.google.com/abc-defg-hij?authuser=0", "client": "Petrović", "language": "sr"})
    assert r.status_code == 201 and fake_vexa.started == [("abc-defg-hij", "Beležnik", "sr")]
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hik", "client": "X", "language": "sr"})
    assert r.status_code == 409

def test_vexa_down_creates_nothing(client, failing_vexa):
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "P", "language": "sr"})
    assert r.status_code == 502 and client.get("/api/calls").json() == []

def test_ask_without_transcript_skips_claude(client, call_id, fake_brain):
    r = client.post(f"/api/calls/{call_id}/ask", json={"button": "pitanja", "scope": "5min"})
    assert "Još nema transkripta" in r.text and fake_brain.calls == []

def test_ask_streams_and_saves(client, call_with_segments, fake_brain):
    r = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "ceo"})
    assert "event: delta" in r.text and "event: done" in r.text
    assert client.get(f"/api/calls/{call_with_segments}").json()["answers"][0]["button"] == "pitanja"

def test_second_ask_while_first_runs_gets_409(client, call_with_segments, slow_brain):
    # prvi zahtev drži tok otvorenim u drugoj niti
    assert second.status_code == 409 and "Odgovor je u toku" in second.text

def test_brain_error_not_saved(client, call_with_segments, failing_brain):
    r = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "ceo"})
    assert "event: error" in r.text and "Usage limit reached" in r.text
    assert client.get(f"/api/calls/{call_with_segments}").json()["answers"] == []

def test_post_call_button_only_when_done(client, call_with_segments):
    r = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "rezime", "scope": "ceo"})
    assert r.status_code == 409 and "Dostupno posle poziva" in r.text

def test_prompt_endpoint_for_copy(client, call_with_segments):
    t = client.get(f"/api/calls/{call_with_segments}/prompt", params={"button": "pitanja", "scope": "ceo"}).text
    assert t.startswith("Ti si pomoćnik u prodajnom razgovoru.") and "# Transkript" in t

def test_startup_resumes_live_calls(tmp_path):
    # u arhivi postoji poziv sa statusom "live"; posle create_app i startup-a povlačenje je pokrenuto za njega
    assert started_pollers == [live_call.id]

def test_delete_and_health(client, done_call):
    assert client.delete(f"/api/calls/{done_call}").status_code == 204
    assert client.get("/api/health").json() == {"vexa": True, "claude": "claude.ai", "call_in_progress": False}
```

- [ ] **Step 2: Run** `pytest tests/test_app.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** `sb/app.py`.
- [ ] **Step 4: Run** `pytest -v` — Expected: svi testovi PASS
- [ ] **Step 5: Commit** `git add -A && git commit -m "add http api, sse streams and startup recovery"`

---

### Task 13: Panel

**Files:**
- Create: `sb/static/index.html`, `sb/static/app.js`, `sb/static/style.css`, `tests/test_static.py`

**Interfaces:**
- Consumes: rute iz zadatka 12.

Raspored je onaj iz skice u dizajnu (odeljak 7). Na ekranu užem od 800 px delovi idu jedan ispod drugog: zaglavlje, dugmad i odgovor, transkript.

Tekst u panelu (tačno):
- Polje `Link poziva`, polje `Klijent` (sa predlozima iz ranijih poziva), izbor `Jezik`: `Srpski` (podrazumevano), `Engleski`, `Automatski`; dugme `Pošalji beležnika`; dugme `Završi`.
- Posle slanja bota, dok se ne pojavi prvi segment: `Recite klijentu da se razgovor transkribuje.`
- Naslovi: `Transkript uživo`, `Second brain`; opseg `poslednjih 5 min` (podrazumevano) i `ceo poziv`.
- Dugmad po `label` iz zadatka 8; polje `Svoje pitanje`.
- `Kopiraj za Claude`; posle kopiranja `Kopirano`.
- Posle poziva: `Rezime`, `Predlog arhitekture`, `Follow-up mejl`, i polje za potvrdu `Uključi ranije pozive sa ovim klijentom` (vidljivo samo kad ih ima).
- `Raniji pozivi`; uz svaki `Obriši` sa potvrdom `Obrisati ceo poziv? Ovo se ne može vratiti.`
- Upozorenje kad stigne `limit_warning`: `Poziv traje 50 minuta. Na besplatnom Google nalogu prekida se u 60.`
- Kad `/api/health` vrati `claude` različito od `claude.ai` i `oauth_token`: `Claude nije prijavljen pretplatom. Dugmad neće raditi; koristite "Kopiraj za Claude".`

Ponašanje:
- Transkript stiže preko `EventSource`; nacrti (`completed: false`) su sivi; lista se sama pomera na dno osim kad korisnik skroluje naviše.
- Uz transkript stoji sat trajanja poziva.
- Odgovor se ispisuje kako stiže (`fetch` + čitanje toka). Dok stiže, dugmad su onemogućena.
- Greška iz toka prikazuje se crvenim tekstom iznad dugmeta `Kopiraj za Claude`.
- `Kopiraj za Claude` povlači `/prompt` i stavlja tekst u clipboard; ako clipboard nije dostupan, prikazuje tekst u označenom polju za ručno kopiranje.
- Klik na raniji poziv otvara ga u istom prikazu, sa konačnim transkriptom i sačuvanim odgovorima.
- Tekst odgovora i transkripta ubacuje se kao tekst (`textContent`), nikad kao HTML.

- [ ] **Step 1: Write the failing test**

```python
def test_index_served_with_labels(client):
    html = client.get("/").text
    for label in ["Pošalji beležnika", "Transkript uživo", "Second brain", "poslednjih 5 min",
                  "ceo poziv", "Kopiraj za Claude", "Raniji pozivi"]:
        assert label in html
    assert client.get("/static/app.js").status_code == 200

def test_no_inner_html_for_content():
    assert "innerHTML" not in Path("sb/static/app.js").read_text()
```

- [ ] **Step 2: Run** `pytest tests/test_static.py -v` — Expected: FAIL
- [ ] **Step 3: Implement** tri fajla po opisu iznad.
- [ ] **Step 4: Run** `pytest -v` — Expected: PASS
- [ ] **Step 5: Provera u browseru**

Run: `uvicorn sb.app:app --host 127.0.0.1 --port 8700`, otvori `http://127.0.0.1:8700`.
Expected: raspored odgovara skici; na širini 400 px delovi su jedan ispod drugog; loš link daje poruku ispod polja.

- [ ] **Step 6: Commit** `git add -A && git commit -m "add panel ui"`

---

### Task 14: Puštanje u rad i prijemna provera

**Files:**
- Create: `deploy/second-brain.service`, `README.md`, `znanje/usluge.md`, `znanje/playbook-erp.md`, `znanje/playbook-crm.md`, `znanje/playbook-ecommerce.md`, `znanje/klijenti/_primer.md`

- [ ] **Step 1: Šabloni za folder sa znanjem**

`usluge.md`: naslovi `Šta nudimo`, `Šta ne radimo`, `Kako naplaćujemo`, `Reference`, svaki sa redom `(popuniti)`. Svaki `playbook-*.md`: naslovi `Pitanja koja uvek postavljamo` (5–8 opštih pitanja za tu temu), `Česti rizici`, `Tipična rešenja`. `klijenti/_primer.md`: naslovi `Firma`, `Čime se bave`, `Šta znamo pre poziva`, `Cilj poziva`. Sadržaj koji napišeš označi kao polazni; pravi sadržaj piše korisnik.

- [ ] **Step 2: Servis**

`deploy/second-brain.service` (user servis): `WorkingDirectory=%h/second-brain`, `EnvironmentFile=%h/second-brain/.env`, `ExecStart=%h/second-brain/.venv/bin/uvicorn sb.app:app --host 127.0.0.1 --port 8700`, `Restart=on-failure`.
```bash
mkdir -p ~/.config/systemd/user && cp deploy/second-brain.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now second-brain && loginctl enable-linger "$USER"
```
Run: `curl -s http://127.0.0.1:8700/api/health`
Expected: `"vexa": true` i `"claude": "claude.ai"` ili `"oauth_token"`. Proveri da `.env` ne sadrži `ANTHROPIC_API_KEY`.

- [ ] **Step 3: Pristup sa drugih uređaja**

Korisnik instalira Tailscale na Linux mašini, telefonu i laptopu i prijavi se. Zatim: `tailscale serve --bg 8700` (proveri sintaksu sa `tailscale serve --help`).
Expected: `tailscale serve status` pokazuje HTTPS adresu; panel se otvara sa telefona na toj adresi.

- [ ] **Step 4: README**

Sadrži: kako se pokreće poziv (5 koraka iz dizajna), rečenicu za klijenta ("Ovaj razgovor se transkribuje radi beleški, da li je to u redu?"), gde je folder sa znanjem i kako se dodaje brief klijenta (`znanje/klijenti/<slug>.md`), šta znači svaka poruka o grešci, limit od 60 minuta, i kako se gasi i pali servis.

- [ ] **Step 5: Prijemna provera sa korisnikom (odeljak 9 dizajna)**

1. Korisnik uđe u Meet sa telefona, pošalje bota iz panela na laptopu. Expected: tekst se pojavljuje u panelu za nekoliko sekundi.
2. Pritisne `Pitanja`. Expected: prvi tekst do 20 s, odgovor počinje sa "Klijent je rekao:" i citatima sa vremenom.
3. Usred poziva: `docker stop` Vexinog bot kontejnera. Expected: poziv ide dalje, panel prikaže poruku o grešci.
4. Završi poziv. Expected: status prelazi u `done`, konačan transkript je u arhivi, raniji poziv se otvara, `Rezime` radi.
Zapiši rezultate u `docs/spikes.md`, odeljak "Prijem". Svaku stavku koja ne prođe prijavi korisniku.

- [ ] **Step 6: Commit** `git add -A && git commit -m "add deployment, knowledge templates and readme"`
