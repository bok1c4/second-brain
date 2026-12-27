# Second brain za pozive — dizajn

Datum: 27. 12. 2026.
Status: nacrt, čeka odobrenje

## 1. Čemu služi

Korisnik vodi prodajne i discovery pozive sa vlasnicima firmi o integracijama i
automatizaciji (primer: ERP integracija). Kad klijent otvori temu, korisnik hoće
da za 10–20 sekundi ima pred očima tačnu pomoć zasnovanu na onome što je u pozivu
do tada rečeno: koja pitanja da postavi, na šta da pazi, grubu skicu rešenja i
korisne činjenice.

Tačnost je važnija od brzine. Ne uvode se nove pretplate.

## 2. Ciljevi

- Transkript svakog Google Meet poziva nastaje bez obzira na to sa kog uređaja
  korisnik zove (telefon, laptop, desktop).
- Transkript je vidljiv uživo, sa kašnjenjem od nekoliko sekundi, i trajno se
  čuva. U svakom trenutku može da se povuče bilo koji deo: poslednjih N minuta,
  ceo poziv, ili raniji poziv.
- Pritisak na dugme daje odgovor Claudea u fiksnom formatu. Prvi tekst se
  pojavljuje do 20 sekundi i ispisuje se kako nastaje, a ceo odgovor je gotov
  do oko 40 sekundi.
- Posle poziva postoji tačnija, konačna verzija transkripta, i na dugme se
  dobijaju rezime, predlog arhitekture i nacrt follow-up mejla.
- Sve radi na sopstvenom hardveru i postojećoj Claude pretplati.

## 3. Šta nije cilj

- Predlozi koji iskaču sami, bez pritiska na dugme (moguća kasnija nadogradnja).
- Obični telefonski pozivi, Viber, WhatsApp, Zoom, Teams.
- Više korisnika ili više poziva u isto vreme.
- Geminijeve beleške i Googleovi transkripti.
- Servis dostupan sa javnog interneta.

## 4. Šta bi bio neuspeh čak i ako tehnički radi

- Claude iznese pogrešnu tvrdnju kao činjenicu (npr. o API-ju konkretnog ERP-a)
  i korisnik je ponovi klijentu.
- Kvar alata prekine ili omete poziv sa klijentom.
- Snimci ili transkripti klijenata završe kod treće strane. Jedini izuzetak je
  tekst koji ide Claudeu kroz pretplatu.
- Klijent ne zna da se razgovor transkribuje.

## 5. Ograničenja

- **Hardver:** Linux mašina, 64 GB RAM, RTX 4060 sa 8 GB, 200–300 GB slobodnog
  diska. Jedna grafička kartica znači jedan poziv u isto vreme.
- **Google Meet, besplatan nalog:** pozivi sa troje ili više učesnika traju
  najviše 60 minuta, a bot se računa kao učesnik.
- **Bot je nezvaničan put.** Google gasi zvanični API za zvuk iz Meeta
  15. 1. 2027. Bot ulazi kao običan učesnik preko browsera, vidi se u listi
  učesnika i domaćin mora da ga pusti. Može da prestane da radi kad Google
  promeni Meet.
- **Claude:** poziva se preko Claude Code-a (`claude -p`) na Linux mašini,
  ulogovanog korisnikovom pretplatom. Samo lična upotreba, jedan korisnik.
  Troši limite plana. Na mašini ne sme da postoji `ANTHROPIC_API_KEY` u
  okruženju, jer bi se tada naplaćivalo po API-ju.
- **Claude i pravila pretplate:** provereno 27. 12. 2026. na Anthropicovim
  stranicama: `claude -p` pod prijavom pretplatom troši limite plana, a
  pretplata je namenjena uobičajenoj ličnoj upotrebi. Plan korisnika (Pro ili
  Max) nije poznat, pa se izbor Claude modela i realan broj pritisaka po pozivu
  utvrđuju merenjem. Ako se limit potroši usred poziva, ostaje dugme
  "Kopiraj za Claude".
- **Jezik poziva:** podrazumevano srpski sa engleskim stručnim terminima. Ovo
  je pretpostavka, korisnik je nije potvrdio. Zato panel ima izbor jezika po
  pozivu (srpski, engleski, automatski). Claudeovi odgovori su uvek na srpskom.
- **Ko je domaćin:** prva verzija pokriva pozive koje korisnik sam otvara. Kad
  je domaćin klijent, bot može da pokuša da uđe, ali to nije zagarantovano.
- **Pristup:** panel se otvara sa drugih uređaja preko privatne mreže (Tailscale).

## 6. Razmatrani pristupi

### Odakle dolazi transkript

| Pristup | Zašto da ili ne |
|---|---|
| Hvatanje zvuka na uređaju (Whisper na Macu, ekstenzija za Meet titlove) | Ne radi na telefonu; Mac ima samo 8 GB RAM-a. Odbačeno. |
| **Google Meet i sopstveni bot na Linux mašini** | Radi sa svakog uređaja, klijentu je Meet poznat, kvar bota ne ruši poziv. **Izabrano.** |
| Sopstveni Jitsi server | Kvar kod korisnika ruši poziv sa klijentom. Odbačeno. |
| Gemini u Meetu (Google AI Pro ili Workspace) | Plaća se, a transkript stiže tek posle poziva. Odbačeno. |

### Kako se Claude ponaša tokom poziva

| Pristup | Zašto da ili ne |
|---|---|
| **Na dugme** | Predvidljivo, ne ometa, troši malo limita. **Izabrano.** |
| Sam od sebe, svaki minut | Više šuma, brže troši limit. Odbačeno za prvu verziju. |
| Kombinovano | Lista "šta je klijent rekao" se puni sama. Moguća nadogradnja. |

### Kako dugme stiže do Claudea

| Pristup | Zašto da ili ne |
|---|---|
| API ključ | Najbrže, ali pravi trošak po upotrebi. Korisnik ne želi. Odbačeno. |
| **Claude Code ulogovan pretplatom** | Bez doplate, dozvoljeno za ličnu upotrebu. **Izabrano.** |
| Dugme "kopiraj za Claude" | Ručno i sporije. Ostaje kao rezerva kad Claude Code ne odgovori. |

## 7. Kako radi

### Tok jednog poziva

1. Korisnik zakaže ili otvori Meet poziv kao i do sada.
2. U panelu nalepi link poziva i pritisne "Pošalji beležnika".
3. Bot pod imenom "Beležnik" traži ulazak u poziv, korisnik ga pusti.
4. Korisnik na početku kaže klijentu da se razgovor transkribuje.
5. Transkript teče u panelu. Korisnik po potrebi pritiska dugmad.
6. Kad se poziv završi, bot izlazi, a snimak se još jednom obradi u konačan
   transkript.

### Delovi

**Bot.** Gotov open source alat, hostovan na Linux mašini. Prvi kandidat je
Vexa, rezerva je Attendee.

**Transkripcija uživo.** Whisper large-v3 preko faster-whisper na grafičkoj
kartici. Svaki segment ima vreme i govornika. Zapis je latinicom; ako model
vraća ćirilicu, preslovljava se automatski.

**Drugi prolaz posle poziva.** Ceo snimak se obradi ponovo, bez žurbe. Ta verzija
je konačna i ona ide u arhivu. Ako bot ne može da sačuva zvuk, konačna verzija je
transkript nastao uživo.

**Arhiva.** Svaki poziv je jedan zapis: klijent, datum, transkript uživo, konačan
transkript, svi Claudeovi odgovori iz tog poziva. Čuva se lokalno.

**Klijent.** Pri slanju bota korisnik bira ili upisuje ime klijenta. Po tom
imenu se pozivu pridružuju brief tog klijenta i njegovi raniji pozivi. Dugmad
tokom poziva koriste tekući poziv i brief. Dugmad posle poziva mogu da uključe
i ranije pozive sa istim klijentom.

**Folder sa znanjem.** Obični tekstualni fajlovi na Linux mašini koje korisnik
sam uređuje u bilo kom editoru: šta nudi, playbook po temama (ERP, CRM,
e-commerce) sa pitanjima koja se uvek postavljaju, i kratak brief o klijentu pre
poziva. Claude odgovara oslanjajući se na ove fajlove i na transkript. Panel u
prvoj verziji nema ugrađen editor za ove fajlove.

**Upozorenje na limit.** Panel pokazuje koliko poziv traje i upozorava u
50. minutu, da kraj poziva na besplatnom nalogu ne iznenadi korisnika.

**Panel.** Web stranica sa Linux mašine.

```
┌ Poziv: Petrović d.o.o. — 14:32 ─────────────── ● Beležnik u pozivu ┐
│ [link poziva ____________] [Pošalji beležnika]                     │
├ Transkript uživo ────────────┬ Second brain ──────────────────────┤
│ 14:30 Klijent: koristimo     │ Opseg: (•) poslednjih 5 min        │
│       Pantheon, fakture      │        ( ) ceo poziv               │
│       kucamo ručno           │ [Pitanja] [Na šta paziti]          │
│ 14:31 Ja: koliko faktura     │ [Skica]   [Činjenice]              │
│       mesečno?               │ [ svoje pitanje ___________ ] [→]  │
│ 14:31 Klijent: oko 400       │────────────────────────────────────│
│ ...                          │ PITANJA (14:32)                    │
│                              │ Klijent je rekao: "fakture kucamo  │
│                              │ ručno" (14:30), "oko 400" (14:31)  │
│                              │ 1. ...  2. ...  3. ...             │
│                              │ [Kopiraj za Claude]                │
├──────────────────────────────┴────────────────────────────────────┤
│ Posle poziva: [Rezime] [Predlog arhitekture] [Follow-up mejl]     │
│ Raniji pozivi: Jovanović (20.12.) · Marković (18.12.) · ...       │
└───────────────────────────────────────────────────────────────────┘
```

Na telefonu su iste stvari složene jedna ispod druge.

### Pravila za Claudeove odgovore

- Svaki odgovor počinje onim što je klijent zaista rekao, sa citatom i vremenom.
- Sve što ne potiče iz transkripta ili iz foldera sa znanjem nosi oznaku
  **PROVERITI**.
- Skica arhitekture je uvek označena kao pretpostavka, sa nabrojanim
  pretpostavkama.
- Odgovor staje na jedan ekran i na srpskom je.
- Dugmad Pitanja, Na šta paziti i Skica ne pretražuju internet, zbog brzine.
- Dugme Činjenice sme da pretražuje internet i navodi izvore, pa je sporije.

### Kad nešto ne radi

- Ako bot, transkripcija ili Claude otkažu, panel to jasno kaže. Poziv sa
  klijentom se nastavlja bez ikakvog uticaja.
- Ako Claude Code ne odgovori, dugme "Kopiraj za Claude" stavlja isti upit u
  clipboard da se nalepi u Claude aplikaciju.

### Čuvanje podataka

- Transkripti i odgovori čuvaju se dok ih korisnik ne obriše.
- Zvučni snimci brišu se posle 30 dana.
- Korisnik može da obriše ceo poziv jednim potezom.

## 8. Šta se proverava pre gradnje ostatka

Svaka stavka je kratka proba. Ako padne, dizajn se vraća korisniku.

1. **Bot:** da li Vexa na ovoj mašini uđe u pravi Meet poziv sa besplatnog
   naloga, daje tekst uživo preko lokalnog Whispera na kartici, i čuva zvuk za
   drugi prolaz.
2. **Model:** Whisper large-v3 naspram srpskog dotreniranog modela
   (`Sagicc/faster-whisper-large-v3-sr`) na 5–10 minuta snimka. Korisnik snimi
   probni Meet razgovor na srpskom sa engleskim terminima, pročita oba
   transkripta jedan pored drugog i izabere. Gleda se tačnost, pismo i engleski
   termini usred srpske rečenice.
3. **Brzina Claudea:** koliko prođe od pritiska do prvog teksta i do celog
   odgovora, sa oko 10 minuta transkripta i folderom sa znanjem. Cilj je prvi
   tekst do 20 sekundi. Ako najtačniji model to ne postiže, izmerene brojke idu
   korisniku na odluku. Proveriti da se troši pretplata, a ne API.
4. **Limit:** kako se ponaša poziv od 60 minuta sa botom na besplatnom nalogu.

## 9. Kako znamo da je gotovo

- Poziv vođen sa telefona: tekst se pojavljuje u panelu na laptopu za nekoliko
  sekundi.
- Dugme Pitanja vraća odgovor u dogovorenom formatu, sa citatima, do 20 sekundi.
- Posle poziva konačan transkript je u arhivi i može da se otvori raniji poziv.
- Kad se bot ugasi usred poziva, poziv ide dalje, a panel prikaže grešku.

## 10. Ko je šta odlučio

**Korisnik:**
- Google Meet ostaje, pozivi sa bilo kog uređaja.
- Vidljiv bot u pozivu je u redu.
- Bez Geminijeve pretplate i bez API ključa.
- Transkripcija na sopstvenoj Linux mašini.
- Claude odgovara samo na dugme ili na otkucano pitanje.
- Claude preko pretplate, lična upotreba.
- Tačnost ispred brzine.

**Moji izbori, korisnik ih može promeniti:**
- Vexa kao bot, Whisper large-v3 kao polazni model.
- Drugi prolaz posle poziva.
- Bot se šalje iz panela lepljenjem linka.
- Skup dugmadi i format odgovora.
- Internet pretraga samo za dugme Činjenice.
- Dugme "Kopiraj za Claude" kao rezerva.
- Tailscale za pristup sa drugih uređaja.
- Rokovi čuvanja podataka.
- Početni šabloni za folder sa znanjem; pravi sadržaj piše korisnik.
- Izbor jezika po pozivu, odgovori uvek na srpskom.
- Cilj od 20 sekundi odnosi se na prvi tekst, a odgovor se ispisuje kako nastaje.
- Model za transkripciju bira korisnik na sopstvenom probnom snimku.
- Prva verzija pokriva samo pozive koje korisnik sam otvara.
- Ime klijenta povezuje poziv sa briefom i ranijim pozivima.
- Folder sa znanjem se uređuje van panela.
- Upozorenje u 50. minutu poziva.

## 11. Ostavljeno graditelju

- Tehnologija panela i servera.
- Format u kom se čuvaju transkripti i arhiva.
- Podešavanje bota i Whispera.
- Tačan tekst uputstava za Claude i izbor Claude modela.
- Način automatskog pokretanja servisa na Linux mašini.

## 12. Otvoreno

- **Pristup Linux mašini.** Gradnja se odvija u Claude sesiji na samoj Linux
  mašini, gde je Claude aplikacija već instalirana (odluka korisnika). Ovaj
  dokument je polazna tačka te sesije. Njen prvi korak je da utvrdi stanje
  mašine: distribucija, Docker, NVIDIA drajveri, da li je stalno upaljena i da
  li karticu koristi još nešto. Korake koje može samo korisnik (prijava u
  Claude Code pretplatom, Tailscale nalog) radi korisnik.
- **Trajanje poziva.** Sa botom u pozivu svaki poziv potpada pod limit od
  60 minuta. Ako pozivi često traju duže, treba odluka: bot izlazi oko
  50. minuta, poziv se nastavlja na novom linku, ili domaćin uzima Workspace.
