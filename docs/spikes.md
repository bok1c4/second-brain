# Nalazi iz proba (zadaci 0–3) i prijemne provere

Dnevnik gradnje na jednoj mašini (RTX 4060, 64 GB RAM-a): šta je izmereno, šta je palo i
šta je zbog toga promenjeno. Brojke važe za tu mašinu; na drugoj će biti drugačije.

## Mašina

Snimljeno 27. 12. 2026. oko 22:00.

| Stavka | Komanda | Nalaz | Očekivano | Ishod |
|---|---|---|---|---|
| Sistem | `lsb_release -a` | Ubuntu 26.04.1 LTS (resolute), kernel 7.0.0-48-generic | — | u redu |
| Python | `python3 --version` | 3.14.4 (jedini instaliran; `uv` postoji) | >= 3.11 | u redu, vidi napomenu 1 |
| Docker | `docker --version` | 29.10.2 (docker-ce), Compose v5.8.1, korisnik je u grupi `docker` | >= 26 | u redu |
| Kartica | `nvidia-smi` | RTX 4060, drajver 595.112.07, CUDA 13.2, 8188 MiB | radi | u redu |
| Kartica u kontejneru | `docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi` | radi posle instalacije NVIDIA Container Toolkit-a 1.20.3 i restarta Dockera (27. 12. u 22:10); `docker info` prikazuje runtime `nvidia` | radi | u redu, vidi napomenu 2 |
| Claude Code | `claude --version` | 2.1.358 | — | u redu |
| Prijava | `claude auth status` | `loggedIn: true`, `authMethod: claude.ai`; prijava ima rok (`loginExpiresAt`) | `claude.ai` ili `oauth_token` | u redu |
| ANTHROPIC promenljive | `env \| grep -c ANTHROPIC` | 1 u ovoj Claude sesiji (`ANTHROPIC_BASE_URL`); 0 u čistoj login ljusci i 0 u `systemctl --user show-environment` | 0 | vidi napomenu 3 |
| Tailscale | `tailscale version`, `tailscale status` | 1.106.6, mašina je prijavljena | — | u redu na Linux mašini |
| Ostali alati | `which make openssl ffmpeg curl jq` | svi postoje | — | u redu |
| Disk | `df -h ~` | 139 GB slobodno od 913 GB (85 % zauzeto) | 200–300 GB po dizajnu | vidi napomenu 4 |
| Memorija | `free -g` | 61 GB ukupno, oko 24 GB dostupno | 64 GB | u redu |
| Rad bez prekida | `uptime -p` | upaljena 11 dana | stalno upaljena | u redu |

### Memorija kartice koju već troše drugi procesi

`nvidia-smi` pre ijednog našeg procesa: **2110 MiB od 8188 MiB** je zauzeto.
Troše je grafičko okruženje i aplikacije na radnoj površini (browser, desktop
aplikacije, terminal). Za Whisper ostaje oko 6 GB.
To je važno za zadatke 1, 2 i 10: Vexina jedinica (large-v3, int8) i drugi
prolaz (large-v3, float16) treba da stanu u tih 6 GB u isto vreme.

### Napomene

1. **Python 3.14.** Plan traži 3.11 ili noviji, pa je uslov ispunjen. Da li
   `faster-whisper` i `ctranslate2` imaju pakete za 3.14 pokazaće zadatak 2.
2. **Docker i kartica.** Na mašini nije bilo NVIDIA Container Toolkit-a, pa je
   prva provera pala (`failed to discover GPU vendor from CDI`). Korisnik ga je
   instalirao (1.20.3). Do restarta Docker daemona radio je samo izričit uređaj
   (`--device nvidia.com/gpu=all`), a `--gpus all` je javljao
   `AMD CDI spec not found`. Posle `nvidia-ctk runtime configure --runtime=docker`
   i restarta Dockera `--gpus all` radi. Svih 7 ranijih kontejnera i 10 Vexinih
   vratilo se samo.
3. **`ANTHROPIC_BASE_URL`.** Jedina ANTHROPIC promenljiva. Postavlja je Claude
   aplikacija u kojoj se odvija ova sesija gradnje; nema je u login ljusci ni u
   systemd korisničkom okruženju, gde će servis raditi. Nije ni
   `ANTHROPIC_API_KEY` ni `ANTHROPIC_AUTH_TOKEN`, a `claude auth status` u ovoj
   sesiji i dalje pokazuje `claude.ai`. Skripte koje se pokreću iz ove sesije
   (zadaci 3 i 9) je ipak nasleđuju, pa se odluka o njoj beleži u zadatku 3.
4. **Disk.** Slobodno je 139 GB, manje od 200–300 GB iz dizajna. Vexa slike,
   Whisper modeli (oko 3 GB po modelu) i zvuk poziva (briše se posle 30 dana)
   staju u to, ali rezerva je manja od planirane.
5. **Drugi kontejneri.** Na mašini već radi 7 kontejnera koji nemaju veze sa ovim
   sistemom, svi sa `restart=unless-stopped`. Portovi 8700, 18056 i 8083 su slobodni.

## Kapacitet: šta može da radi uporedo sa botom

Zahtev korisnika (27. 12.): mašina se i dalje koristi za lagan rad dok bot radi
(Meet u browseru, mediji, lagan razvoj), pa treba izmeriti koliko čega ostaje.
Ovde je **polazno stanje pre ijednog našeg procesa**. Stvarna potrošnja Vexe,
Whispera i drugog prolaza meri se u zadacima 1, 2 i 10 i upisuje u tabelu
"Izmereno pod opterećenjem" ispod.

### Polazno stanje (27. 12. 2026, oko 22:15)

| Resurs | Ukupno | Zauzeto | Slobodno | Ko troši |
|---|---|---|---|---|
| Memorija kartice | 8188 MiB | 2110 MiB | oko 6080 MiB | radna površina i aplikacije (vidi "Mašina") |
| RAM | 62,8 GB | 37,5 GB | 25,3 GB dostupno | virtuelne mašine, browseri, desktop aplikacije i kontejneri |
| Swap | 8 GB | 8 GB (100 %) | 0 | znak da je memorija ranije bila pod pritiskom |
| Procesor | i5-14600KF, 14 jezgara / 20 niti | opterećenje oko 2,0 | oko 18 niti | — |
| Disk `/` | 913 GB | 729 GB | 138 GB | vidi ispod |

### Disk

Od 729 GB zauzetih, Docker drži oko 64 GB (`docker system df`: slike 27,3 GB, volumeni
29,4 GB, keš gradnje 7,3 GB). Ostalo su podaci koji nemaju veze sa ovim sistemom.

### Koliko će naš sistem tražiti (procena, potvrđuje se merenjem)

| Stavka | Disk | RAM | Memorija kartice | Kada |
|---|---|---|---|---|
| Vexa slike i baza | 10–20 GB | 3–5 GB | 0 | stalno dok servis radi |
| Bot u pozivu (Chromium u kontejneru) | — | 1–2 GB | 0 | samo tokom poziva; 1–2 jezgra |
| Whisper jedinica uživo, large-v3 `int8` | slika 8–10 GB, model 3 GB | 2–3 GB | oko 3 GB | model ostaje učitan dok jedinica radi |
| Drugi prolaz, large-v3 `float16` | model 3 GB (+3 GB ako se izabere Sagicc) | 2–3 GB | oko 4,5–5 GB | nekoliko minuta posle poziva |
| Python okruženje sa CUDA bibliotekama | 2–4 GB | — | — | — |
| Zvuk poziva (30 dana) | 0,1–0,7 GB po satu poziva | — | — | — |
| Naša aplikacija i panel | zanemarljivo | ispod 0,2 GB | 0 | stalno |
| **Ukupno** | **oko 30–45 GB** | **oko 8–13 GB** | **3 GB stalno, 7,5–8 GB tokom drugog prolaza** | |

### Šta iz toga sledi

- **Disk je dovoljan, sa rezervom od oko 90–100 GB** posle instalacije. Ako
  zatreba više, najlakše se oslobađa Docker (do oko 26 GB kroz
  `docker image prune`, `docker volume prune`, `docker builder prune`), ali to
  briše podatke i odluka je korisnikova.
- **RAM je dovoljan** (25 GB dostupno naspram 8–13 GB), ali swap je pun. Uz sve
  ostalo što na mašini inače radi, rezerva je oko 12 GB.
- **Memorija kartice je usko grlo.** Radna površina već drži 2,1 GB. Uživo
  (oko 3 GB) staje bez problema i ostavlja oko 3 GB za Meet u browseru, video i
  razvoj. Drugi prolaz u `float16` uz učitanu Vexinu jedinicu i sadašnju radnu
  površinu po proceni **ne staje** (2,1 + 3 + 4,7 ≈ 9,8 GB naspram 8,2 GB).
  Plan to predviđa: zadatak 2 tada ponavlja sa `int8_float16` i beleži nalaz.
  I to je na ivici (oko 8,2 GB), pa će merenje pokazati da li treba zatvoriti
  aplikacije sa radne površine tokom drugog prolaza ili izabrati manju
  preciznost. Odluku donosi korisnik na izmerenim brojkama.
- **Procesor nije ograničenje.**

### Izmereno pod opterećenjem

Popunjava se u zadacima 1, 2 i 10 (`nvidia-smi`, `docker stats`, `free -m`).

| Stanje | Memorija kartice | RAM Vexe | Procesor | Napomena |
|---|---|---|---|---|
| Vexa podignuta, bez poziva (bez Whisper jedinice) | 0 MiB | 0,67 GB u 10 kontejnera | ispod 1 % u mirovanju | slike 10,5 GB (bot 7,55 GB); slobodan disk pao sa 138 na 129 GB |
| Vexa i Whisper jedinica (large-v3, `int8`) učitane, bez poziva | 4,1 GB ukupno na kartici; sama jedinica 1,9 GB | 3,9 GB u 12 kontejnera (Whisper radnik 3,3 GB) | ispod 1 % u mirovanju | slika jedinice 6,8 GB, model 3,1 GB; slobodan disk 118 GB (naš trošak do sada 20 GB); dostupan RAM 21,5 GB |
| Bot u pozivu, transkripcija uživo, uz Meet otvoren u Chrome-u na ovoj mašini (kamera isključena) | 4,1 GB ukupno; Whisper 2,0 GB dok transkribuje; Meet u Chrome-u dodaje oko 0,07 GB | 5,1 GB u 13 kontejnera (bot 1,1 GB, Whisper radnik 3,4 GB) | oko 50 % jednog jezgra ukupno (bot 28 %); kartica 14–22 % | dostupan RAM 20 GB; na kartici ostaje oko 4 GB slobodno |
| Drugi prolaz (large-v3, `float16`) dok Vexina jedinica radi | ne staje: `CUDA failed with error out of memory` | — | — | kartica je pre početka imala 4175 MiB zauzeto |
| Drugi prolaz (large-v3, `int8_float16`) dok Vexina jedinica radi | vršno 6,6 GB ukupno; sam drugi prolaz 2,4 GB | — | 7 s obrade za 451 s snimka | ostaje oko 1,6 GB slobodno na kartici; Vexina jedinica ostala `healthy` |

## Vexa

### Instalacija (27. 12. 2026)

- `git clone --branch v1.0.2` u `~/vexa`, pa `make all`: prošlo bez greške.
  `make all` povlači objavljene slike (ne gradi ih) i ne traži karticu.
- Podignuto 10 kontejnera (`vexa-v012-*`: gateway, meeting-api, admin-api,
  runtime, credential-broker, storage, redis, postgres, mcp, dashboard), svi
  `healthy`. Svi objavljeni portovi su vezani na `127.0.0.1`.
- API ključ je upisan u `~/second-brain/.env` kao `SB_VEXA_KEY` (fajl je van
  gita, dozvole `600`).
- `GET /transcription/languages` vraća 200 i lista **sadrži `sr`** (i `hr`,
  `bs`, `en`).
- `GET /bots/status` bez bota vraća `{"running":[],"running_bots":[],"count":0}`.

### Whisper jedinica

- `docker compose up -d --build` u `~/vexa/meetings/transcription/deploy`:
  prošlo. Radnik je preuzeo `Systran/faster-whisper-large-v3` i postao `healthy`
  za oko 96 s.
- `curl http://localhost:8083/health` vraća
  `{"status":"healthy","model":"large-v3","device":"cuda","gpu_available":true,"compute_type":"int8"}`.
- U Vexinom `.env` (`~/vexa/meetings/shared/deploy/compose/.env`) postavljeni su
  `TRANSCRIPTION_SERVICE_URL=http://<LAN adresa mašine>:8083` i
  `TRANSCRIPTION_SERVICE_TOKEN`; drugi `make all` više ne prikazuje upozorenje da
  transkripcija nije podešena. Kontejner `meeting-api` dopire do jedinice.
- Svaki `make all` ispiše nov API ključ. Stari i dalje važi (oba vraćaju 200).
  U `~/second-brain/.env` je poslednji.
- Podešavanja: `MODEL_SIZE=large-v3`, `COMPUTE_TYPE=int8`, nasumičan
  `API_TOKEN`. Vexin podrazumevani model je `large-v3-turbo`; ovde je po odluci
  korisnika `large-v3`.
- Jedinica objavljuje port 8083 na svim mrežnim adresama mašine (tako je u
  Vexinom compose fajlu), pa je dostupna i sa lokalne mreže. Štiti je `API_TOKEN`.
- LAN adresu mašine dodeljuje ruter; ako se promeni,
  transkripcija prestaje dok se adresa ne ispravi u Vexinom `.env`.

### Pravi poziv (27. 12. 2026, 22:17–22:25)

Poziv `meet.google.com/…` otvoren je sa besplatnog naloga korisnika, preko
Chrome-a na ovoj mašini (na zahtev korisnika otvorio ga je i bota pustio
Claude). Korisnik je govorio oko 2,5 minuta na srpskom sa engleskim terminima.

| Pitanje iz plana | Nalaz |
|---|---|
| Da li bot ulazi i daje tekst uživo | **Da.** `POST /bots` vraća 201; bot je tražio ulazak 17 s posle slanja, pušten je, i status je postao `active` 36 s posle slanja. 18 završenih segmenata. |
| Kašnjenje od izgovorenog do segmenta (cilj do 10 s) | **Prolazi.** Nacrt segmenta (`completed: false`) stiže 1,8 s posle kraja izgovorenog (medijana; p90 3,0 s; najviše 4,2 s). Završen segment (`completed: true`) stiže 4,1 s posle kraja (medijana; p90 5,3 s; najviše 5,6 s). Mereno povlačenjem svake sekunde. |
| Memorija kartice tokom transkripcije | 4142 MiB ukupno, od toga Whisper jedinica 2000 MiB. |
| Da li `bots/status` prikazuje bota dok čeka ulazak | **Da.** Bot je u listi `running` od trenutka slanja, a polje `status` ide `joining` → `awaiting_admission` → `active`. Posle `DELETE` lista je prazna. |
| Polje sa vremenom početka snimka | `recordings[].media_files[].capture_started_at_ms` (epoch u milisekundama). `created_at` snimka kasni oko 15 s (vreme prvog poslatog dela), pa se ne koristi. |
| Pismo | Završeni segmenti su **latinicom**. Nacrti su povremeno **ćirilicom** (11 od 442 povlačenja je sadržalo ćirilični tekst), pa je preslovljavanje potrebno. |
| Da li je zvuk skinut | **Da.** 2,9 MB, 451 s. |

Šta se još videlo:

- **Format zvuka je WebM/Opus**, a ne WAV. `GET /recordings/{id}/master?type=audio`
  vraća JSON sa relativnim `raw_url`
  (`/recordings/{id}/media/{media_file_id}/raw?type=audio`), a taj URL vraća
  `audio/webm` uz isti `X-API-Key`. Sačuvano kao `data/proba.webm`; za zadatak 2
  napravljena je i kopija `data/proba.wav` (16 kHz, mono) preko `ffmpeg`.
- **Segmenti:** `start` i `end` su epoch sekunde (decimalni broj), postoje i
  `absolute_start_time`/`absolute_end_time` (ISO), `speaker` je ime iz Meeta,
  `segment_id` oblika `ch-0:2:1798406547820`, `language`, `completed`.
- **Nacrti menjaju id.** Tokom poziva viđeno je 77 različitih `segment_id`, a u
  konačnom transkriptu ih je 18: nacrt dobija nov id kad se završi, pa se stari
  mora ukloniti iz prikaza (`diff_segments` vraća uklonjene id-jeve).
- **`GET /recordings` vraća snimke svih poziva** i vezuje ih za interni
  `meeting_id`, ne za Meet kod. Odgovor `GET /transcripts/google_meet/<kod>`
  sadrži i `id` poziva i njegovu listu `recordings`.
- **Tačnost uživo je osrednja.** Engleski termini su uglavnom pogođeni
  („deploya“, „code review“, „branding“), ali ima grešaka u srpskom i jedna
  izmišljena rečenica u tišini („Hvala što pratite kanal.“), što je poznata
  navika Whispera. Zato je drugi prolaz bitan.
- **Tišina se ne transkribuje:** prvih pet minuta poziva niko nije govorio i
  Vexa nije poslala nijedan segment.
- U `tests/fixtures/` su četiri odgovora Vexe u stvarnom obliku. Ime govornika
  („Marko“), kod poziva (`abc-defg-hij`) i tekst segmenata su izmišljeni.

### Limit od 60 minuta

Nije još probano (zadatak 1, korak 7; radi korisnik i ne blokira dalje zadatke).

## Model

Snimak: `data/proba.wav` (451 s, od toga oko 2,5 minuta govora), jezik `sr`,
`beam_size=5`, `vad_filter=True`, tekst provučen kroz `to_latin`. Pokrenuto dok
Vexina Whisper jedinica radi.

### Okruženje

- Python 3.14.4, `faster-whisper` 1.2.1, `ctranslate2` 4.9.5: instalacija prošla.
- `faster-whisper` 1.2.1 ne radi sa PyAV 19 (`open() got an unexpected keyword
  argument 'metadata_errors'`), pa je u `pyproject.toml` zaključano `av<19`.
- Javila se greška `Library libcublas.so.12 is not found`. Po planu su
  instalirani `nvidia-cublas-cu12` i `nvidia-cudnn-cu12` (9.x), a skripta sama
  postavlja `LD_LIBRARY_PATH` na njihove foldere.

### Memorija

- **`float16` ne staje.** Sa 4175 MiB već zauzetih (radna površina 2,1 GB i
  Vexina jedinica 2,0 GB) large-v3 u `float16` pada sa
  `CUDA failed with error out of memory`.
- **`int8_float16` staje**, po rezervi iz plana. Vršno zauzeće: proces 2416 MiB,
  kartica ukupno 6596 MiB od 8188 MiB.

### Poređenje (`int8_float16`)

| Model | Segmenata | Učitavanje | Obrada | Vršno, proces | Vršno, kartica |
|---|---|---|---|---|---|
| `large-v3` | 20 | 2,9 s | 7,0 s (64x brže od stvarnog vremena) | 2416 MiB | 6596 MiB |
| `Sagicc/faster-whisper-large-v3-sr` | 5 | 81,5 s (prvo preuzimanje) | 7,6 s (59x) | 2416 MiB | 6536 MiB |

Šta se vidi u tekstu (`data/proba.large-v3.txt` naspram `data/proba.sagicc-sr.txt`):

- **Engleski termini.** `large-v3` ih piše izvorno: nazive firmi i proizvoda,
  skraćenice, „deploy-a“, „code review“. Sagicc ih piše po izgovoru („diploja“),
  a „code review“ je postalo „kao drevijer“.
- **Segmenti.** `large-v3` daje segmente od oko 9 s, Sagicc od oko 30 s. Kraći
  segmenti daju tačnije vreme uz citat i tačnije dodeljivanje govornika.
- **Srpski.** Sagicc je na nekoliko mesta čistiji („potpisao“, „manuelno“,
  „da li“), ali izostavlja poštapalice i deo rečenica. `large-v3` ima sitne
  greške („Podpisao“, „dali knjigovođa“).
- **Pismo.** Oba daju latinicu.
- Izmišljena rečenica iz transkripta uživo („Hvala što pratite kanal.“) ne
  javlja se ni u jednom drugom prolazu.

### Izbor

**Korisnik je izabrao `large-v3`** (27. 12. 2026), posle čitanja oba transkripta.
Razlog: engleski stručni termini usred srpske rečenice ostaju u izvornom obliku,
a kraći segmenti daju tačnije vreme uz citat i tačnije dodeljivanje govornika.

U `.env`: `SB_FINAL_MODEL=large-v3`, `SB_FINAL_COMPUTE=int8_float16` (jer
`float16` ne staje u memoriju kartice dok Vexina jedinica radi). Model uživo
ostaje `large-v3` (`int8`) u Vexinoj jedinici.

## Claude

Mereno 27. 12. 2026. oko 22:45, Claude Code 2.1.358, prijava pretplatom.

### Opcije komande

Sve opcije iz plana postoje i rade na ovoj verziji: `--output-format`,
`--include-partial-messages`, `--tools`, `--allowedTools`, `--system-prompt-file`,
`--disable-slash-commands`, `--strict-mcp-config`, `--no-session-persistence`,
`--max-turns`. Dve se ne vide u `claude --help` kao zaseban red
(`--system-prompt-file` se pominje samo kao `--system-prompt[-file]`, a
`--max-turns` se ne pominje), ali ih komanda prihvata; nepoznatu opciju odbija
porukom `error: unknown option`. Zadatak 9 zato ne izostavlja nijednu.

### Brzina

`python scripts/claude_latency.py`: upit od 1530 reči (transkript iz
`data/proba.large-v3.txt` ponovljen do te dužine, uz pravila i zadatak za dugme
Pitanja), tri ponavljanja po modelu, bez alata, iz praznog foldera
`data/claude-cwd`.

| Model | Stvarni model | Prvi tekst, medijana (s) | Prvi tekst, raspon (s) | Ceo odgovor, medijana (s) | Reči, medijana | Počinje sa "Klijent je rekao:" | Uspelo |
|---|---|---|---|---|---|---|---|
| `sonnet` | claude-sonnet-5-6 | 4.6 | 4.5–5.3 | 6.9 | 120 | 0/3 | 3/3 |
| `opus` | claude-opus-5-6 | 1.7 | 1.1–2.4 | 5.2 | 139 | 0/3 | 3/3 |
| `haiku` | claude-haiku-5-5 | 4.5 | 4.2–5.7 | 5.9 | 102 | 0/3 | 3/3 |

- **Sva tri modela su daleko ispod cilja od 20 s** do prvog teksta, a ceo
  odgovor je gotov za 5–7 s (cilj oko 40 s).
- Kolona o formatu pokazuje 0/3 samo zato što odgovor počinje sa
  `**Klijent je rekao:**` (podebljano u Markdownu), a skripta traži tekst bez
  zvezdica. Sadržaj je u traženom formatu: citati sa vremenom, zatim tri pitanja,
  i oznaka PROVERITI uz ono što nije iz transkripta. Panel zato treba da
  podebljani tekst prikaže kao podebljan, a ne kao zvezdice.

### Da li se troši pretplata

- U svih 9 poziva prvi red toka javlja `apiKeySource: none`.
- `claude auth status` posle merenja: `loggedIn: true`, `authMethod: claude.ai`.
- Podproces je pokrenut bez `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` i bez
  `ANTHROPIC_BASE_URL` (ovu treću postavlja Claude aplikacija u sesiji gradnje;
  uklanja se da podproces ide istim putem kao iz systemd servisa).
- Pri svakom pozivu izvrše se i korisnikove Claude Code kuke (tri reda
  `hook_started`); njihovo trajanje je uračunato u izmerena vremena.

### Izbor modela

Po pravilu iz plana (najjači model čija je medijana do prvog teksta ispod 20 s)
izabran je **`opus`** (`claude-opus-5-6`): prvi tekst 1,7 s, ceo odgovor 5,2 s.
U `.env`: `SB_CLAUDE_MODEL=opus`.

## Puštanje u rad (zadatak 14, koraci 1–4)

- **Servis:** `second-brain.service` radi kao korisnički systemd servis (`enabled`, `active`), linger je uključen.
  `curl http://127.0.0.1:8700/api/health` vraća `{"vexa": true, "claude": "claude.ai", "call_in_progress": false}`.
  U okruženju procesa nema nijedne `ANTHROPIC_*` promenljive; `.env` ne sadrži `ANTHROPIC_API_KEY`.
- **Vexa posle restarta mašine:** svih 12 kontejnera (Vexa i Whisper jedinica) ima `restart: unless-stopped`, Docker je `enabled`.
- **Bot ugašen spolja** (proba bez poziva: bot poslat na nepostojeći Meet kod, pa `docker stop` njegovog kontejnera):
  bot nestaje iz `/bots/status` za oko 6 s, a Vexa upisuje status `failed`, razlog `stopped`, bez `stop_requested`.
  Kad korisnik sam zaustavi bota, Vexa upisuje `completed` / `stopped` / `stop_requested: true`.
  Po toj razlici panel piše "Beležnik je prekinut pre kraja poziva (bot je ugašen). Transkript do tog trenutka je sačuvan."
- **Tailscale:** na mašini je instaliran i prijavljen, ali `tailscale serve --bg 8700` staje na
  "Serve is not enabled on your tailnet" i u mreži nema drugih uređaja. Uključivanje Serve-a u Tailscale
  nalogu i instalacija na telefon i laptop su koraci korisnika.
- **Panel u browseru:** raspored odgovara skici iz dizajna; na 400 px delovi idu jedan ispod drugog
  (zaglavlje, dugmad i odgovor, transkript) bez vodoravnog listanja; loš link daje poruku ispod polja;
  dugme Pitanja na probnom pozivu ispisuje odgovor pravog Claudea kako stiže; "Kopiraj za Claude" radi.

## Prijem (zadatak 14, korak 5)

Pravi Meet poziv 27. 12. 2026, 23:39–23:42. Korisnik je u pozivu sa telefona, panel je otvoren na
laptopu preko Tailscale adrese (`tailscale serve`, samo za uređaje u mreži). U pozivu je govorio samo
korisnik, pa su svi segmenti obeleženi sa "Ja".

| Korak | Očekivano | Izmereno | Ishod |
|---|---|---|---|
| 1. Bot poslat iz panela na laptopu | tekst se pojavljuje u panelu za nekoliko sekundi | bot poslat 23:39:54, u pozivu (`live`) 23:40:17, prvi tekst 23:40:21; u 23:41:10 osam završenih segmenata, sve latinicom | PROLAZI |
| 2. Dugme Pitanja | prvi tekst do 20 s; odgovor počinje sa "Klijent je rekao:" i citatima sa vremenom | prvi tekst za 1,7 s, ceo odgovor za 4,2 s (101 reč); počinje sa "Klijent je rekao:" | PROLAZI DELIMIČNO: citata nema jer klijent nije govorio; Claude je to tačno napisao ("Nema citata: u transkriptu…") umesto da ih izmisli |
| 3. `docker stop` kontejnera bota usred poziva | poziv ide dalje, panel prikaže poruku o grešci | stop u 23:41:49; u 23:41:52 status `finalizing` i poruka "Beležnik je prekinut pre kraja poziva (bot je ugašen). Transkript do tog trenutka je sačuvan."; Meet poziv je nastavljen | PROLAZI |
| 4. Kraj poziva | status `done`, konačan transkript u arhivi, raniji poziv se otvara, Rezime radi | prvi poziv (kraj gašenjem bota): `done` za 23 s, zvuk skinut (1,5 MB, `audio.webm`), drugi prolaz dao 3 segmenta, Rezime 264 reči. Drugi poziv, 23:49–23:51 (dugme **Završi** na pozivu uživo): Završi u 23:51:46, kontejner bota nestao za 2 s, `finalizing` u 23:51:51, `done` u 23:51:55, bez poruke o grešci; Vexa: `completed` / `stopped` / `stop_requested: true`; raniji poziv istog klijenta je naveden | PROLAZI u dva poziva: Završi i konačan transkript sa govorom nisu viđeni u istom pozivu (drugi poziv je bez govora) |

Šta je još viđeno u ovom pozivu:

- Vexa je za bota ugašenog iz stanja `active` upisala `completed` / `stopped` bez `stop_requested`
  (iz stanja `joining` upisuje `failed`). Panel oba slučaja prepoznaje kao prekid.
- Posle skidanja zvuka Vexina kopija snimka je obrisana (`/recordings` više ne navodi taj poziv).
- Dugme pritisnuto dok se spremao konačan transkript dalo je odgovor i upisano je.
- Zahtev sa Tailscale adrese prolazi provere hosta i porekla; zahtev sa tuđim `Origin` dobija 403.
- Dva pritiska u isto vreme (korisnik sa laptopa i merenje sa ove mašine): drugi je dobio 409
  "Odgovor je u toku", prvi nije prekinut.
- Rezime je počeo sa "## Klijent je rekao:" (Markdown naslov); panel takav red prikazuje kao običan tekst.
- Kartica tokom poziva 4,0–4,2 GB od 8,2 GB; u dnevniku servisa nema nijedne greške.

Drugi poziv je vodio Claude sam, iz Chrome-a na ovoj mašini. Govor pušten sa ove mašine nije ušao u poziv:
snimak traje 97,5 s i potpuna je tišina (−91 dB), pa je konačan transkript prazan, a Rezime na tom pozivu
odgovara "Još nema transkripta". Vexina kopija snimka je i ovde obrisana posle skidanja.

Citati klijenta sa vremenom provereni su van poziva: pravi Claude (`scripts/ask_once.py pitanja`) na probnom
transkriptu sa dva govornika dao je tri citata klijenta sa vremenom, npr. `(23:51)`, za 6,7 s.

Nije provereno u pravom pozivu: citati klijenta sa vremenom (traže drugog govornika u pozivu), Rezime sa
uključenim ranijim pozivima i limit od 60 minuta.

## Stabilnost uživo (dijagnostika 28. 12. 2026)

Pregled svega što može da omete transkript ili odgovore tokom poziva sa klijentom. Sam
razgovor u Meet-u ne zavisi ni od čega ovde.

### Nalazi i ispravke

| Nalaz | Šta bi se desilo u pozivu | Ispravka | Provereno |
|---|---|---|---|
| Neočekivana greška u jednom krugu praćenja gasila je praćenje | transkript staje, panel i dalje piše "Beležnik u pozivu" | krug se preskače, praćenje ide dalje | test |
| Dva prazna odgovora Vexe (4 s) zatvarala su poziv | poziv zatvoren dok je bot još unutra | kraj tek kad ga potvrdi Vexa, ili posle 10 praznih odgovora (oko 20 s) | test; pravi poziv ranije: Vexa potvrdi za 2–3 s |
| Jedan prazan odgovor dok bot čeka pred vratima povlačio je bota | bot nestaje pre nego što ga pustiš | isto pravilo potvrde | test |
| Pogrešan link: poruka "nije pušten" tek posle minut | nejasno šta nije u redu | "Poziv na tom linku nije pronađen", čim Vexa javi | test; prava Vexa javlja `failed` / `meeting_not_found` |
| Poziv vezan za Meet kod, a ne za Vexin sastanak | posle pada bota i ponovnog slanja na isti link prvi deo ostaje bez drugog prolaza | u zapisu poziva je Vexin id sastanka; snimak i stanje se traže po njemu | test; prava Vexa: id upisan (5) |
| Vexin bot izlazi posle 10 min tišine, bez poruke u panelu | bot ode dok čekaš klijenta, panel kaže "Poziv je završen." | rok podignut na 20 min; izlazak koji nisi tražio ostavlja poruku | test; prava Vexa prima `automatic_leave` (201); samo trajanje od 20 min nije mereno |
| Spor ili neuspešan odgovor Vexe pri slanju bota | bot u pozivu bez zapisa, ponovno slanje odbijeno | rok 30 s; ako bot ipak radi, poziv se otvara nad njim | test |
| Kraći odgovor Vexe brisao je završene segmente | rupe u transkriptu uživo | završeni segmenti se čuvaju | test; u probi od 497 krugova Vexa ih nije gubila |
| Tekst pre pretrage weba mogao je da uđe u odgovor (Činjenice) | "Proveriću…" ispred odgovora | čuva se konačan odgovor iz `result` | test; pravi Claude: 5 krugova, 4 pretrage, bez teksta pre pretrage |
| Prekid veze usred odgovora | panel piše grešku iako je odgovor sačuvan | panel čeka i prikaže sačuvan odgovor | test; pravi browser sa simuliranim prekidom |
| Otvoren panel je držao servis da se ne ugasi | restart servisa usred poziva do 90 s | gašenje za najviše 2 s | pravi servis: 2,2 s sa otvorenim panelom; tok se u browseru sam vratio posle 10 s prekida |
| Restart servisa dok bot čeka ili je u pozivu | — | praćenje se nastavlja samo | prava Vexa, restart usred čekanja |
| Whisper jedinica ugašena | bot u pozivu, teksta nema, bez poruke | provera na 30 s i crvena poruka u panelu | test; pravi browser |
| Prijava na Claude ima rok trajanja | dugmad prestaju da rade usred poziva | upozorenje pet dana ranije | test; pravi `claude auth status` daje 15 dana |
| Naslov sa `##` u odgovoru | tarabe u tekstu | prikazuje se kao podebljan red | test u node-u; pravi browser |
| Prekinut red u fajlu odgovora | poziv ne može da se otvori | red se preskače | test |
| `SB_PORT` se nije koristio | — | servis se pokreće sa `python -m sb` i čita ga | test; pravi servis |

### Mašina

| Šta | Stanje |
|---|---|
| Uspavljivanje na struji | isključeno; od poslednjeg paljenja (11 dana) nijedno |
| Posle restarta mašine | Docker, 12 Vexinih kontejnera (`unless-stopped`) i servis panela dižu se sami |
| Disk | 108 GB slobodno; svi pozivi do sada 22 MB |
| Kartica | 4,2 GB od 8,2 GB sa učitanom Whisper jedinicom |
| Tailscale ključevi | važe još više meseci (računar, telefon, laptop) |
| Vexa: čekanje pred vratima | 15 min (naš rok 16 min) |
| Vexa: najduže trajanje bota | 4 sata |

### Pravi poziv sa izmenjenim kodom (28. 12., 00:16–00:18)

Poziv je vodio Claude sam, iz Chrome-a na ovoj mašini, na istom Meet linku kao dva ranija poziva.

| Šta | Izmereno |
|---|---|
| Slanje bota | 201, Vexin id sastanka 6 upisan u poziv (raniji pozivi na istom linku su 3 i 4) |
| Poziv uživo | 55 s u stanju `live`, bez lažnog kraja |
| **Završi** | 00:18:33; kontejner bota nestao za 2 s, `finalizing` za 4 s, `done` za 9 s, bez poruke |
| Vexa | `completed` / `stopped` / `stop_requested: true` |
| Snimak | skinut po Vexinom id-ju (56,5 s), Vexina kopija obrisana |
| Dnevnik servisa | bez grešaka |

Govor nije ušao ni u ovaj poziv: snimak je tišina (−91 dB). Chrome na ovoj mašini u ovoj
sesiji ne otvara mikrofon (`getUserMedia` se ne vraća, iako je dozvola data i mikrofon radi
van Chrome-a). To se tiče samo Claudeovih probnih poziva sa ove mašine; bot zvuk dobija iz
Meet-a, kao u pozivu sa telefona.

### Ostaje neprovereno ili nerešeno

- Poziv od 60 minuta i Meet-ov prekid na besplatnom nalogu.
- Citati klijenta sa vremenom u pravom pozivu sa dva govornika.
- Rok tišine od 20 minuta u pravom pozivu (Vexa ga prima; samo trajanje nije mereno).
- Ćirilična slova van srpskog pisma ostaju neprevedena.
- Vexin primerak transkripta uživo briše se posle 30 dana (`MEETING_RETENTION_DAYS=30`;
  vrednost je potvrđena u kontejneru `meeting-api`). Samo brisanje još nije viđeno.
