# Guida alle verifiche

Comandi da eseguire e obblighi di verifica sono in [AGENTS](../AGENTS.md#verification-and-wrap-up);
qui restano prerequisiti, precauzioni e prove non coperte dalla suite.

## Prerequisiti e sicurezza dei dati

Preparare l'[ambiente di test](../CONTRIBUTING.md#1-set-up-a-test-environment)
separatamente dal servizio. `requirements/test.txt` include gli SDK importati
dai test e `tzdata`. Per JavaScript usare la versione LTS attiva di Node.
I test usano `unittest`, SDK simulati e mock dei comandi CLI per skill e
plugin: non richiedono Copilot autenticato né systemd.

I test Python del backend importano [isolated_env.py](../tests/isolated_env.py)
prima di creare l'applicazione. Il modulo imposta `HOME`, `USERPROFILE` e
`LOCALAPPDATA` temporanei, rimuove alcune variabili di credenziali e configurazione
e imposta i percorsi delle CLI dei provider su file inesistenti.
Le applicazioni di prova si creano con `create_test_backend()` e la
factory `create_app(config)`; importare `app.py` non inizializza il runtime né
crea dati. L'isolamento vale con la suite e con un singolo file, su Linux, macOS e
Windows; non impostare `PYTHONPATH` o variabili d'ambiente aggiuntive per
eseguire i test.

`test_http_behavior.py` avvia Uvicorn su un socket locale e controlla i
comportamenti pubblici tramite richieste e risposte HTTP; alcune prove usano
HTTPS. I restanti test di route usano `TestClient` di Starlette in un contesto
che esegue il lifespan completo; i test di servizi e provider simulano le
dipendenze esterne.

I test opt-in che usano runtime reali sono esclusi dalla suite standard; quando
abilitati, operano su sessioni e directory temporanee. Non usare sessioni
personali per prove di eliminazione o riavvio.

## Installer e ciclo di vita del servizio

`test_install_linux.py` esegue gli script in un clone temporaneo con un
`PATH` ristretto: `sudo`, `systemctl` e i comandi di rete sono sostituiti
da stub, senza fallback agli eseguibili dell'host. Verifica che un clone
estraneo non tocchi il servizio e che `update` non arresti neppure
l'istanza del clone corrente. Verifica anche default, porta esplicita
inoltrata dal bootstrap, mantenimento senza opzione e rifiuto delle porte
errate o occupate. Una home o un clone temporanei da soli non
isolano il servizio di sistema.

`test_install_macos.py` fa lo stesso per `deploy/macos/`, con `launchctl` simulato,
e gira anche su Linux; su macOS usa `/bin/bash` 3.2. Non prova il comportamento
reale di launchd: prima del rilascio collaudare su un Mac installazione, riavvio
dalle Impostazioni, stop, avvio al login e disinstallazione. Su macOS
`test_install_linux.py` fallisce, perché gli script Linux richiedono strumenti GNU.

`test_provider_readiness.py` verifica CLI, SDK e file credenziali senza
eseguirli; `test_service_readiness.py` verifica che la sonda HTTPS riconosca
la pagina di login e segnali listener estranei o timeout. Su Linux eseguire
come utente non root (altrimenti i test degli installer vengono saltati):

```bash
BUREAU_TEST_INSTALL_SYSTEMD=1 .venv/bin/python -m unittest discover -s tests -p 'test_install*.py'
.venv/bin/python -m unittest discover -s tests -p 'test_*readiness.py'
```

Il test Windows `tests/test_windows_install.ps1` controlla sintassi PowerShell,
configurazione della porta, appartenenza del task e rifiuto dell'aggiornamento
su istanza attiva, con
comandi di sistema simulati. `tests/test_windows_installer_prompts.ps1` verifica
le scelte interattive della porta e della cartella;
`tests/test_windows_uninstall.ps1` verifica disinstallazione e reinstallazione
con operazioni di servizio simulate. Il ciclo Windows completo è
in `tests/run_windows_tests.ps1`. I test simulati non dimostrano l'installazione
da zero: prima del rilascio, collaudare due host puliti, uno Linux e uno
Windows, inclusi avvio HTTPS, stop con porta libera, avvio al boot su Linux o
al login su Windows, aggiornamento e disinstallazione. Ripetere su una porta
non predefinita e verificare invio e test di trasferimento tra porte diverse.
Verificare che un host senza provider mostri l'avviso ma consenta accesso alle Impostazioni;
autenticazione e primo turno vanno provati solo con account e sessioni dedicati.

L'accesso root su Windows è provato con l'helper reale ma non elevato. Il prompt UAC va
collaudato a mano su Windows: conferma, annullamento, `bureau-root whoami /groups`
con livello High, revoca, riavvio di Bureau e `stop.ps1` con l'accesso attivo.

Su Linux e macOS i test simulano `sudo`. Su macOS collaudare a mano password errata,
errore senza `timestamp_type=global`, `sudo -n` da un agente, rinnovo oltre 5 minuti,
scadenza, revoca e riavvio di Bureau con l'accesso attivo.

## Comandi

```bash
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m unittest discover -s tests -p 'test_app.py'   # un solo file
.venv/bin/python -m unittest discover -s tests \
  -p 'test_http_behavior.py' # HTTP su socket
node tests/run_js_tests.js
node --check static/app.js
git -c core.whitespace=cr-at-eol diff --check
```

Il runner Node esegue in sequenza e in processi separati tutti i file
`tests/test_*.js`, stampa l'esito di ciascuno e restituisce un codice diverso
da zero se almeno un test fallisce. Per una verifica mirata si può ancora
eseguire direttamente, ad esempio, `node tests/test_markdown.js`. I test
importano i moduli ES effettivamente serviti, con DOM e dipendenze simulate.
I test del bootstrap e del service worker possono eseguire gli script interi
in una VM. `test_http_behavior.py` verifica MIME e accessibilità dei moduli e
lo stream SSE su socket; `test_job_events.py` verifica replay, snapshot e
perdita del cursore. I nomi in `tests/` indicano l'area coperta.

## Aggiornamenti da GitHub Release

`test_service_updates.py` usa repository Git temporanei e risposte API
simulate: copre paginazione e identità del repository, tag leggero/annotato,
ordinamento SemVer, release pubblicate rispetto a bozze e prerelease, conferma
immutabile, tag spostato, branch personale, detached HEAD, commit intermedi,
modifiche locali e blocchi di servizio. `test_service_updates.js` verifica
note trattate come testo, conferma e verifica del commit dopo il riavvio.
Questi test non contattano GitHub né usano credenziali:

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_service_updates.py'
node tests/test_service_updates.js
```

Il collaudo reale è separato e usa, su Linux e Windows, cloni, dati e istanze
supervisionate di prova distinti dal servizio in uso. Configurare accesso Git
e `gh` in lettura per l'utente effettivo del servizio; la pubblicazione richiede
credenziali di scrittura gestite dal manutentore. Concordare due tag e commit
distinti, con B successivo ad A; verificare repository, visibilità privata e
disponibilità dei tag prima di pubblicare, senza sovrascrivere nulla.

Installare A su entrambi gli host e verificare che non sia proposto alcun
aggiornamento. Verificare che commit intermedi, tag senza release, bozze e
prerelease non generino avvisi, e che un errore di accesso sia esplicito.
Pubblicare B con note riconoscibili: verificare proposta e note, blocco con
modifiche locali e, dopo conferma, nuova istanza sullo SHA di B con dati e
preferenze conservati. Ripetere il controllo: nessun aggiornamento. Registrare
host, tag, ID release, SHA mostrato ed effettivo ed esiti senza credenziali.
Nessuna pubblicazione o pulizia remota è implicita nel collaudo.

`git diff --check` ignora i file untracked: controllarli a parte. Sui file CRLF
elencati in AGENTS segnala ogni riga come spazio finale, da cui
`-c core.whitespace=cr-at-eol`. Non riavviare il servizio condiviso per
modifiche documentali.

Eseguire le verifiche su Linux a ogni modifica e anche su Windows quando
la modifica tocca percorsi, file, processi o script PowerShell; su macOS quando
tocca `deploy/macos/`, la supervisione launchd o il rilevamento degli indirizzi.
Su Windows si eseguono inoltre i test PowerShell
`tests\test_windows_*.ps1` con `powershell.exe -NoProfile -File`; usano
`.venv\Scripts\python.exe`. Per l'intero ciclo Windows, inclusi suite Python,
JavaScript, controllo sintassi, whitespace e i test PowerShell, eseguire
dalla radice:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\run_windows_tests.ps1
```

Il runner installa prima `requirements/test.txt` con `constraints.txt` nel
virtualenv Windows: aggiunge gli SDK richiesti dai test e `tzdata`, senza
configurare o autenticare CLI provider. Richiede quindi accesso a PyPI, Node.js
e Git; restituisce un codice diverso da zero se una verifica fallisce e
continua a eseguire le verifiche rimanenti.

Anche nel repository pubblico non sono previsti workflow GitHub Actions, né
per le PR né per le release. Il contributore riporta piattaforma, comandi ed
esiti nella PR; non si esegue codice esterno non revisionato sugli host
autenticati. Prima di ogni release il manutentore verifica lo stesso candidato
su Linux e Windows con le suite locali e gli smoke CLI/SDK autenticati.
Solo dopo pubblica manualmente il tag del commit verificato e crea la GitHub
Release da quel tag, ad esempio `gh release create v0.8.0 --verify-tag`,
usando le note pertinenti del CHANGELOG. Non ci sono artefatti da caricare.

## Verifica delle lingue

`test_locales.py` verifica negoziazione e persistenza, cataloghi composti,
parità delle chiavi e dei parametri, riferimenti dichiarativi e parametri
statici Python e una lingua fittizia. `test_i18n_bootstrap.js` verifica anche
il caricamento delle pagine reali, i plurali e le chiavi mancanti. I controlli
statici non sostituiscono la revisione dei testi emessi e dei riferimenti
costruiti dinamicamente. Per le modifiche
multilingua eseguire anche i test dei servizi e provider interessati.

Su browser verificare login e cambio italiano → inglese → italiano, nomi
accessibili e navigazione da tastiera, job attivo e job salvato dopo il
riavvio. Ripetere su Windows con percorsi contenenti spazi; la consegna
push effettiva richiede la prova Android descritta sotto.

## Tour

`node tests/test_guided_tour.js` verifica il primo avvio, la navigazione,
la chiusura, il ripristino della vista e i bersagli non disponibili.
Su un'istanza di prova EN/IT verificare l'avvio automatico in un profilo
nuovo, che non si ripeta al ricaricamento e che si possa riaprire da
**Impostazioni → Servizio → Guida**. Usare Tab, Invio ed Esc anche a schermo stretto;
verificare le posizioni dell'overlay e il ritorno del focus. Provare senza
dati e con progresso simulato: stessa chat e bozza, nessun invio, job che
si aggiorna durante e dopo la guida.

## Limiti della suite

Su Linux, `test_install_systemd.py` verifica l'installer con sudo e systemd
simulati e, se disponibile, `systemd-analyze verify` sull'unità generata.
Non installa né avvia un servizio reale; la prova effettiva richiede una
macchina di test con systemd.

Su Windows i test PowerShell non registrano task reali.
`test_windows_migrate_data.ps1` verifica la migrazione su directory temporanee
e processi simulati.
`test_windows_cleanup_data.ps1` verifica la pulizia su dati temporanei.

La suite standard verifica il login Bureau e HTTP(S) locale, non le CLI reali
dei provider, l'autenticazione remota o il servizio installato. I test del
riavvio Windows simulano la supervisione: dopo modifiche al deployment provare
su un Windows di prova avvio all'accesso senza finestre visibili, migrazione
del task precedente, log del lanciatore, arresto dell'albero di processi,
riavvio dalla UI e HTTPS (vedere [gestione del servizio](guide/README-it.md#gestione-del-servizio)).
Per modifiche di integrazione verificare help e flag della CLI installata e,
su dati di prova, nuova sessione, ripresa e consumi.

Per la documentazione: link e file locali esistenti, affermazioni verificate su
codice e storia Git, nessuna istruzione duplicata o contraddittoria. Un link in
Markdown non carica il documento collegato; in Copilot `/instructions` mostra i
file caricati.

## Verifica delle push su Android

I test simulano il servizio push e verificano la cifratura, ma non dimostrano
la consegna su un telefono. Su un dispositivo di prova, con HTTPS attendibile,
attivare le push e inviare quella di prova dalle impostazioni. Avviare poi un
turno e una domanda interattiva Copilot, chiudere la PWA e verificare cartella,
titolo e anteprima degli avvisi con schermo spento e dopo un periodo di
inattività. Aprire la chat dall'avviso,
anche con sessione scaduta, e rispondere alla domanda. Ripetere con il telefono
temporaneamente fuori dalla rete privata e con risparmio energetico; verificare
anche la disattivazione e un riavvio del servizio. Non usare dati o sessioni
personali per prove di eliminazione.

## Verifiche SDK con runtime reale

Prove **opt-in** contro la CLI autenticata: **consumano crediti** e la suite
standard le salta. Nel checkout attuale `isolated_env.py` sovrascrive
`COPILOT_BIN` con un percorso inesistente anche per queste prove. I comandi
seguenti le selezionano, ma `BUREAU_TEST_REAL_SDK=1` da solo non ripristina
il percorso della CLI.

```bash
BUREAU_TEST_REAL_SDK=1 .venv/bin/python -m unittest discover -s tests -p 'test_sdk_compatibility.py' -v
BUREAU_TEST_REAL_SDK=1 .venv/bin/python -m unittest discover -s tests -p 'test_sdk_interactions_real.py' -v
BUREAU_TEST_REAL_SDK=1 .venv/bin/python -m unittest discover -s tests -p 'test_sdk_interactions_real.py' -k test_phase_two_real -v
BUREAU_TEST_REAL_SDK=1 .venv/bin/python -m unittest discover -s tests -p 'test_sdk_interactions_real.py' -k test_rewind_real_both_modes_on_sacrificial_session -v
BUREAU_TEST_REAL_SDK=1 .venv/bin/python -m unittest discover -s tests -p 'test_sdk_interactions_real.py' -k test_copy_real_preserves_history_and_uses_target_directory -v
```

Il codice di prova usa un `HOME` temporaneo in cui copia, se presente,
l'intero `~/.copilot/config.json` del profilo di partenza, non solo il login.
Crea sessioni e file sacrificabili (il rewind solo in un repository temporaneo) e
non riavvia il servizio. Usa un modello OpenAI del catalogo senza versione
fissata; Auto si prova a parte.

Rieseguirle dopo aggiornamenti dell'SDK o del protocollo: la compatibilità non
si deduce dalla versione e i mock non dimostrano il runtime reale, in
particolare l'ordine degli eventi rispetto ai callback e l'ACK
`user_input.completed`.

### Prova del loop condiviso Copilot/Claude

[sdk_shared_loop_real.py](../tests/sdk_shared_loop_real.py) usa
direttamente i due SDK installati, non i manager di Bureau né gli SDK simulati.
Non importa credenziali dal profilo personale: l'utente prepara un profilo
temporaneo già autenticato per entrambi i provider e vi crea il file vuoto
`.bureau-test-profile`. Il runner imposta `HOME` sul profilo e
`COPILOT_HOME` sulla sua sottodirectory `.copilot`, rimuove le variabili
d'ambiente comuni che contengono token, crea workspace sacrificabili,
non stampa prompt o credenziali e cancella le
sole sessioni create dalla prova. La prova genera due turni reali per SDK e può
consumare quota.

Prima calibrare separatamente ogni host e annotare la soglia scelta:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\run_sdk_shared_loop_real.ps1 -Calibrate
```

Su Windows, creare un profilo temporaneo già autenticato con entrambi i
provider e aggiungervi il marcatore richiesto:

```powershell
$probeProfile = "C:\percorso\profilo-di-prova"
New-Item -ItemType Directory -Force $probeProfile | Out-Null
New-Item -ItemType File -Force (Join-Path $probeProfile ".bureau-test-profile") | Out-Null
```

Non copiare le credenziali del profilo personale. Usare un account Windows
dedicato se l'autenticazione finisce in un archivio condiviso a livello utente.
Con gli SDK installati nel virtualenv, indicare il profilo e i percorsi effettivi
delle due CLI; sostituire `800` con la soglia calibrata per questo host:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\run_sdk_shared_loop_real.ps1 `
  -ProfilePath $probeProfile `
  -CopilotPath "C:\percorso\copilot.exe" `
  -ClaudePath "C:\percorso\claude.exe" `
  -ThresholdMs 800
```

Il runner usa `.venv\Scripts\python.exe`, imposta e poi ripristina le variabili
d'ambiente opt-in, e seleziona esplicitamente `ProactorEventLoop`. La prova
confronta avvio, streaming e chiusura dei due SDK sullo stesso loop: avvia i
client insieme, prova un turno per SDK alla volta, poi entrambi i turni in
concorrenza e infine la chiusura simultanea. Riporta versioni SDK/CLI, identità
loop/thread, sovrapposizione, callback indipendenti e intervallo massimo fra
tick. Include un blocco sincrono indotto oltre soglia per verificare che il
rilevatore lo segnali.

Registrare l'output non sensibile separatamente per Linux e Windows.

### Verifiche Windows del runtime asincrono

Per eseguire le prove simulate del runtime dal repository Windows, senza
avviare il servizio né inviare prompt reali:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\run_phase3_windows.ps1 -Full
```

Il runner usa il virtualenv esistente e non installa dipendenze; `-Full`
aggiunge la suite Python, i test JavaScript e il controllo del diff. Le prove
di sottoprocesso e listener verificano il Proactor, entrambe le pipe e la
terminazione del figlio. I test simulati non sostituiscono le verifiche sul
task pianificato e sul riavvio HTTPS con il controllo del lock dopo il riavvio.

Per controllare il riavvio reale, dopo aver usato Copilot e Codex avviare
`tests\check_phase3_windows_restart.ps1` dalla radice, indicando `-Port` se
la porta non è `7891`. Lo script identifica il
processo in ascolto e i suoi discendenti, chiede di riavviare dalla UI e
controlla che i processi osservati siano terminati. Non ferma processi e non
prova l'assenza di figli creati dopo lo snapshot. Dopo il ritorno in HTTPS,
rieseguire lo smoke Copilot: il nuovo runtime deve acquisire il lock del profilo.
La sola presenza del file `bureau-sdk.lock` non indica un lock trattenuto.

## Verifiche Claude

[test_claude_provider.py](../tests/test_claude_provider.py) sostituisce
`claude_agent_sdk` con un modulo simulato e non richiede pacchetto né login.
Dopo aggiornamenti di `claude-agent-sdk` o del CLI Claude verificare a mano, su
una directory sacrificabile e con un modello economico: nuova chat e ripresa con
lo stesso ID, streaming e tool in Agent, interruzione (`terminal_reason`), uso
mostrato durante il turno ma assente dopo riapertura, UUID della risposta uguale
tra flusso e transcript, `list_sessions()`, rinomina ed eliminazione. Usare uno script esterno
con ambiente virtuale temporaneo (per non importare il backend sul profilo
reale), un modo permessi restrittivo (`dontAsk` con i soli strumenti necessari)
ed eliminare le sessioni create.

Comandi locali come `/context` non consumano crediti: utili per controllare
quali file di istruzioni carica il CLI in una data directory.

## Verifiche Codex

`test_codex_provider.py` avvia un app-server simulato in un sottoprocesso dello
stesso interprete: verifica JSON-RPC, paginazione, sessioni native, streaming,
permessi, allegati, interruzione, timeout e disconnessioni senza login o consumi.
`node tests/test_codex_provider.js` verifica controlli provider, catalogo separato
e stato CLI.

Dopo aggiornamenti del CLI, confrontare `codex --help`, `codex app-server --help`
e gli schemi generati da `codex app-server generate-json-schema --out <directory>`.
Per verificare il CLI installato senza login né consumo di quota:

```sh
BUREAU_TEST_CODEX_CLI=1 .venv/bin/python -m unittest discover -s tests -p 'test_codex_compatibility.py' -v
```

Il test usa `codex` dal `PATH` (o `BUREAU_TEST_CODEX_BIN`), un `CODEX_HOME`
temporaneo e un modello HTTP simulato su loopback. Verifica ripresa dopo il
riavvio, cronologia, elenco, rinomina, fork completo e parziale, steering,
interruzione e cancellazione. Non verifica il piano o i limiti di un account.

Per la prova reale usare una directory e un `CODEX_HOME` temporanei, con il solo
login copiato privatamente: verificare nuova sessione, due turni separati da una
chiusura/riapertura dell'app-server, cronologia e modello, elenco, rinomina,
interruzione e cancellazione dei soli thread sacrificabili. I turni reali
consumano quota; non usare sessioni personali per queste prove.

## Verifiche Antigravity

`test_antigravity_provider.py` simula ACP in un sottoprocesso e verifica
streaming, approvazione, cronologia, interruzione e catalogo senza login.
Dopo aggiornamenti della CLI confrontare `agy acp --help` e provare su una
sessione sacrificabile creazione, due turni con ripresa dopo il riavvio del
runtime, cronologia e cancellazione. I turni reali consumano quota e Agent
approva automaticamente gli strumenti.

## Smoke test API dei provider

[`utilities/smoke_providers.py`](../utilities/smoke_providers.py) è opt-in e
agisce solo tramite le API HTTP dell'istanza Bureau. Richiede login, HTTPS e
la CA locale in `bureau_tls/ca.crt`; verifica i provider attivi (o quello
indicato), nuova chat, primo turno, ripresa e abort se supportato, poi tenta di
eliminare la chat creata. Se la risposta all'eliminazione non arriva, l'esito
può essere incerto: verificare nell'istanza la chat indicata nel riepilogo.
I prompt non vanno reinviati automaticamente.

```bash
.venv/bin/python utilities/smoke_providers.py
.venv/bin/python utilities/smoke_providers.py --url https://localhost:7891 --provider codex
.venv/bin/python utilities/smoke_providers.py --yes
```

I prompt consumano crediti reali e, in modalità Agent, i provider possono
approvare strumenti automaticamente. Lo script mostra l'avviso e chiede
conferma prima di collegarsi; `--yes` salta solo la conferma, non la richiesta
della password.
