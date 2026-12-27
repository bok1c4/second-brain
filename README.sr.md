# Second brain za pozive

[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![Platform: Linux with an NVIDIA GPU](https://img.shields.io/badge/platform-Linux%20%2B%20NVIDIA%20GPU-lightgrey.svg)
![Self-hosted](https://img.shields.io/badge/self--hosted-yes-brightgreen.svg)
![Transcription: local Whisper large-v3](https://img.shields.io/badge/transcription-local%20Whisper%20large--v3-orange.svg)
![Meeting bot: Vexa v1.0.2](https://img.shields.io/badge/meeting%20bot-Vexa%20v1.0.2-8250df.svg)
![Answers: Claude Code](https://img.shields.io/badge/answers-Claude%20Code-d97757.svg)

[English](README.md) · Srpski

Panel na tvojoj mašini koji tokom Google Meet poziva prikazuje transkript uživo i na
dugme daje Claudeov odgovor: sledeća pitanja, na šta paziti, skicu rešenja,
činjenice. Svaki poziv ostaje u arhivi sa konačnim transkriptom i odgovorima.

- Panel: <http://127.0.0.1:8700> (sa telefona i laptopa preko Tailscale adrese, vidi dole).
- U poziv ulazi vidljiv bot pod imenom **Beležnik** (Vexa, radi lokalno u Dockeru).
- Transkripcija je lokalna (Whisper large-v3 na grafičkoj kartici). Zvuk ne napušta mašinu.
- Claude se poziva kao `claude -p` pod tvojom prijavom pretplatom. API ključ se ne koristi.

## Kako radi

**Ko sa kim razgovara.** Sve unutar velikog okvira radi na tvojoj mašini. Napolje idu
samo dve stvari: sam poziv, koji ide na Google Meet kao i svaki drugi, i tekst koji
šalješ Claudeu kad pritisneš dugme.

```mermaid
flowchart LR
    subgraph machine["Tvoja Linux mašina"]
        sb["servis second-brain<br/>127.0.0.1:8700"]
        cc["Claude Code<br/>claude -p"]
        subgraph docker["Docker"]
            vexa["Vexa API<br/>127.0.0.1:18056"]
            whisper["Whisper jedinica<br/>large-v3 na kartici"]
            bot["Kontejner bota<br/>ulazi kao Beležnik"]
        end
    end
    panel["Panel<br/>browser, bilo koji uređaj"]
    meet["Google Meet<br/>ti i klijent"]
    claude["Claude<br/>Anthropic"]

    sb <-->|"HTTPS, Tailscale"| panel
    sb -->|"bot, transkript, zvuk"| vexa
    sb -->|"upit, odgovor"| cc
    vexa <-->|"pokreće ga, prima tekst"| bot
    whisper <-->|"zvuk tamo, tekst nazad"| bot
    bot <-->|"ulazi u poziv"| meet
    cc <-->|"transkript, znanje,<br/>tvoje pitanje"| claude
```

Servis uz to čuva arhivu i folder sa znanjem na disku, a posle poziva sam pravi konačan
transkript (Whisper large-v3 na kartici, u istom procesu).

**Jedan poziv, od početka do kraja.**

```mermaid
sequenceDiagram
    actor U as Ti
    participant P as Panel
    participant S as second-brain
    participant V as Vexa
    participant B as Bot (Beležnik)
    participant M as Google Meet
    participant W as Whisper jedinica
    participant C as Claude Code

    U->>M: otvoriš poziv i uđeš
    U->>P: nalepiš link, upišeš klijenta
    P->>S: pošalji beležnika
    S->>V: POST /bots
    V->>B: pokreće kontejner bota
    B->>M: traži ulazak
    U->>M: pustiš Beležnika

    loop na svake 2 sekunde dok poziv traje
        B->>W: zvuk poziva
        W-->>B: segmenti teksta
        B->>V: segmenti
        S->>V: čita transkript
        S-->>P: novi redovi, uživo
    end

    U->>P: pritisneš dugme, na primer Pitanja
    P->>S: pitanje
    S->>C: pravila, znanje, brief klijenta, transkript
    C-->>S: odgovor, kako nastaje
    S-->>P: odgovor, kako nastaje

    U->>P: pritisneš Završi
    S->>V: povuci bota
    B->>M: izlazi iz poziva
    S->>V: skida zvuk, briše Vexinu kopiju
    S->>S: drugi prolaz, konačan transkript
    S-->>P: poziv završen, rade dugmad posle poziva
```

**Stanja poziva.** Kvar bilo gde na ovom putu ne dira sam Meet poziv.

```mermaid
stateDiagram-v2
    [*] --> waiting: bot poslat
    waiting --> live: bot pušten u poziv
    waiting --> error: nije pušten 16 minuta, ili na linku nema poziva
    live --> finalizing: pritisnut Završi, ili je bot izašao ili ugašen
    finalizing --> done: konačan transkript gotov
    done --> [*]
    error --> [*]
```

Ako drugi prolaz ne uspe, poziv ipak stiže do `done`, a u arhivi ostaje transkript
nastao uživo.

## Šta ti treba

- Linux mašina sa NVIDIA karticom od 8 GB (građeno i mereno na RTX 4060) i oko 45 GB diska.
- Docker sa NVIDIA Container Toolkit-om (`docker run --gpus all …` mora da radi).
- [Vexa](https://github.com/Vexa-ai/vexa) v1.0.2, hostovana lokalno, sa svojom Whisper jedinicom.
- [Claude Code](https://claude.com/claude-code) prijavljen pretplatom (`claude auth login`).
  U okruženju ne sme da postoji `ANTHROPIC_API_KEY`; aplikacija ga i sama uklanja iz podprocesa.
- Python 3.11 ili noviji, `ffmpeg`, i Tailscale ako panel otvaraš sa drugih uređaja.

Ovo je alat za jednog korisnika na sopstvenoj mašini. Panel nema prijavu: sluša samo na
`127.0.0.1` i prima zahteve samo sa te adrese i sa tvoje Tailscale mreže. Ne izlaži ga internetu.

## Instalacija

Uputstvo pretpostavlja da je repo u `~/second-brain`, a Vexa u `~/vexa`; ako nisu, ispravi
putanje u `deploy/second-brain.service`.

```bash
git clone --branch v1.0.2 https://github.com/Vexa-ai/vexa.git ~/vexa && cd ~/vexa && make all
```

`make all` ispiše API ključ. Zatim podigni Whisper jedinicu (`MODEL_SIZE=large-v3`,
`COMPUTE_TYPE=int8` i `API_TOKEN` u njenom `.env`) i upiši njenu adresu i token u Vexin
`.env` (`TRANSCRIPTION_SERVICE_URL`, `TRANSCRIPTION_SERVICE_TOKEN`); tačni koraci i zamke su
u `docs/spikes.md`, odeljak „Vexa“.

```bash
cd ~/vexa/meetings/transcription/deploy && docker compose up -d --build
```

```bash
cd ~/second-brain && python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

```bash
cp .env.example .env && chmod 600 .env && cp -r znanje.primer znanje
```

U `.env` upiši `SB_VEXA_KEY` i `SB_MY_NAMES` (tvoje ime kako ga Meet prikazuje). Proveri
testove, pa pokreni servis (odeljak „Servis“ dole):

```bash
.venv/bin/pytest -q
```

## Kako se vodi poziv

1. Zakaži ili otvori Meet poziv kao i do sada.
2. U panelu nalepi link poziva, upiši klijenta i pritisni **Pošalji beležnika**.
3. Beležnik traži ulazak u poziv. Pusti ga.
4. Na početku reci klijentu:
   **"Ovaj razgovor se transkribuje radi beleški, da li je to u redu?"**
5. Transkript teče u panelu. Dugmad pritiskaš kad ti zatrebaju.
6. Kad se poziv završi (ili pritisneš **Završi**), bot izlazi, a snimak se još jednom
   obradi u konačan transkript. Posle toga rade **Rezime**, **Predlog arhitekture** i
   **Follow-up mejl**.

Opseg **poslednjih 5 min** šalje Claudeu samo skorašnji deo razgovora; **ceo poziv**
šalje sve. Dugme **Činjenice** jedino pretražuje internet, pa je sporije.

Svaki odgovor počinje onim što je klijent zaista rekao, sa citatom i vremenom. Sve
što ne potiče iz transkripta ili iz foldera sa znanjem nosi oznaku **PROVERITI**.

### Pre poziva sa klijentom

Otvori panel pet minuta ranije. Ako ispod forme nema crvene poruke, sve radi: Vexa,
transkripcija i prijava na Claude. Crvena poruka kaže šta ne radi.

- **Beležnika šalji kad si u pozivu**, najviše 20 minuta pre nego što neko progovori.
  Bot sam izlazi ako 20 minuta nikoga ne čuje.
- **Bot najduže ostaje 4 sata** (Vexino ograničenje).
- **Prijava na Claude ističe** na datum koji pokazuje `claude auth status`
  (`loginExpiresAt`). Panel upozorava pet dana ranije; obnavlja se sa `claude auth login`.
- **Računar ne sme da se uspava** dok poziv traje; isključi uspavljivanje na struji.

### Limit od 60 minuta

Na besplatnom Google nalogu poziv sa tri ili više učesnika prekida se u 60. minutu,
a Beležnik se računa kao učesnik. Panel pokazuje koliko poziv traje i u 50. minutu
upozorava. Za duži razgovor otvori nov poziv i ponovo pošalji beležnika; oba poziva
ostaju u arhivi pod istim klijentom.

## Folder sa znanjem

`znanje/` su obični tekstualni fajlovi koje uređuješ u bilo kom editoru. Čitaju se
pri svakom pritisku na dugme, pa izmena važi odmah. Folder je van gita (`.gitignore`), da
cene i beleške o klijentima ne završe u repou; polazni šabloni su u `znanje.primer/`.

| Fajl | Šta je |
|---|---|
| `znanje/usluge.md` | šta nudiš, šta ne radiš, kako naplaćuješ, reference |
| `znanje/playbook-erp.md`, `playbook-crm.md`, `playbook-ecommerce.md` | pitanja koja uvek postavljaš, česti rizici, tipična rešenja |
| `znanje/klijenti/<slug>.md` | brief o jednom klijentu pre poziva |

Šabloni imaju samo naslove; pravi sadržaj upisuješ ti. U odgovor ulaze
svi `.md` fajlovi iz korena foldera `znanje/`.

**Brief klijenta.** Kopiraj `znanje/klijenti/_primer.md` u `znanje/klijenti/<slug>.md`.
Slug je ime klijenta onako kako ga upisuješ u panel, malim slovima, bez kvačica, sa
crticom umesto razmaka i tačaka: `Petrović d.o.o.` je `petrovic-d-o-o.md`. Po istom
imenu se pozivu pridružuju i raniji pozivi sa tim klijentom, zato ime uvek piši isto
(panel ga nudi iz ranijih poziva).

## Šta znače poruke

| Poruka | Šta se desilo | Šta da uradiš |
|---|---|---|
| Ovo nije Google Meet link | Link nije oblika `meet.google.com/abc-defg-hij`. Bot nije poslat. | Nalepi link Meet poziva. |
| Već postoji poziv u toku | Radi se jedan poziv u isto vreme. | Završi tekući poziv, pa pošalji bota. |
| Beležnik nije poslat: … | Vexa nije primila zahtev i bot ne radi. (Ako bot ipak radi, poziv se otvara nad njim.) | Proveri Vexu (dole), pa pokušaj ponovo. |
| Beležnik čeka da ga pustite u poziv | Bot kuca na vrata poziva. | Pusti ga u Meet-u. |
| Beležnik nije pušten u poziv | Niko ga nije pustio 16 minuta, ili je odbijen. | Pošalji ga ponovo. |
| Poziv na tom linku nije pronađen. … | Vexa nije našla Meet poziv sa tim kodom. | Proveri link i pošalji bota ponovo. |
| Beležnik je sam izašao iz poziva jer dugo nikoga nije čuo. … | U pozivu je 20 minuta bila tišina, ili su svi izašli a nisi pritisnuo Završi. | Ako poziv još traje, pošalji bota ponovo. Transkript je sačuvan. |
| Vexa ne radi: … / Transkripcija ne radi: … | Provera sistema na 30 s: Vexa ili Whisper jedinica ne odgovara. | Pokreni Vexu (dole) pre nego što pošalješ bota. |
| Prijava na Claude ističe za N dana. … | Prijava pretplatom uskoro prestaje da važi. | U terminalu pokreni `claude auth login`. |
| Panel ne dobija odgovor od servisa na računaru. | Servis `second-brain` ne radi ili nema mreže do njega. | Proveri Tailscale; na računaru `systemctl --user status second-brain`. |
| Veza je prekinuta. Odgovor se i dalje piše; sačekajte. | Veza je pukla usred odgovora. Claude ga piše do kraja na računaru. | Ništa; odgovor se pojavi sam kad bude gotov. |
| Poziv nema transkript | U završenom pozivu niko nije govorio. | Nema šta da se rezimira. |
| Transkripcija trenutno ne radi. Poziv se nastavlja normalno. | Vexa ne odgovara. Razgovor sa klijentom nije pogođen. | Nastavi poziv; transkript se nastavlja sam kad se Vexa vrati. |
| Beležnik više nije u pozivu. Sprema se konačan transkript. | Bot je izašao; snimak se obrađuje. | Sačekaj (do oko minut za dug poziv). Nov poziv možeš da pokreneš odmah. |
| Beležnik je prekinut pre kraja poziva (…) | Bot je ugašen ili izbačen, a ti nisi pritisnuo Završi. | Transkript do tog trenutka je sačuvan. Ako poziv još traje, pošalji bota ponovo. |
| Konačan transkript nije napravljen (…) / je ispao prazan | Drugi prolaz nije uspeo (npr. nema mesta na kartici). | U arhivi je transkript nastao uživo. Zvuk ostaje u `data/calls/<id>/audio.webm` 30 dana. |
| Još nema transkripta | U izabranom opsegu nema završenih rečenica. Claude nije pozvan. | Sačekaj da neko nešto kaže, ili izaberi "ceo poziv". |
| Odgovor je u toku | Prethodni odgovor još stiže. | Sačekaj da se završi. |
| Dostupno posle poziva | Rezime, Predlog arhitekture i Follow-up mejl rade tek kad je konačan transkript gotov. | Sačekaj kraj poziva. |
| Claude nije odgovorio za 90 s (ili 180 s) | Claude Code je predugo ćutao. Rok je 90 s za dugmad tokom poziva, 180 s za Činjenice i dugmad posle poziva. | Pritisni ponovo, ili **Kopiraj za Claude**. |
| Crvena poruka na engleskom ispod dugmadi | Claudeova poruka (potrošen limit, istekla prijava). | **Kopiraj za Claude** stavlja isti upit u clipboard; nalepi ga u Claude aplikaciju. |
| Claude nije prijavljen pretplatom. … | `claude auth status` ne pokazuje prijavu pretplatom. | U terminalu pokreni `claude auth login`. |
| Poziv traje 50 minuta. … | Bliži se limit besplatnog naloga. | Privedi kraju ili pripremi nov poziv. |
| Veza sa panelom je prekinuta. Pokušavam ponovo… | Panel ne dobija odgovor od servisa (restart, mreža). | Ništa; panel se sam javlja ponovo na 3 s. |

Ako **Završi** ne izbaci bota iz poziva, pritisni ga još jednom: poziv se tada zatvara sa naše
strane i konačan transkript se pravi od onoga što je snimljeno.

Kvar bota, transkripcije ili Claudea ne utiče na sam poziv sa klijentom.

## Servis

Panel radi kao korisnički systemd servis i diže se sam posle restarta mašine.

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

Prva instalacija:

```bash
mkdir -p ~/.config/systemd/user && cp deploy/second-brain.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now second-brain && loginctl enable-linger "$USER"
```

Podešavanja su u `.env` (sve promenljive i podrazumevane vrednosti su u `.env.example`).
Posle izmene `.env` restartuj servis. `.env` ne sme da sadrži `ANTHROPIC_API_KEY` ni
`ANTHROPIC_AUTH_TOKEN`.

### Vexa

Vexa i njena Whisper jedinica su Docker kontejneri koji se sami dižu sa mašinom.

```bash
docker ps --format '{{.Names}}\t{{.Status}}' | grep -E 'vexa|transcription'
```

Ako ne rade:

```bash
cd ~/vexa && make all
```

```bash
cd ~/vexa/meetings/transcription/deploy && docker compose up -d
```

`make all` svaki put ispiše nov API ključ; stari i dalje važi, pa `.env` ne moraš da menjaš.

### Sa telefona i laptopa

Panel sluša samo na `127.0.0.1`. Sa drugih uređaja se otvara preko Tailscale mreže:
instaliraj Tailscale na telefon i laptop, prijavi se istim nalogom, pa na ovoj mašini:

```bash
tailscale serve --bg 8700
```

```bash
tailscale serve status
```

Druga komanda ispisuje HTTPS adresu (`https://<ime-mašine>.<mreža>.ts.net`) na kojoj
se panel otvara sa tvojih uređaja. Adresa nije vidljiva sa interneta.

## Šta mašina može uporedo

Izmereno na RTX 4060 (8 GB) i 64 GB RAM-a; brojke su u `docs/spikes.md`, dnevniku gradnje na toj mašini.

- Tokom poziva sistem drži oko 2 GB memorije kartice i oko 5 GB RAM-a. Ostaje dovoljno
  za Meet u browseru, video i lagan razvoj.
- Konačan transkript posle poziva popne karticu na oko 6,6 GB: desetak sekundi za poziv
  od 7,5 minuta (izmereno), po proceni oko minut za poziv od sat vremena. Za to vreme ne
  pokreći ništa što traži karticu.
- `SB_FINAL_COMPUTE=int8_float16` je podešen jer `float16` ne staje na karticu od 8 GB dok
  Vexina Whisper jedinica radi.

## Podaci

- Pozivi su u `data/calls/<id>/`: `meta.json`, `live.jsonl`, `final.jsonl`,
  `answers.jsonl`, `audio.webm`.
- Transkripti i odgovori ostaju dok ih ne obrišeš (**Obriši** uz poziv u listi
  "Raniji pozivi" briše ceo poziv).
- Zvuk se posle poziva skida u `audio.webm`, a Vexina kopija se odmah briše. Naš fajl se
  briše sam posle 30 dana.
- **Vexa čuva svoj primerak transkripta nastalog uživo** u svojoj bazi (Docker volumen na ovoj
  mašini). **Obriši** u panelu ga ne dira. Vexa ga briše sama 30 dana posle kraja poziva
  ako u `~/vexa/meetings/shared/deploy/compose/.env` upišeš `MEETING_RETENTION_DAYS=30`
  (podrazumevano je prazno, pa Vexa ništa ne briše). Posle izmene u istom folderu pokreni
  `docker compose -p vexa-v012 -f docker-compose.yml up -d --no-build`.

## Razvoj

```bash
.venv/bin/pytest -q
```

Dizajn je u `docs/superpowers/specs/`, plan gradnje u `docs/superpowers/plans/`, a
nalazi proba i prijemne provere u `docs/spikes.md`.

## Licenca

MIT, vidi [LICENSE](LICENSE). Vexa, Whisper i Claude Code su zasebni projekti sa svojim
licencama i uslovima; ovaj repo ne sadrži njihov kod.
