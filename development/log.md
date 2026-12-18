# AutoZombie arenduslogi

Siin on kuupäevade kaupa kirjas arendusotsused, muudatused ja kontrollid. Pikemad lood on [arendusblogis](blog/README.md).

## 2026-12-18

- Kontrollisin enne commit’i rallivaadetest taastumist ja Dig Up Treasure’i töövoogu. Automaattestidest läbis 237 ja vahele jäi 11. Salvestatud mängupilte eraldi ei kontrollinud ega päris mängus katseid teinud.

## 2026-12-11

- Tuvastasin jooksva rallisessiooni ajal, et Last War oli Chat-vaates ja rallitsükkel ootas kaardi märguannet. Lisasin `autozombie/agent.py` rallitsüklisse taastumise. Tundmatus vaates proovib agent kuni kolm korda, vähemalt kolmesekundiliste vahedega, tagasikäsku. Kui kaart ei taastu, salvestab agent ekraanipildi ja jätkab jälgimist sessiooni lõpuni. Kaardi tuvastamisel jätkub rallide otsimine. Uuendasin `docs/agent.md`.
- Automaattestid: `unittest discover -s tests` käivitas 241 testi. 230 läbisid ja 11 jäeti vahele. Salvestatud mängupildid: Chat-vaate ja maailmakaardi taasesitus kinnitas ühte simuleeritud tagasikäsku ning kaardi tuvastamist. Otsekontroll: BlueStacksist lugesin Chat-vaate. Kontrollimise ajaks oli vaade vahetunud ja senine sessioon saatis taas liitumiskäske. Uut taastumisloogikat jooksvas sessioonis ei käivitanud.
- Täpsustasin rallidest taastumist kasutaja kirjeldatud meeskonnavalikus ja teise mängija baasi juures. `autozombie/agent.py` rakendab katsete piiri ka tuvastatud menüüdele. `autozombie/rally_join.py` otsib püsiva meeskonnavaliku kohal vaba maastikku, kuhu saab paneeli sulgemiseks vajutada. `autozombie/hunter.py` tuvastab mängija profiili pealkirja ja sulgemisristi kahe uue malliga. Kaardil avatud ruudumenüü puhul kasutatakse tagasikäsku. Uuendasin `docs/agent.md`.
- Automaattestid: 245 testi, 234 läbisid ja 11 jäeti vahele. Salvestatud mängupildid: taasesitasin kaks meeskonnavalikut ja kaks mängija profiili. Kõigi puhul tuvastas agent sulgemistegevuse ning jätkas pärast kaardikaadrit. Päris mängus uusi sulgemistegevusi ei katsetanud.
- Lisasin `autozombie/dig.py` töövoo alliansivestluse Dig Up Treasure jaoks. `Agent.run` annab Dig-ile rallide ees eelisjärjekorra. Töövoog avab ekskavaatori märguande, järgib mängus olevat koordinaadilinki, kontrollib meeskonda ja jälgib sama kohta preemia ilmumiseni. Saadetud marsi kordamist piirab sessioonis nähtud lingi kontroll. `docs/agent.md` kirjeldab vajalikke tuvastusmalle. Vaatasin avalikke mängukaadreid ja BlueStacksi otsepilti. Kasutaja mänguvaates puudusid kontrollimise ajal kaevamise märguanne ja preemia. Dig-töövoog vajab aktiveerimiseks kohalikku kalibreerimiskomplekti. Käimasolev rallisessioon jätkus.
- Automaattestid: 248 testi, 237 läbisid ja 11 jäeti vahele. Uued testid kontrollisid tehislike tuvastusmallidega Dig-i eelisjärjekorda, koordinaadilingi kaudu marsi saatmist, sama ala preemia kinnitamist ja puuduva kalibreerimise käitumist. Dig-i päris mängus ei käivitanud.

## 2026-11-29

- Kontrollisin enne commit’i rally-tuvastuse, vahelejätmise logimise ja liitumise viivituse muudatusi. Automaattestid: 225 läbisid ja 11 jäeti vahele.

## 2026-11-27

- Kontrollisin taustal rally-agendi käivitamisel ilmnenud ADB viga. BlueStacksi ADB seadmete loend oli tühi ja töötav BlueStacksi protsess kuulas aadressil `127.0.0.1:5556`. Pärast ühendamist näitas ADB olekut `device` ning `autozombie/device.py` luges 720 × 1280 kaadri. Agenti ei käivitanud ega saatnud mängule sisendkäske.
- Uurisin kell 11.42 vahele jäänud rally't. Selle otsuse kaadrit sessioonis polnud. Salvestatud mängupiltidest kokku pandud kolme reaga vaates jäi Zombie Bossi nimi kolmandal real 4 pikslit üle tuvastusala alumise piiri. Laiendasin `autozombie/rally_join.py` tuvastusala loendi alumise servani. `RallyRunner.try_join` salvestab nüüd vahelejätmisel viimase läbi vaadatud loendikaadri ning logib tuvastatud read, bossid ja vabad neljandad kohad.
- Salvestatud mängupildid: kõigi 33 algkaadri tuvastustulemused jäid samaks. Kokku pandud kolme reaga vaates tuvastas agent pärast parandust kolmanda rea Zombie Bossi ja selle vaba neljanda koha. Automaattestid: 234 testi, neist 223 läbisid ja 11 jäeti vahele. Päris mängus kontrollisin ainult ekraani lugemist. Liitumist ei katsetanud.
- Lisasin `ActivityPacer.before_rally_join` ja `RallyRunner.try_join` kaudu iga rallyga liitumise katsele juhusliku 0–1,5 sekundi viivituse enne vaba koha klikki. Pärast ootamist loeb agent uue kaadri. Automaattestid kontrollisid viivituse piirväärtusi ja seda, et agent ei kliki kadunud kohta. Kokku läbis 225 testi ja 11 jäeti vahele. Päris mängus liitumist ei katsetanud.

## 2026-11-26

- Lisasin `autozombie/launcher.py` stardiakna, kus valitakse BlueStacksi seade, režiim (Golden Zombies / Rallies / Both) ja sessiooni piirid. Nupud **Start** ja **Stop** käivitavad ja peatavad agendi. Agendi logi on näha aknas. Ilma argumentideta käivitus avab nüüd stardiakna. Vana töölaud avaneb nupust **Developer tools…** ja valikuga `--workbench`. `RallyRunner` ja `Agent` said valikulised parameetrid `stop_event` ja `on_log`. Peatamine käib tempo kontrolli kaudu enne iga ekraanipilti. `Build-AutoZombie.ps1` ehitab nüüd `--windowed` EXE-faili ilma konsoolita. `Start-AutoZombie.cmd` käivitab `pythonw.exe`. Uuendasin `README.md`, `docs/user-guide.md` ja `docs/agent.md`.
- Automaattestid: lisasin `tests/test_launcher.py`. 232 testi läbisid ja 11 jäeti vahele. Stardiakna ekraanipildil leidis aken seadme `emulator-5554` automaatselt. Režiimi vahetus lülitas sobimatud väljad välja, töölaud avanes ja avanes uuesti. Ehitatud `dist/AutoZombie.exe` avas akna „AutoZombie“ ja spetsifikatsioonis on `console=False`. Mängule sisendkäske ei saadetud. Start/Stop vajab veel kontrolli päris sessioonis.

- Lühendasin `README.md` kiirjuhendiks. Tõstsin töölaua töövood ja agendi seadistused eraldi juhenditesse ning tehnilise ülevaate ja väljalaske kriteeriumid faili `PLAN.md`. Viisin rally mudeli 13.11.2026 hindamistulemused arenduslogisse ning salvestatud meeskonnavalikute taasesituse juhise faili `MY_STYLE.md`. Kontrollisin 17 kohalikku Markdowni linki koos jaotiste ankrutega ning käivitasin `git diff --check`.
- Valmistasin avaliku GitHubi repositooriumi jaoks ette projekti lähtekoodi, seadistused, mallid, testid ja dokumentatsiooni. Lisasin faili `.gitignore` kohalikud rally kontrollpildid ja kohaliku Claude seadistusfaili. Automaattestid. Käivitasin `unittest discover -s tests`, 214 testi läbisid ja 11 jäeti vahele.
- Sidusin kohaliku AutoZombie Git-hoidla GitHubi repositooriumiga. `origin` osutab projektile `katlintootmaa-cmd/AutoZombie` ja kohalik `main` jälgib haru `origin/main`. Kontrollisin seost käskudega `git remote -v` ja `git status --short --branch`. Kohalik README ja ülejäänud projektifailid jäid kohalikuks.
- Jagasin töö kolmeks. Üks agent töötas ADB ekraanilugemise taastumisega, teine kuldse zombi marsikinnitusega ja kolmas marsikella numbri 9 tuvastusega. Ühendasin muudatused ja lõpetasin marsikinnituse kontrollid.
- Lisasin `autozombie/device.py`, `autozombie/rally_runner.py` ja `autozombie/background_input.py` kaudu kuni kolm taastamiskatset ajutise ADB lugemisvea või vale mõõduga kaadri järel. Jätkamiseks peab samast seadmest tulema 720 × 1280 pilt ja Last War peab olema aktiivne. Kohalikus rally-logis `runs/rally/20261126T133557/log.jsonl` on kolm 15 sekundi ajalõppu. Kõigil kolmel korral taastus lugemine esimesel katsel.
- Muutsin `autozombie/agent.py` ja `autozombie/hunter.py` nii, et kuldse zombi rünnak kinnitatakse sama meeskonna uue väljuva marsi järgi. Saadetud March-käsud ja kinnitatud rünnakud loetakse eraldi. Kinnitamata saatmine jääb meelde ning loetakse etteantud March-piiri sisse.
- Lisasin `assets/rally/digit_9.png` päris marsikellast ajaga 00:01:49. 107 salvestatud kella võrdluses lisandus selle 9 lugemine ning ülejäänud 106 lugemid jäid samaks. Positiivne 9 näide oli ühtlasi malli allikas.
- Käivitasin `unittest discover -s tests`. 214 testi läbisid ja 11 jäeti vahele. BlueStacksis töötasid käivitus, valideeritud ekraanipilt ja sessiooni kokkuvõte nulli March-käsuga. Uut marsikinnitust ja jahi mõõdikut kontrollisin testides ning salvestatud marsijärjekordadel. Täispika kuldsete zombide jahi tulemus uue kinnitusega vajab veel mõõtmist.
- Lõin Aianduse projekti eeskujul arenduslogi, blogi sisukorra ja kolm tagasivaatavat postitust. Sidusin need `README.md`-ga ja lisasin logi täiendamise korra faili `AGENTS.md`. Kontrollisin Markdowni kohalikke linke.
- Lisasin juurkausta faili `KÄSKLUSED.txt` faili `.gitignore`. Ajutises Git-hoidlas kinnitas `git check-ignore`, et reegel kehtib juurkausta faili kohta.
- Kontrollisin käivitusfailide, agendi, taustarežiimi ja töölauatööriistade failisõltuvusi. Ajutises proovikoopias töötasid jahi, rally ja marsijärjekorra tuvastus ning mallipõhine simulatsioon. BlueStacksist lugesin 720 × 1280 kaadri ja lõpetasin proovikäivituse nulli March-käsuga. Testkeskkonnas peatus töölaua avamine Tcl-i `init.tcl` veaga nii originaalkaustas kui ka proovikoopias. Leidsin, et suurimad eraldi arhiveeritavad materjalid on varasemad sessioonid, mängustiili salvestused ja YOLO katsed. Agendi varasemate sihtmärkide mälu on failis `runs/target-memory.npz`.
- Kirjutasin `README.md` algusse AutoZombie projekti ülevaate, kuus funktsiooni, tehnilise ülesehituse, etapiviisilise arendusplaani ja väljalaske kriteeriumid. Kontrollisin jaotisi, funktsioonide arvu ja kohalike linkide sihtfaile. Avaldasin plaaniosa faili `README.md` kujul [GitHubis](https://github.com/katlintootmaa-cmd/AutoZombie) ning võrdlesin avaldatud sisu kohaliku plaaniosaga.
- Lisasin `Build-AutoZombie.ps1` ehitusskripti ning pakkisin PyInstalleri abil `dist/AutoZombie.exe`. `autozombie/paths.py` kopeerib EXE vaikefailid esmakäivitusel kausta `%LOCALAPPDATA%\AutoZombie`. Uuendasin käivitusjuhendit ja lisasin [arendusblogi postituse](blog/windows-exe.md).
- Automaattestid: 214 läbisid, 11 jäeti vahele. Eraldi kausta kopeeritud EXE avas töölaua ja simulatsiooni Windowsi süsteemiteega, analüüsis salvestatud sihtmärgipilti ning kirjutas tulemuse kasutajakausta. Korduval käivitusel säilis muudetud seadistus. Ühendamata seadme proovis käivitas EXE BlueStacksi ADB ja tagastas seadme oleku vea.
- Päris seadme kontroll: lugesin ADB adapteriga BlueStacksi seadmelt `emulator-5554` 720 × 1280 ekraanipildi. Mängule sisendkäske ei saadetud.
- Nimetasin eestikeelsed Markdowni failid ja kaustad ingliskeelseks: `arendus/logi.md` → `development/log.md`, `arendus/blogi/` → `development/blog/` koos postitustega (`bluestacks-background.md`, `golden-zombie-search.md`, `march-confirmation.md`, `windows-exe.md`), `docs/kasutusjuhend.md` → `docs/user-guide.md` ning agendid `zombie-architect`, `zombie-developer`, `zombie-tester` ja `zombie-reviewer` (`agents/` ja `.claude/agents/`). Uuendasin viited ja logi vanad ankrud ingliskeelsete pealkirjade järgi. Kõigi 22 Markdowni faili kohalikud lingid ja ankrud avanevad.

## 2026-11-25

- Lisasin `--background` valiku kuldsete zombide jahile ja rally’dega liitumisele. Mängukäsud lähevad Androidile ADB kaudu. BlueStacksis kontrollisin puudutust, kaardi lohistamist, mõlemas suunas suumimist ja tagasinuppu.
- Seadsin jahi põhipaariks kaks eri meeskonda, kellele agent esimesena sihtmärgi leiab. Tagasiteel klikib agent vastava meeskonna portreel ja otsib järgmist sihtmärki selle ümbruses. Pärast March-käsku jätkab ta samas piirkonnas. Kaart liigub edasi pärast nähtavate kandidaatide kontrollimist.
- Lisasin kullakaevanduse välistamise ja kuldse zombi näo ning kiivri tuvastuse eri suurustel. Salvestatud lähivaadete kontrollis tulid esile varem vahele jäänud zombid. Kullakaevanduse ja mängijabaasi näited jäid kõrvale.
- Lisasin keskvaate ja kuni kaheksa kattuva kõrvalvaate otsingu ning `autozombie/hunt_diagnostics.py` ja `autozombie/hunt_metrics.py` abil kaardilõigud ja aja mõõtmise olekust Returning järgmise sama meeskonna marsini. 196 testi läbisid ja 11 jäeti vahele. Mõõtmist kontrollisin salvestatud piltidel ja BlueStacksi käivitust katses, kus March-käske ei saadetud.
- Üks rally-sessioon lõppes ADB ajalõpu tõttu pärast 32 logitud liitumist. See juhtum andis põhjuse lisada lugemise taastumine. Juhtum on kirjas kohalikus logis `runs/rally/20261125T154123/log.jsonl`.

## 2026-11-14

- Katsetasin olemasoleva suumiga kaardil jahti ning jälgisin meeskonna valikut. Kohalikus sessioonilogis `runs/rally/20261114T003457/log.jsonl` on 14 rünnakut tollase kinnituse järgi. Sessiooni lõpetas Windowsi kasutajasisendi kontroll.

## 2026-11-13

- Algse prototüübi töövood hõlmasid BlueStacksi piltide kogumist, mallipõhist tuvastust, rally ekraanide õpetamist ja klikkideta rünnaku simulatsiooni. [Projekti algne töövoog](../docs/user-guide.md#attack-simulation)
- Rally ekraanietappide õpetamiseks vaatasin üle 28 pilti ja parandasin üheksa märgendit. Eraldi hindamisseansil tundis mudel õigesti ära kolm pilti neljast ja jättis neljanda määramata. Rally info etapil oli vaid üks õppepilt ning muu rally ja blokeeritud liitumise kohta puudusid õppepildid. [Rally’de õpetamise juhend](../docs/user-guide.md#golden-zombie-rally-training)
