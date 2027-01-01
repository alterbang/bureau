# Architettura e decisioni tecniche

[Read in English](ARCHITECTURE-en.md)

Bureau è il livello di controllo web tra il browser e i runtime dei provider.
Quasi tutti girano sul computer host; Copilot Studio è raggiunto tramite
Direct Line. Bureau serve una sola persona su una LAN fidata: non ospita i
modelli, non isola i processi degli agenti e non è pensato per Internet.
Per installazione e uso vedi la [guida](guide/README-it.md); per sviluppare,
parti da [CONTRIBUTING](../CONTRIBUTING.md), [AGENTS](../AGENTS.md) e
[TESTING](TESTING.md). Codice e test prevalgono sulla documentazione.

## Sommario

- [Panoramica e percorsi nel codice](#panoramica-e-percorsi-nel-codice)
- [Avvio, struttura e concorrenza](#struttura-dei-moduli) · [Lingua e cataloghi](#lingua-e-cataloghi)
- [Dati e continuità](#dati-e-continuità) · [Comandi e operazioni sulle sessioni](#comandi-locali) · [Consumi e statistiche](#consumi-e-statistiche)
- [Invio, recupero e permessi](#invio-recupero-e-permessi) · [Immagini e anteprime](#immagini-e-anteprime)
- [Provider: Copilot](#runner-sdk), [Claude](#provider-claude), [Codex](#runner-codex), [Antigravity](#runner-antigravity), [Copilot Studio](#provider-copilot-studio)
- [Sicurezza](#confini-di-sicurezza-e-integrazioni) · [Servizio e aggiornamenti](#servizio-e-aggiornamenti) · [TLS](#listener-https-e-certificati) · [Notifiche](#notifiche-web-push)

## Panoramica e percorsi nel codice

Il browser esegue moduli JavaScript senza build e parla con FastAPI/Uvicorn
via HTTPS. Le richieste chat raggiungono il runtime dei job, che delega il
turno all'adapter del provider e pubblica gli aggiornamenti via SSE. Quando
riapre la chat, il browser rilegge la cronologia dal provider; SQLite conserva
lo stato operativo di Bureau, non una seconda copia dei transcript nativi.

| Per intervenire su | Parti da |
| --- | --- |
| Avvio, HTTP, login e confini di accesso | [`app.py`](../app.py), [`bureau/web/app.py`](../bureau/web/app.py), [`runtime.py`](../bureau/web/runtime.py) |
| Invio, avanzamento e riconnessione | [`chat-submit.js`](../static/modules/chat-submit.js), [`chat_submission.py`](../bureau/services/chat_submission.py), [`jobs.py`](../bureau/core/jobs.py), [`job_events.py`](../bureau/core/job_events.py), [`job-controller.js`](../static/modules/job-controller.js) |
| Cronologia e sidebar | [`chat_history.py`](../bureau/services/chat_history.py), [`chat_listing.py`](../bureau/services/chat_listing.py), adapter in [`providers/`](../providers/) |
| Funzionalità specifiche di un provider | [`registry.py`](../providers/registry.py) per le capability, quindi `integration.py`, `runtime.py`, `stream.py` o `history.py` del provider dove presenti |
| Schema, transazioni e recupero | [`db.py`](../bureau/core/db.py), [`migrations.py`](../bureau/core/migrations.py) |
| Frontend, rendering e cataloghi | [`static/app.js`](../static/app.js), [`static/modules/`](../static/modules/), [`locales.py`](../bureau/services/locales.py) |
| Supervisione, TLS e release | [`deploy/`](../deploy/), [`service_control.py`](../bureau/services/service_control.py), [`tls.py`](../bureau/services/tls.py), [`service_updates.py`](../service_updates.py) |

Durante le modifiche, mantieni i confini: usa le capability invece di
condizioni sugli ID provider nel codice condiviso; non bloccare il loop con
SQLite o I/O sincrono; non reinviare i prompt per recuperare uno stato
incerto. Le sezioni seguenti spiegano il motivo e le eccezioni.

## Struttura dei moduli

### Componenti e dipendenze

- [app.py](../app.py): bootstrap del servizio; costruisce `Config`, crea
  l'applicazione ASGI e avvia Uvicorn con TLS. Il codice di uscita permette al
  supervisore di rilanciare il servizio quando il riavvio è richiesto dalla UI.
- [bureau/web/app.py](../bureau/web/app.py): factory `create_app(config)`;
  costruisce FastAPI. Il lifespan inizializza il runtime, applica migrazioni e
  recuperi e, in chiusura, termina job, provider e risorse.
- `bureau/core/` contiene configurazione, accesso SQLite, migrazioni numerate,
  sicurezza, runtime dei job, provider e rewind; `bureau/services/` raccoglie
  i servizi applicativi estratti.
- [static/app.js](../static/app.js), `static/modules/` e [index.html](../static/index.html):
  frontend vanilla con moduli ES, fetch, SSE e Markdown, senza build. `render_static_page`
  sostituisce `{{hostname}}` con l'hostname del server, con escaping HTML e
  `Cache-Control: no-cache`.
  La barra laterale e il tour usano `static/Bureau Logo Small.png`; il clic sul
  logo o sul nome Bureau apre `static/Bureau Logo.png` con la presentazione
  localizzata.
- [requirements/base.txt](../requirements/base.txt) elenca le dipendenze
  comuni; `requirements/copilot.txt` e `requirements/claude.txt` isolano gli
  SDK opzionali. L'aggregatore [requirements.txt](../requirements.txt)
  conserva l'installazione completa. [constraints.txt](../constraints.txt)
  registra le versioni verificate; `utilities/refresh-constraints.sh`
  aggiorna il registro completo. FastAPI e Uvicorn servono HTTPS su Linux,
  macOS e Windows; Werkzeug genera e verifica gli hash delle password.
- [compatibility.json](../compatibility.json) registra le versioni delle CLI
  verificate; `/api/versions` le confronta con quelle rilevate e con le versioni
  SDK nei vincoli. Il confronto è informativo: una differenza non blocca l'uso.
- Non c'è CI: le verifiche si eseguono sugli host reali, Linux, macOS e Windows;
  comandi e limiti sono descritti in [TESTING](TESTING.md).
- Copilot SDK avvia il runtime CLI locale autenticato; Copilot Studio usa Direct Line
  dal backend; Claude usa il CLI Claude Code tramite Claude Agent SDK; Codex usa
  il proprio app-server locale via stdio; Antigravity usa `agy acp` via stdio.
  Rete e gestore del servizio sono configurazioni dell'host.

Le risposte testuali oltre 1 KiB sono compresse con gzip se accettato dal
client e se riduce il corpo, senza nuove dipendenze. Streaming/SSE e immagini
(inclusi SVG) restano invariati. `Vary: Accept-Encoding` vale anche per le
varianti non compresse e i 304 degli asset statici; le risposte compresse non
riusano l'ETag della variante originale.

### Configurazione, lifespan e I/O

`bureau/core/config.py` costruisce una configurazione immutabile a partire
dall'ambiente, inclusa una copia non modificabile delle variabili necessarie ai
processi figli. La factory passa `Config` al runtime web; i moduli non
ricostruiscono percorsi o binari rileggendo l'ambiente.

`bureau/core/db.py` apre le connessioni SQLite con WAL e `busy_timeout`.
`bureau/core/migrations.py` applica le migrazioni numerate in transazione e
`startup_recovery()` ripristina gli stati non terminali a ogni avvio. Il
bootstrap importa `app.py` senza creare file o aprire il database: migrazioni e
recuperi vengono eseguiti nel lifespan, all'avvio dell'applicazione.

Ogni istanza FastAPI prende in prestito dal lifespan il loop già avviato da
Uvicorn: in produzione non crea un secondo thread o loop. Su Windows Uvicorn
usa `ProactorEventLoop` per supportare le pipe dei processi figli. Job e
provider condividono il loop; le route sincrone lavorano su worker e vi
accedono tramite il ponte dell'host, mentre sul loop si usa `await`.
All'arresto il runtime attende le richieste in corso, chiude prima i job e poi
gli adapter; la chiusura del loop e dell'executor resta al server.

Sul loop `db.run_async()` esegue ogni unità SQLite interamente su un worker,
con connessione aperta e chiusa nello stesso thread. Una transazione, incluso
`BEGIN IMMEDIATE`, non attraversa un `await`; non si trasferiscono `g`,
connessioni o cursori. Annullare l'attesa non annulla un commit già in corso:
riconciliare dal DB, senza ripetere operazioni. Anche HTTP sincrono, push,
filesystem pesante e altri I/O bloccanti vanno delegati per operazioni finite.

### Web, provider e verifiche

`bureau/web/runtime.py` registra router FastAPI per autenticazione, chat, job,
comandi, impostazioni, statistiche, push, trasferimenti e pagine statiche. I
servizi per istanza vengono conservati nello stato dell'applicazione; le route
sincrone vengono eseguite su worker. Il middleware ASGI applica sessione,
autenticazione e log; OpenAPI, Swagger e ReDoc sono disattivati.
`providers/claude/`, `providers/codex/` e
`providers/antigravity/` contengono runtime, conversione dei dati e lettura
delle sessioni; `providers/studio/` gestisce Direct Line e le conversazioni
Studio. Codex e Antigravity condividono il trasporto `providers/jsonrpc.py`.
`providers/registry.py` mantiene il catalogo e le capability condivise; gli
adapter incapsulano le operazioni specifiche dei runtime. L'adapter
`providers/copilot/integration.py` collega le sessioni native alle operazioni
Copilot condivise. Il catalogo è esposto da `/api/providers`; non esiste una
scoperta automatica dei provider. Selettore, impostazioni, modalità, cataloghi
modelli e azioni della chat usano le capability dichiarate dal catalogo.
Il core delega ai moduli le operazioni specifiche e non presume che un SDK sia
installato: i requisiti Python sono separati in `base.txt` e nei file dei
provider che ne hanno bisogno. Un modulo assente o non caricabile resta
indisponibile senza impedire l'avvio o cancellare le sue sessioni e preferenze;
le statistiche di un altro provider non devono dipendere da esso.

Le Impostazioni sono un indice (`static/modules/settings-index.js`) con otto
pagine in `index.html`. Ogni impostazione è un blocco `data-settings-item` con
titolo e parole chiave: la ricerca legge questi blocchi, non un elenco separato.
I moduli scrivono nell'indice lo stato della loro pagina con `onSummary`. Indice
e pagina stanno nel pannello centrale, accanto alla barra laterale; se lo spazio
non basta per entrambi se ne vede uno alla volta.

I test costruiscono applicazioni isolate con la factory e una configurazione
temporanea. `TestClient` gestisce il lifespan per i test di route; le verifiche
dei comportamenti osservabili usano richieste e risposte su un listener Uvicorn
locale, anche HTTPS. I test dei servizi e dei provider iniettano dipendenze
simulate. Le prove con i runtime reali dei provider restano opt-in, come
descritto in [TESTING](TESTING.md).

I componenti estratti ricevono il logger dal runtime oppure usano
`logging.getLogger(__name__)`. Se un test raggiunge un simbolo di terze parti
tramite il backend e l'import si sposta, si corregge il test importando dalla
libreria, non si reintroduce l'import in `app.py`.

Il livello dei log Python è persistito in `bureau_settings` e si applica subito:
predefinito ERROR, selezionabili anche WARNING e INFO. Il log di accesso è un
middleware ASGI (logger `bureau.access`), indipendente dal server:
classifica le risposte 4xx/5xx come ERROR e le altre come INFO. Alcuni avvisi
non compaiono nel browser; il filtro non controlla output esterni o log del
gestore del servizio.

## Lingua e cataloghi

`bureau/services/locales.py` compone i cataloghi del core e dei provider
senza importare gli SDK. La lingua è memorizzata in `bureau_settings` per
l'intera istanza: il catalogo pubblico usa `Accept-Language` finché il primo
accesso autenticato non inizializza la scelta; il cambio successivo richiede
autenticazione. Le risposte linguistiche non sono memorizzate nella cache.

I servizi emettono chiavi e parametri serializzabili per i messaggi Bureau;
il confine HTTP risolve i marker nella lingua corrente. I risultati e i
progressi persistiti dei job conservano i marker, così la lettura dopo un
cambio lingua non modifica né riesegue il lavoro. Dati e diagnostiche
originali dei provider restano invariati. Gli stati Bureau nelle cronologie
native sono proiettati nella lingua corrente senza modificare i transcript;
le chiavi dei titoli non assegnati restano nella UI, non nello storage nativo.
Il backend compone titolo e corpo delle push nella lingua corrente al momento
dell'invio; il service worker mostra il payload senza catalogo locale.
`static/i18n-bootstrap.js` carica il catalogo, applica i testi dichiarativi e
carica l'entry ES una sola volta. Il login pubblico non importa l'app privata.
I test Node importano direttamente i moduli in `static/modules/`.

Il tour è un dialogo della UI autenticata (`static/modules/guided-tour.js`).
Si avvia al primo caricamento autenticato e conserva nel browser soltanto
il marker di avvio. È riapribile da Impostazioni → Servizio.
Mostra temporaneamente le sezioni, si posiziona accanto ai controlli reali
e usa esempi locali quando mancano dati. Non aziona i controlli e non crea
endpoint o stream. All'uscita ripristina la vista e il focus precedenti.

## Dati e continuità

I dati Bureau stanno in `~/.bureau/` su Linux e macOS e in `%LOCALAPPDATA%\Bureau`
su Windows; sessioni, configurazione, consumi e lock Copilot restano in
`~/.copilot/` (su Windows `%USERPROFILE%\.copilot`). La factory esegue la
migrazione iniziale una sola volta in transazione e usa `PRAGMA user_version`;
il recupero di coda e rewind viene eseguito a ogni avvio.

Copilot usa `list_sessions()` per l'elenco e `get_events()` per sessioni senza
transcript locale o con un turno attivo. Negli altri casi legge
`session-state/<id>/events.jsonl`. In tutti i casi la fonte è la sessione nativa,
riprendibile da browser e CLI, anche se
creata fuori da Bureau. I nomi restano in `workspace.yaml`, perché l'SDK
non espone la rinomina.
L'eliminazione usa `delete_session()`. Formato dei file e protocollo SDK sono
dipendenze esterne, da ricontrollare a ogni aggiornamento.
`legacy_image_response_suffix` filtra il suffisso delle istruzioni sulle
immagini solo in lettura, senza modificare i prompt o gli eventi salvati.

`bureau.db` conserva impostazioni per chat, `mcp_servers`, progressi e
risultati testuali in `chat_jobs`, l'indice della sidebar
(`native_session_cache`) e i marker `auto_model_responses`. L'indice riusa
titolo, date e modello finché dimensione e mtime di `events.jsonl` e
`workspace.yaml` non cambiano; altrimenti rilegge la sessione. Il marker Auto
resta nel DB per essere condiviso tra browser. `GET /api/chats` espone cwd e
`job_id` dei lavori in corso, che il frontend adotta aprendo una chat attiva da
un'altra scheda o dopo un reload.

`searchindex.db` è la copia ricercabile di titoli, messaggi utente, risposte e
piani delle chat in elenco, in chiaro e separata da `bureau.db`. Non è una fonte
della cronologia: si può eliminare a servizio fermo e viene ricostruita.
`POST /api/chats/search` interroga l'indice e, al massimo ogni 10 secondi, avvia
in un thread la rilettura delle sole sessioni con `last_message_at` cambiato; le
chat in esecuzione già indicizzate attendono la fine del lavoro. Le chat non
leggibili vengono riprovate solo dopo una modifica o un riavvio. La posizione
salvata è l'indice nella risposta di `GET /api/chats/<chat_id>`, che il frontend
usa per raggiungere il messaggio: cambiando la proiezione della cronologia o i
ruoli indicizzati, incrementare `INDEX_VERSION`. Elenco della sidebar e
indicizzazione condividono un lock, perché i provider possono tenere aperta una
transazione di scrittura mentre leggono i file.

Solo le chat Studio hanno cronologia propria (`studio_messages`) e token di
conversazione cifrati. Le cronologie non si convertono tra provider: cambiare
provider avvia una nuova chat; le modalità disponibili dipendono dal provider.

Le chat nuove, importate o ricevute partono in Agent. Studio non concede
accesso agli strumenti locali. Ask, dove disponibile, è una scelta per chat.
`GET /api/chats/<chat_id>` restituisce `X-Bureau-Provider` e `X-Bureau-Mode`
insieme alla cronologia: il ripristino non deduce la modalità dai permessi
della lista, che può non essere disponibile. Copia e rewind conservano la
modalità della chat di origine.

### Comandi locali

`/help`, `/cwd`, `/git` e `/autoname` sono gestiti da `/api/command`.

I comandi nativi di un provider arrivano al selettore già filtrati e ordinati
nel campo `commands`: dai metadati della chat dopo un turno, altrimenti dal
catalogo modelli. Per Claude la selezione è in `providers/claude/commands.py`;
`/clear` è escluso perché cambia l'ID di sessione e il turno verrebbe rifiutato.

Per GitHub Copilot, `GET /api/composer-commands` legge i comandi SDK e le skill
abilitate e invocabili della directory della chat, anche prima del primo turno.
`providers/copilot/commands.py` ammette i comandi che restituiscono testo o un
prompt gestito da Bureau; i sottocomandi che modificano impostazioni, permessi
o sessioni restano esclusi. Le skill vengono verificate di nuovo nella sessione
prima dell'invocazione. L'output locale è transitorio; i prompt restituiti
dall'SDK seguono il turno normale e `/plan <prompt>` usa l'approvazione di Bureau
senza cambiare la modalità salvata della chat.

#### Copia di una sessione

La selezione di provider e modello avviene nella sidebar; l'azione Copia nel
menu accanto alla sessione apre il selettore di directory e crea un fork nativo
delle chat Copilot o Claude, con cronologia indipendente e directory di lavoro
di destinazione, senza inviare prompt o consumare crediti per la copia.
Copilot usa l'API sperimentale `client.rpc.sessions.fork` dell'SDK fissato,
poi riprende la sola copia e ne persiste la directory con
`session.rpc.metadata.set_working_directory`, prima di rilasciarla senza
continuare lavori pendenti. Per titoli non accettati dall'SDK usa un nome
temporaneo e ripristina quello originale nel workspace dopo il rilascio.
La sola opzione `working_directory` di resume non aggiorna `workspace.yaml`.
Gli errori del runtime sono espliciti, senza
ricostruire o riassumere la cronologia come ripiego. I marker Auto sono
duplicati nel DB; job, code e consumi non vengono duplicati.

#### Inoltro tra istanze

L'invio tra istanze usa `POST /api/chats/<id>/send` e l'API ricevente
`POST /api/chat-transfers`, autenticata con bearer token condiviso configurato
in Impostazioni e cifrato nella directory `bureau_chat_transfer/` dei dati
Bureau. Invio e test usano una porta HTTPS del destinatario distinta
dall'hostname, predefinita a `7891`, indipendentemente dalla porta del mittente.
Il mittente non verifica certificato e hostname del destinatario: un
impostore può intercettare token e cronologia, quindi la funzione è destinata
solo a una rete privata fidata. Motivo: ogni istanza ha una propria CA
autofirmata e la verifica richiederebbe di installare la CA di ogni
destinatario sul sistema di ogni mittente. Il token autentica il mittente,
non il destinatario. Le altre connessioni non cambiano. Il mittente crea un fork nativo
temporaneo e invia soltanto il transcript Copilot `events.jsonl` o il JSONL
Claude, compresso in gzip binario
(protocollo 3, con hostname mittente nei metadati in un header separato);
rimuove il fork locale dopo
l'esito. Il destinatario limita il corpo compresso a 51 MiB e la decompressione
a 50 MiB, quindi registra il transcript come nuova chat nella directory
`bureau@<hostname-mittente>` creata nella directory dati Bureau e assegna
permessi predefiniti. Per
Copilot ricostruisce il workspace nativo necessario alla ripresa della sessione.
La ricezione aggiorna nella stessa transazione una revisione persistente:
le pagine aperte la controllano periodicamente e ricaricano la lista solo
quando cambia, senza ricaricare la chat.
Non trasferisce file, allegati, impostazioni, job o consumi. Entrambe le
istanze devono usare il protocollo 3; le versioni SDK
devono restare compatibili con il formato nativo.

#### Titoli e directory di lavoro

In Impostazioni si può scegliere qualsiasi provider attivo per titoli,
messaggi di commit e note di release. Ogni richiesta usa una conversazione
separata dalla chat di origine. Claude disabilita la persistenza, Codex usa
un thread effimero e Studio una conversazione Direct Line temporanea.
Copilot e Antigravity eliminano la sessione nativa al termine, anche in caso
di errore; un arresto improvviso può lasciarla nella cronologia nativa.
La lingua dei compiti è selezionabile indipendentemente dall'interfaccia e
vale anche per le revisioni. Senza una scelta esplicita, titoli e commit usano
la lingua dell'interfaccia e le release l'inglese.

`/autoname` invia al provider selezionato gli ultimi 24 messaggi testuali
(massimo 12.000 caratteri) e applica solo il titolo alla sessione originale.

`/cwd` imposta `working_directory` quando il provider consente il cambio.
Senza argomenti apre un selettore limitato a Home, directory del servizio e
directory della chat. Se la chat non può cambiare directory (`can_change` di
`/api/directories`), il selettore ne apre una nuova in quella scelta con lo stesso
provider. Se non c'è una chat attiva o pendente, il frontend ne
crea una con il provider selezionato, se supporta la directory di lavoro.

`POST /api/new-chat` registra subito la riga in `chats` con la
`working_directory`: quella della chat aperta, passata come `source_chat_id`, o
quella del servizio se manca o non esiste più. La risposta riporta la directory,
così la barra in basso la mostra prima del primo messaggio. Le righe delle chat
Copilot mai avviate non compaiono nell'elenco, costruito dalle sessioni native.

#### Attività programmate

Il lifespan avvia un controllo ogni 20 secondi sul loop condiviso; SQLite e invii
restano su un worker. Un'attività scaduta viene prenotata aggiornando
`next_run_at` prima dell'avvio, poi crea una chat e la invia con gli stessi servizi
delle route, fuori da una richiesta HTTP. Gli orari sono quelli locali dell'host.
Se il servizio era fermo si recupera una sola esecuzione, entro sette giorni; se la
precedente è ancora in corso, la nuova è registrata come saltata. L'esito è quello
del job; `scheduled_runs` aggiunge solo i mancati avvii e conserva le ultime 50
esecuzioni. Le modalità che chiedono conferma attendono l'utente come in ogni chat.

#### Worktree separati

`/api/new-chat` con `worktree: true` crea un worktree dall'`HEAD` della directory
richiesta, in `worktrees/<repository>/chat-<id>` del profilo e con branch
`bureau/chat-<id>`; le modifiche non salvate in un commit e i file ignorati restano
nel checkout di origine. La tabella `worktrees` lo collega alla directory di
origine, usata per raggruppare la chat nella sidebar. Eliminando l'ultima chat il
worktree viene rimosso con `git worktree remove` senza `--force`, solo se `git
status` è vuoto; il branch si elimina con `git branch -d`, quindi i commit non
uniti restano. I file ignorati da Git presenti nel worktree si perdono. Alla
creazione successiva si rimuovono i worktree puliti di chat mai avviate da più di
un giorno.

#### Git e pubblicazione delle release

`/git` individua il repository dalla directory della chat e lancia Git con
argomenti separati (senza shell), timeout e prompt interattivi disabilitati.
L'ispettore mostra `/git status` all'apertura, al termine dei lavori e dopo
comandi Git o cambi di directory; l'elenco include i singoli file non tracciati.
Per le istruzioni di Copilot, Bureau registra in SQLite solo i percorsi e i flag
di applicabilità restituiti da `session.instructions.getSources` prima di
disconnettere il turno completato. L'ispettore non rilegge il filesystem e non
riapre la sessione per ricostruire l'elenco.
`/git pull` aggiorna il branch corrente solo con albero di lavoro pulito e senza
job Bureau o sessioni native attive nel repository. Le sessioni avviate fuori da
Bureau le dichiara ogni provider con l'operazione facoltativa `active_directories`,
oggi solo Copilot. Se la verifica fallisce, blocca solo le chat di quel provider;
per le altre l'errore resta nel log.
Commit chiede se includere solo lo staged quando esiste, altrimenti esegue
`git add .`; senza messaggio genera il subject con il runner configurato per i
messaggi di commit, inviandogli il diff staged. Il subject è proposto in chat
con OK, Annulla e revisioni dal composer; ogni revisione richiama il provider.
Le modifiche restano staged se si annulla. La proposta vive nella pagina e viene
rifiutata se indice, HEAD o branch sono cambiati prima della conferma.
Il prompt usa riepilogo ed estratto oltre 100 kB per limitarne la
dimensione. Le richieste di autoname e commit non vengono aggiunte alle
cronologie di Bureau; Copilot Studio può usare le azioni configurate e Bureau
non misura l'eventuale consumo di token.
Prima di eseguire commit, pull e push, Bureau seleziona il proprietario del
remoto GitHub con `gh auth switch --hostname github.com --user <proprietario>`.
Il remoto segue `branch.<nome>.pushRemote`, `remote.pushDefault`,
`branch.<nome>.remote`, poi `origin` o l'unico remoto; usa gli URL di push,
incluse le riscritture Git. Remoti GitHub con proprietari diversi sono ambigui.
Per pull usa invece `branch.<nome>.remote` e gli URL di fetch.
Senza remoti o con remoti non su `github.com`, non cambia account. Se il
proprietario non è un account autenticato in `gh`, usa l'account predefinito
impostato in Bureau, se presente. Il login resta manuale: account assente,
errore di switch o token d'ambiente che prevale sull'account bloccano
l'operazione; per commit le modifiche restano staged.
Il cambio viene notificato anche se il comando Git successivo fallisce.
Un lock globale serializza switch e comando Git tra le richieste Bureau,
ma non protegge da cambi effettuati da CLI o altri processi.
Non cambia autore Git, credenziali/helper HTTPS né chiavi SSH: per push HTTPS
Git deve già usare le credenziali di `gh`; su SSH vale la configurazione SSH.
Cambio ed eliminazione di branch sono rifiutati con worktree sporco o con job
Bureau o sessioni CLI Copilot attivi nello stesso repository; l'eliminazione
è quella sicura di Git.

`/git release [versione]` usa la versione stabile indicata, con o senza prefisso
`v`, oppure propone la patch successiva al tag stabile locale o remoto più alto,
o `v0.1.0`. Genera note Markdown nella lingua dei compiti dai messaggi dei commit
successivi all'ultimo tag stabile usando il provider
configurato per i messaggi di commit: la richiesta usa i crediti di quel
provider. Mostra il testo in chat con OK e Annulla; il composer permette di
richiedere revisioni, ciascuna con una nuova chiamata al provider. La proposta
resta nella sessione della pagina e richiede una nuova conferma dopo ogni
revisione. Prima e dopo la
conferma verifica repository, branch, commit, pulizia e tag; richiede il branch
già presente su `origin` e credenziali di scrittura del servizio per Git e `gh`.
Crea un tag annotato e una release stabile senza sovrascrivere tag. Errori
successivi alla creazione del tag richiedono un controllo manuale, senza pulizia
o retry automatici.

## Consumi e statistiche

I crediti Copilot si leggono in sola lettura da `session-store.db`:
gli eventi `assistant.usage` sono effimeri. Il costo del turno si
aggrega tra timestamp utente e compare sull'ultima risposta; dati mancanti non
valgono zero.

`attach_message_usage()` calcola la quota cache come
`100 * SUM(cache_read_tokens) / SUM(input_tokens)` su `assistant_usage_events`,
tool e sottoagenti inclusi: quota ponderata dei token di input, non media delle
chiamate né risparmio economico. Si pubblica solo con denominatore positivo e
contatori validi su tutte le righe del turno; una riga incompleta la rende
indisponibile. Cache e costo sono indipendenti; lo schema legacy senza colonne
cache mantiene i crediti. Durante un job SDK, `session.usage_info` fornisce
contesto e limite. A fine turno Copilot legge `metadata.context_info` prima
della disconnessione, separando i tool MCP dal totale dei tool. Se il dettaglio
non è disponibile resta l'ultimo conteggio valido del turno. La capability
`context_usage` espone il dato in memoria tramite `GET /api/chats/<id>/usage-status`
senza riaprire la sessione.

`GET /api/statistics/local` legge `assistant_usage_events` senza creare tabelle,
raggruppa per `created_at` nel fuso IANA del server e somma i costi come interi
`total_nano_aiu`, convertiti in AI Credits solo al confine API. Valori non
forniti per tutte le righe restano null; un modello assente ha la voce
«Modello non disponibile». I dati coprono solo eventi ancora presenti: uno zero
significa nessuna registrazione, non zero consumo. Risposte e catalogo prezzi
hanno una cache in memoria di 60 secondi; DB assente, schema incompatibile o
errore di lettura producono JSON non-2xx, non zeri.

`GET /api/statistics/codex/account` inoltra `account/usage/read` all'app-server
Codex e mostra il riepilogo globale dell'attività token dell'account (totale
storico e metriche giornaliere). Non è una misura di costo o della quota residua.

Nell'SDK fissato `account.getQuota` espone snapshot di richieste, non una
dotazione in AI Credits. `GET /api/statistics/account` interroga l'account
autenticato a ogni aggiornamento: la barra mostra la percentuale consumata
e il residuo per le quote finite positive, con richieste usate/incluse,
rinnovo ed extra separati dai consumi locali. Quote illimitate, nulle o assenti
non producono percentuali inventate; gli errori SDK producono JSON non-2xx.
`models.list` dà prezzi correnti, non il costo storico. Il dettaglio SDK
facoltativo riprende solo la sessione richiesta, rifiuta quelle occupate e usa
`continue_pending_work=False` senza recupero transcript; un contesto non
inizializzato resta indisponibile, senza prompt di inizializzazione.

## Invio, recupero e permessi

La UI invia FormData a `/api/chat/stream` con `async=true` e un `request_id`
UUID; il backend registra il job, risponde `202` e avvia un task. Una sola
connessione SSE autenticata per pagina riceve lo stato dei job di tutte le
chat, senza polling periodico in condizioni normali. Lo stesso stream segnala
con `chats` le chat ricevute da un altro Bureau; la revisione inclusa nello
snapshot recupera quelle arrivate a stream chiuso. Lo stesso ID recupera il
job invece di duplicarlo; un indice SQLite ammette un solo job attivo per chat,
mentre chat distinte procedono in parallelo. Al termine la UI rilegge la
cronologia. `sessionStorage` conserva solo i job della scheda e lo stato visuale
minimo, mai il testo parziale.

Ogni factory possiede un hub in memoria con cursore generazione/sequenza e
replay limitato a 512 eventi e 4 MB. Lo snapshot fissa il cursore prima della
lettura, serializzata con la lettura e pubblicazione degli stati senza bloccare
il provider; se il cursore è scaduto, il buffer trabocca o il processo cambia,
lo stream richiede una risincronizzazione e il browser riconcilia la lista e
i job noti tramite GET. `Last-Event-ID` permette la ripresa nativa; in caso
di errore il browser riconcilia i job e riapre lo stream ogni cinque secondi
per cinque tentativi, poi ogni trenta finché resta disconnesso. Al ritorno
online o in primo piano riallinea i job e riapre lo stream. Il nuovo stream
riceve uno snapshot; i job noti vengono riconciliati tramite GET anche alla
riapertura. L'interruzione dello stream mostra un avviso solo se ci sono job
in attesa; la sessione scaduta riporta al login anche senza job e nessun prompt
viene reinviato automaticamente. Il limite HTTP/1.1 di connessioni è condiviso
dalle schede della stessa origine.

I job sopravvivono alla disconnessione, non al processo: al recupero i job
con PID non più attivo diventano errori, senza reinvio del prompt. La variante
SSE diretta (senza `async=true`) termina invece il runner alla chiusura del
flusso.

Le modalità di Copilot sono Ask, Agent e Autopilot: Ask esclude gli
strumenti operativi, Agent concede tutti i permessi in modalità interattiva e
Autopilot in quella autonoma. Sono deleghe al runner, non sandbox. `chats.mode`
distingue Agent e Autopilot dopo il reload. L'approvazione di un piano
pendente (`pending_plan`, `/api/chat/plan/*`) non è un'autorizzazione per
singola operazione. Claude offre anche la modalità Plan. Il ruolo `plan` è
una proiezione sulla cronologia, non un archivio di approvazioni. L'invio
accettato dell'approvazione azzera `pending_plan`, così l'interruzione o
l'errore dell'esecuzione non bloccano i messaggi successivi.

I server MCP abilitati passano all'SDK con `mcp_servers` (stdio e
HTTP Streamable; remoti solo HTTPS salvo loopback). In Agent e Autopilot
`#nome-server` seleziona i server del turno, altrimenti valgono tutti gli
abilitati; Ask e Copilot Studio li escludono. Skill e plugin sono impostazioni
globali della CLI, verificate rileggendo l'elenco; policy del repository possono
prevalere.

Le preferenze di visibilità (attività, tool, Thought) sono solo CSS e
`localStorage`: non cambiano eventi o richieste.

## Immagini e anteprime

### Generazione immagini

La capability `image_generation` è distinta da `images` (allegati).
L'invio passa per il turno normale: Copilot abilita `tools.image_generation`
su create e resume con permessi completi fuori dal piano; Codex espone
`imageGeneration` e Antigravity i blocchi immagine ACP. Gli adattatori
proiettano gli eventi nativi in `tool.image` e in messaggi `image` con metadati
`generation`, senza inviare i binari nei progressi.
[`GeneratedImages`](../bureau/services/generated_images.py) conserva copie
derivate degli originali (PNG, JPEG o WebP, massimo 32 MiB) in
`generated-images/<chat>` nella configurazione di Bureau. La rotta autenticata
`images/generated-<sha256>.<ext>` serve la copia anche con `?download=1`. La
cronologia nativa permette di ricostruire la cache; eliminando la chat da
Bureau vengono rimosse le copie.

`/badge`, con il sinonimo `/bureau`, passa dalla normale rotta chat senza
testo né allegati: il messaggio nativo contiene una breve introduzione e il
percorso di `docs/awareness.md`. La cronologia nativa resta intatta: la risposta
HTTP lo riporta a `/badge`, che l'interfaccia mostra come illustrazione. Non usa il system prompt,
che peserebbe su ogni sessione e resterebbe registrato riprendendola da CLI.
Richiede la capability `working_directory`, cioè un agente su questo host.
Se `/badge` apre la chat, `chats.pending_title` attende il messaggio seguente:
il suo inizio diventa il titolo a fine turno, senza chiamate al modello. Una
rinomina manuale o `/autoname` annulla l'attesa. Vale per i provider con `rename`.

`/image` passa dalla normale rotta chat, non da `/api/command`: aggiunge
istruzioni di generazione al prompt nativo e rifiuta l'esito testuale senza
un `tool.image` generato. La cronologia nasconde le istruzioni aggiunte.
Solo Copilot dichiara `image_generation_quality`: l'hook SDK imposta il
livello sul tool nativo e il risultato ne verifica la conferma.
Per Codex e Antigravity il livello si traduce in una richiesta di dettaglio
visivo nel prompt: non è una qualità nativa confermata e non viene mostrato
come tale nei metadati.

### Immagini locali

Il renderer converte i riferimenti Markdown `file:///`, e i percorsi Windows
scritti come `/C:/...`, in richieste alla rotta autenticata `/api/local-image`. Questa legge direttamente immagini raster locali
fino a 32 MiB con estensione e firma coerenti, senza seguire link simbolici o
percorsi UNC; SVG e altri contenuti attivi sono esclusi. Le risposte usano
`private, no-store`, `nosniff` e CSP sandbox. Gli utenti autenticati possono
leggere immagini accessibili al servizio: i file devono rimanere nel percorso
originale e non viene creata una copia temporanea.

### Anteprime web_fetch

[`WebFetchImages`](../web_fetch_images.py) correla avvio e completamento
riuscito di `web_fetch` e mostra gli SVG statici come immagini separate, anche
live. I frammenti raw contigui (`start_index`) dello stesso URL e turno si
ricompongono solo senza buchi, fino a 1 MiB; XML, elementi o attributi attivi e
riferimenti esterni sono rifiutati. L'endpoint autenticato
`images/web-fetch-<sha256>.svg` ricostruisce il contenuto dagli eventi nativi,
senza cache, richieste web o modifiche al transcript, con `nosniff`,
`private, no-store` e CSP `default-src 'none'; sandbox`. Gli SVG arbitrari in
`files/` restano vietati.

## Runtime dei provider

### Runner Antigravity

`AntigravityManager` avvia `agy acp` su stdio e usa ACP per sessioni, modelli,
streaming e interruzione, senza SDK Python. L'elenco importa anche sessioni
native; la cronologia usa `session/load` in un processo separato, senza
alterare il turno in corso.
La cancellazione usa `agy conversations clean` sull'ID selezionato. Non aprire
la stessa sessione contemporaneamente nella CLI e in Bureau.

Solo Agent è disponibile: Bureau approva automaticamente le richieste ACP
`allow_once`, inclusi comandi e scritture, fermandosi se non è disponibile
un'opzione riconosciuta. Eventuali policy native restano applicabili. MCP e
personalizzazioni seguono la configurazione della CLI, non quella di Copilot.
Il catalogo proviene da una sessione ACP: la presenza di un modello non
garantisce che l'account possa utilizzarlo. «Modello corrente Antigravity»
lascia invariata la scelta del runtime, anche dopo un modello esplicito.

L'interruzione è confermata solo dalla risposta `cancelled`; un esito incerto
blocca ulteriori invii nella sessione fino al riavvio. Bureau non ritenta i
prompt. Sono supportati testo e immagini; ACP fornisce contesto corrente
(`usage_update`), utilizzo token del turno (`session/prompt`) e modello attivo
per «Modello corrente Antigravity», mentre la cronologia integra timestamp,
modello e quota cache (`cache_read / (input + cache_read)`) dal transcript
locale di Antigravity quando i turni corrispondono a `session/load`. Non sono
disponibili crediti/costi, rinomina, rewind, copia con cronologia, coda,
steering e statistiche di consumo.

### Runner Codex

`CodexManager` mantiene una connessione JSON-RPC allo
[`app-server` ufficiale](https://developers.openai.com/codex/app-server/) via
stdio, senza porte aggiuntive, SDK Python o shell intermediaria. Inizializza
una volta il protocollo e separa risposte RPC ed eventi per sessione. Il
trasporto usa sottoprocessi asyncio, letture concorrenti e scritture
serializzate; EOF e crash sbloccano gli attendenti. La versione verificata è
in [`compatibility.json`](../compatibility.json); l'interfaccia resta
sperimentale, gli errori di protocollo sono espliciti e i prompt non
vengono ritentati.

La nuova chat riceve subito l'ID nativo da `thread/start`; `thread/resume`
riprende quelle non caricate dal processo corrente. La cronologia viene da
`thread/turns/list` con item completi e paginazione, non da SQLite o dal parsing
dei file interni. L'elenco usa `thread/list` e importa anche sessioni CLI, exec
ed editor, escludendo quelle classificate come sottoagenti. Le chat vuote non
sono ancora materializzate nel runtime: dopo un riavvio vanno ricreate.
Rinomina ed eliminazione usano le API native; `/cwd`, `/git` e `/autoname`
riusano i flussi Bureau. Il catalogo è quello di `model/list`, separato da
Copilot; `auto` interno significa modello predefinito del runtime, non selezione
automatica multimodello o Fusion.

Ask usa `read-only` e può leggere file/eseguire strumenti: **non** equivale ad
Ask senza strumenti di Copilot. Agent usa `danger-full-access`, quindi senza
sandbox. Entrambe impostano `approvalPolicy=never`. La modalità `on_request`
usa invece `read-only` e `approvalPolicy=on-request`: le richieste native
di approvazione e le domande passano dalle interazioni del job. Il lettore
JSON-RPC resta libero di ricevere eventi mentre si attende la risposta.
Per le domande fuori da Plan, Bureau abilita `features.default_mode_request_user_input`
sul thread, non nella configurazione globale. Il CLI classifica ancora questa
opzione come in sviluppo. I prompt di servizio non la abilitano.
MCP, skill, plugin e istruzioni seguono la configurazione nativa Codex: la
selezione `#server` e le impostazioni Copilot di Bureau non si applicano. Le
policy del sandbox non rendono innocui MCP e hook configurati dall'utente, che
devono essere fidati.

Delta testuali, attività degli strumenti e riepiloghi di ragionamento alimentano
i job esistenti. **Interrompi** invia `turn/interrupt`, ma solo
`turn/completed` con stato `interrupted` conferma l'arresto; un timeout o una
disconnessione non diventano successo. Un turno con esito incerto blocca ulteriori
invii sulla stessa sessione fino al riavvio. Sono accettati testo e immagini;
i file caricati sono temporanei, non un archivio degli allegati.

Lo steering invia `turn/steer` con il turno atteso e un `clientUserMessageId`
per riconoscere il messaggio nella cronologia. La coda usa `chat_queue` di
Bureau, non la coda sperimentale del CLI. Copia e rewind creano un nuovo
thread con `thread/fork`: `lastTurnId` è inclusivo, quindi il rewind usa il
turno precedente. Il primo turno e gli steering non sono punti di rewind.
Non vengono ripristinati file né modificata la conversazione originale.

`model/list` determina i livelli di ragionamento selezionabili. Gli eventi
`thread/tokenUsage/updated` distinguono l'ultima chiamata del modello dai
totali cumulativi. Il contesto resta in memoria; i consumi del turno sono
associati all'ultima risposta tramite l'ID nativo del turno nei risultati
dei job. `account/rateLimits/read` è distinto dai consumi globali dell'account.
La cronologia ricostruisce anche attività e riepiloghi di ragionamento
disponibili, non gli output completi degli strumenti o gli allegati temporanei.
Plan, Autopilot, Fusion e i crediti Copilot non sono disponibili.

### Runner SDK

L'SDK è obbligatorio per GitHub Copilot, non per Copilot Studio. Il controllo
di disponibilità verifica la presenza del pacchetto e rileva la versione della
CLI. All'avvio il client verifica il protocollo 4 senza inviare prompt; gli
errori sono espliciti. Per verificare la versione usata dal servizio eseguire
`copilot --no-auto-update --version` con lo stesso binario: la CLI interattiva
può eseguire una versione aggiornata in cache. La versione del runtime non è
fissata.

`chat_jobs.runner` distingue i lavori Copilot SDK, Claude, Codex, Antigravity
e Copilot Studio. Le chat Copilot usano `provider = 'copilot'` e un solo
runtime modulare; `cli` viene accettato come alias legacy in ingresso e
convertito durante la migrazione dei record. L'elenco interroga il profilo
nativo una sola volta. Il formato di trasferimento mantiene `cli` come
identificatore compatibile del tipo di cronologia Copilot, non come runner.

#### Dettagli Copilot SDK

Il selettore modelli interroga `/api/command` con `/model`, che chiama
`list_models()`, aggiunge Auto se manca e restituisce un errore se il catalogo
non è disponibile; gli ID sono validati e deduplicati nell'ordine del runtime.
Il catalogo non garantisce disponibilità o quota.

**Fusion.** Il catalogo dei tier esiste solo per sessione
(`session.rpc.model.list().auto`): `GET /api/copilot/auto-tiers` crea una
sessione temporanea senza strumenti, la elimina e tiene il risultato 10 minuti.
`Fusion (Auto)` e `Fusion High (Auto)` inviano entrambi `auto`, con High
tradotto nell'ID del catalogo. Servono i flag interni non documentati
`DYNAMIC_AUTO_TIERS` e `HYDRAFUSION_PLAN_V2` (`COPILOT_AUTO_TIER_FLAGS`): senza
catalogo la route risponde 503, e `session.auto_tier_switch_failed` fa fallire
il turno invece di proseguire col livello precedente. `chats.auto_tier` ha tre
stati: `NULL` mai scelto (nessun flag), `""` ritorno al predefinito, ID del
tier richiesto con `set_auto_tier` prima di ogni turno. Una chat Auto
resta `auto` per tutta la conversazione.

**Ragionamento.** La tendina mostra solo `supported_reasoning_efforts` del
modello (per Auto «Gestito da Fusion»); le API rifiutano livelli non pubblicati.
`chats.reasoning_effort` è passato a create/resume solo per modelli espliciti.
Alla ripresa Auto il runtime può conservare l'effort precedente: Bureau legge
lo stato e, se presente, lo azzera con `session.model.switchTo` e
`reasoningEffort: null` prima di applicare il tier. Il wrapper SDK omette i
campi null, quindi per questa richiesta è necessario usare il client RPC grezzo.

**Ciclo di vita.** `CopilotConnection` avvia pigramente un client e un runtime
stdio sul loop dell'host, con lo stesso stato di occupazione, interazione
e blocco delle sessioni. `bureau-sdk.lock` impedisce più proprietari sullo stesso
profilo. Ogni turno esegue create/resume e poi `disconnect()`;
l'apertura usa una sola lettura di `events.jsonl` quando disponibile e senza un
turno SDK attivo, altrimenti legge gli eventi via RPC. Resume non riprende
lavori pendenti né ripara transcript, e le sessioni CLI senza riga `chats` sono
riprese, non ricreate. Permessi e modalità sono applicati via RPC prima
dell'invio; Ask espone solo `ask_user` nei job asincroni. Autopilot usa
`SessionMode.AUTOPILOT`; un idle intermedio non basta a chiudere il turno.
`session.task_complete` conclude il lavoro; l'avviso
`autopilot_continuation_limit` e `session.autopilot_stopped` lo terminano invece
in errore, conservando il motivo dell'arresto senza inviare abort né far
avanzare automaticamente la coda. L'arresto riguarda la richiesta Autopilot,
non certifica l'inattività di eventuali attività in background del runtime.
Il runner passa `config_directory`, `enable_config_discovery=True` ed
`enable_skills=True` su create e resume: i default SDK non caricano le stesse
skill della CLI.

**Eventi e cronologia.** Delta, tool, errori e messaggi sono normalizzati nel
contratto dei job. Gli eventi con `agentId` (sottoagenti) sono esclusi da
risposte e cronologia. I timestamp sono millisecondi UTC, così i marker Auto
corrispondono. La cronologia proietta `user.message`, `assistant.message`,
`session.task_complete`, `session.info`, `session.warning` e `session.error`
con testo; gli altri `session.*` sono lifecycle o telemetria. Gli
`tool.execution_start` diventano pannelli Attività con nome, titolo
e anteprime testuali, senza completamenti, header o argomenti opachi; il
ridisegno durante i progressi non sposta lo scroll.

**Thought.** Il runner chiede riepiloghi di ragionamento dettagliati e proietta
solo `assistant.reasoning` e il `reasoningText` di `assistant.message`, senza
duplicati, come sezioni Thought consecutive raggruppate. Sono riepiloghi del
modello resi col parser Markdown sicuro: Bureau non ne genera né sostituisce
di propri.

In caso di timeout o chiusura dello stream SSE diretto, il runner esegue abort
e detach; una pulizia non confermata blocca gli invii SDK fino al riavvio.
SIGTERM e riavvio chiudono il gestore
prima dell'uscita. La gestione di skill e plugin resta sulle API CLI, perché
l'SDK non espone operazioni equivalenti.

#### Domande SDK

Disponibili solo nei job SDK asincroni; SSE diretto resta non
interattivo. Il provider collega `on_user_input_request` alle future del loop
condiviso. `job_interactions` conserva solo dati operativi (ID della
chat Bureau e della sessione SDK, generazione, payload, stato, risposta,
scadenza, consegna) e si
elimina con la chat. Gli accessi SQLite dal loop usano il confine su worker;
nessuna transazione resta aperta durante un'attesa.

Lo stato del job contiene `interactions` e `phase=waiting_for_user` /
`delivering_response` lasciando `status=running`, così valgono unicità del job e
blocchi su eliminazione e riavvio. Il browser mostra le domande solo nella chat
d'origine, con `textContent`, senza salvarle nello storage.

`POST /api/chat/jobs/<job_id>/interactions/<id>/resolve` richiede login, JSON e
`X-Bureau-Request: 1`, e
rifiuta Origin diverso e `Sec-Fetch-Site: cross-site`.
Un aggiornamento condizionale su `pending` registra la prima scelta: ripeterla è
idempotente, cambiarla dà 409; input non valido 400, assente 404, scaduta 410,
runtime perso 409 (`runtime_lost`), conferma incerta 503 (`delivery_uncertain`)
senza nuovi tentativi.

Stati: `pending -> resolving -> resolved`; `pending -> expired/cancelled`;
`interrupted` per richieste non consegnate a fine turno. `delivered_at` indica il
tentativo di restituzione, non un ACK: la consegna è confermata solo da
`user_input.completed`, e un turno concluso senza conferma è un errore. Un ID SDK
non correlabile impedisce la domanda. La generazione fotografata sul job
invalida le richieste dopo la ricreazione del gestore, anche con PID riutilizzato;
i callback non si riprendono dopo un riavvio.

Nella cronologia, sia da JSONL sia dagli eventi SDK, le chiamate `ask_user`
diventano messaggi con titolo verde «Asked user» e domanda completa, fuori dal
riquadro delle attività. Il completamento correlato mostra la risposta utente
separatamente; il testo nativo «The user was unable to respond due to an error»
è un errore, non una risposta, anche se il tool dichiara `success=true`.
Questi messaggi non sono nuovi turni utente né punti di rewind e restano
ricostruiti dalla sessione nativa, senza copie persistenti aggiuntive.
Gli eventi nativi `abort` e le fasi Fusion annullate sono visibili nella
cronologia con il motivo disponibile, senza assumere che una fase annullata
implichi il fallimento dell'intero turno. Quando il job Bureau associato
all'ID del messaggio registra una richiesta scaduta, l'evento di abort locale
riporta anche tale dettaglio; senza questa correlazione resta il solo motivo
nativo.

I job Copilot asincroni non hanno timeout complessivo: in caso di successo
terminano su idle o, in Autopilot, su `session.task_complete`.
Le attese umane sono limitate a 15 minuti per domanda e 30 per job (clock
monotono, attese simultanee non sommate).

#### Rewind SDK

Solo per sessioni Copilot locali, tramite le API native
`history.list_rewind_points`, `preview_rewind` e `rewind`. L'identità del punto è
l'UUID dell'evento `user.message`, non ID messaggio, timestamp o posizione UI; le
continuazioni Autopilot sono escluse. Il tracking file è attivo su create e
resume; l'anteprima include solo modifiche dichiarate ripristinabili.

`chat_rewind_previews` conserva revisioni opache a scadenza e digest di punti e
anteprima; `chat_rewind_operations` solo metadati, esito minimo e impronta dei
consumi interessati. Stesso ID e payload restituiscono lo stato registrato,
payload diverso è conflitto. Le richieste mutative usano gli stessi controlli
token/Origin/Sec-Fetch delle domande.

Un lock per chat serializza le mutazioni HTTP, e un indicatore copre anche lo
SSE diretto. Job SDK, domande o steering pendenti, piani ed elementi non terminali
della coda (anche in pausa) impediscono il rewind. Un lock per repository
coordina restore e comandi Git mutanti. La cronologia non viene mai riscritta
direttamente.

Esiti: `succeeded`, `partial`, `failed`, `uncertain`. La cronologia è
considerata troncata solo se l'evento limite non c'è più dopo la chiamata; un
esito parziale distingue troncamento e file saltati. Il browser recupera lo stesso
ID operazione senza ritentare. Un'operazione `running` di un'altra istanza
diventa `uncertain` tramite un identificatore d'istanza, non il PID; gli stati
incerti bloccano nuove mutazioni e il riavvio. Una chat senza più messaggi
continua a esistere con cronologia vuota.

`session-store.db` resta in sola lettura: i consumi del turno rimosso sono
correlati per rowid e fingerprint in `chat_rewind_operations`, così non migrano
sull'ultimo turno visibile; se il troncamento non è confermato restano al turno
presente.

#### Interruzione, steering e coda SDK

`POST /api/chat/jobs/<id>/abort` è idempotente e distingue `requested`,
`confirmed`, `uncertain`: conferma solo `session.idle` con `aborted=true`. Un
timeout o una pulizia non riconciliata blocca la sessione fino al riavvio.
`cancelled` conserva progressi e cronologia ma non annulla gli effetti dei tool;
annulla le domande pendenti e cancella la coda non consegnata.

`POST /api/chat/jobs/<id>/steer` invia `mode="immediate"` con un ID client
stabile in `job_steers`; il risultato vale solo quando il messaggio SDK è
osservato e segue un idle, e la chiusura del turno attende gli steering
accettati. Dopo l'ACK la UI mostra subito il testo come messaggio utente;
la cronologia nativa resta la fonte persistente e l'ID SDK evita duplicati.
Steering e coda accettano solo testo, richiedono il token di
mutazione e sono disabilitati durante domande o piani in attesa.

`chat_queue` conserva ID client, testo, snapshot delle impostazioni, `sequence`
monotona (unica per indice, FIFO anche a timestamp uguali) e stato. Inserimento e
dispatch usano `BEGIN IMMEDIATE`. Massimo cinque elementi non consegnati per chat.
Il dispatcher crea il job successivo solo dopo il successo confermato del
precedente. Al riavvio `queued` diventa `paused` e `dispatching` diventa
`uncertain`: la ripresa è esplicita. Stati: `queued -> dispatching -> sent ->
completed`, con alternative `cancelled`, `failed`, `uncertain`, `paused`;
`GET /api/chats/<id>/queue` ricostruisce la coda dopo reload.

### Provider Claude

`chats.provider = 'claude'` identifica le chat Claude; l'adapter registrato
gestisce le operazioni comuni e mantiene il runtime Claude separato, senza
ricadere nei percorsi Copilot.
`ClaudeSdkManager` usa il loop condiviso e una generazione propria (usata da
`refresh_job`); ogni turno apre e chiude un `ClaudeSDKClient`, cioè un processo
CLI. L'ID della chat è l'ID di sessione: `session_id` al primo turno, poi
`resume`; un `init` con ID diverso è un errore. Solo job asincroni.

Le opzioni caricano le impostazioni native (`setting_sources` user, project,
local) e chiedono riepiloghi del pensiero adattivo. Ask usa `tools=[]` con
`dontAsk`, Agent `bypassPermissions`; Autopilot è rifiutato. Plan usa il modo
nativo con soli tool di lettura e ricerca, senza MCP o tool di uscita dal piano:
la risposta finale resta in attesa di conferma in Bureau. L’approvazione
riprende la sessione in Agent; l’annullamento libera la chat senza eseguire il
piano. I permessi degli strumenti in Agent rimangono automatici. Fuori da Plan
gli MCP sono tradotti in stdio/http, senza il filtro `tools` per HTTP.

Normalizzazione: delta di testo e pensiero dagli `StreamEvent`,
`ThinkingBlock` come `assistant.reasoning` (id `<message_id>-thinking`),
`ToolUseBlock` come `tool.execution_start`; i messaggi con `parent_tool_use_id`
sono esclusi. `ResultMessage` chiude il turno: `terminal_reason`
`aborted_streaming`/`aborted_tools` conferma l'interruzione; se l'SDK non
restituisce un risultato dopo l'abort, il runtime chiude il client e conclude
il job come annullato. `is_error` produce un errore, altrimenti `done`. Le
eccezioni dell'SDK diventano errori espliciti.

La sidebar usa `list_sessions()` su tutti i progetti, incluse le sessioni della
CLI `claude`. `get_session_messages()` non espone timestamp, letti dal `.jsonl`
per `uuid`; testo e pensiero diventano messaggi, tool no. Il transcript sta
nella directory progetto della cwd, quindi `/cwd` è rifiutato dopo il primo
turno. Il catalogo modelli viene da `get_server_info()` (connessione senza
prompt), in cache 10 minuti; `default` è mostrato come Auto.
Accept edits usa `acceptEdits` e Auto usa `auto`: è il CLI a decidere quali
chiamate passano, e Bureau chiede una decisione una tantum per quelle che il CLI
gli inoltra, tranne i tool di lettura riconosciuti. Se il modello non supporta
Auto, il CLI ripiega su `default` e quindi inoltra scritture e comandi;
`ask_when_auto_mode_cannot_check` inoltra anche le chiamate che Auto non riesce a
controllare. Le domande `AskUserQuestion`, anche con
selezione multipla, usano le interazioni persistenti dei job.
`ToolResultBlock` completa gli eventi dei tool e `get_context_usage()` aggiorna
il contesto al termine del turno; errori nel calcolo del contesto restano nei
log senza fallire la risposta. `GET /api/chats/<id>/usage-status` restituisce
l'ultimo contesto della chat, con le sole categorie in uso;
`GET /api/statistics/claude/limits` gli ultimi limiti del piano ricevuti con
`RateLimitEvent`, comuni all'account e mostrati nelle statistiche. Entrambi restano in
memoria e tornano disponibili dopo un riavvio solo con il turno successivo; la UI
nasconde le finestre già azzerate. Hook e task in background producono eventi di
progresso; i task terminano al primo messaggio terminale e possono essere
interrotti. Con `wait_for_background_agents` il job resta attivo finché Claude non
è inattivo: un turno può quindi avere più risultati, e l'ultimo con testo è la
risposta. Senza questa attesa i subagent verrebbero chiusi e un task rimasto dal
turno precedente farebbe perdere il messaggio successivo. I comandi shell in
background non vengono attesi e terminano con il turno. I messaggi dei subagent sono raggruppati sotto il tool padre, anche
nella cronologia riaperta.

Lo stato MCP live usa un client temporaneo che riprende la sessione; attivazione,
disattivazione e riconnessione modificano solo quella sessione, non la
configurazione MCP salvata in Bureau. Le operazioni sono disponibili a chat
inattiva e con una sessione Claude già creata. La CLI aggiunge record di servizio
al transcript a ogni ripresa, anche senza prompt: lo stato si carica quindi
all'apertura delle Impostazioni e non della chat, e la data dell'ultimo messaggio
viene dai record `user` e `assistant`, non dalla data del file. I limiti per turno (`max_budget_usd`,
`max_turns`, `fallback_model`, `add_dirs`) sono salvati per chat e inviati alle
opzioni SDK a ogni turno.

Fuori da Ask e Plan ogni turno con job offre il server MCP interno `bureau`
(`providers/claude/tools.py`), consentito senza conferma. `send_file` copia un
file regolare, entro 100 MB e dentro le directory della chat, in
`shared-files/<chat>/<id>/` del profilo: il link non contiene percorsi, è sempre
un download autenticato e non segue le modifiche dell'originale. La cronologia
ricava i file dal transcript, e dalla cartella quelli inviati dai subagent;
eliminando la chat si eliminano anche le copie, quindi i link nei fork risultano
non disponibili. `notify` accoda una push alle iscrizioni attive, al massimo dieci
per turno. Sostituisce `PushNotification` del CLI, che richiede Remote Control.

L'impostazione `claude_browser`, spenta di default, aggiunge `--chrome` ai turni
fuori da Ask e Plan: il CLI parla con l'estensione Claude in Chrome del browser
sull'host di Bureau, anche quando si scrive da un altro dispositivo. In Accept
edits le azioni chiedono conferma; in Agent e Auto possono passare senza.

Con `claude_suggestions` (attiva di default) il CLI predice il prossimo messaggio
circa un secondo dopo il risultato, con una richiesta aggiuntiva; può non proporre nulla. L'SDK Python
scarta quel tipo di messaggio: `providers/claude/suggestions.py` estende il suo
trasporto interno, da ricontrollare a ogni aggiornamento dell'SDK. Il job termina
subito; il client resta aperto fino a otto secondi, o fino al turno successivo, e
il testo arriva con l'evento SSE `suggestion` e in `usage-status`. Resta in memoria.

`@` nel composer cerca con `GET /api/project-files` i file della directory della
chat: quelli noti a Git, ignorati esclusi, oppure una visita limitata fuori dai
repository. Il testo inserito (`@percorso`, tra virgolette se contiene spazi) è la
sintassi che Claude Code espande allegando il file; gli altri provider ricevono
il percorso come testo.

Lo steering Claude invia un messaggio nel turno attivo con un UUID scelto da
Bureau; il job passa a `observed` solo quando il CLI riporta quel messaggio
(`replay-user-messages`, attivo in tutte le modalità). Gli steering senza eco
entro la fine del turno diventano `uncertain`, senza retry.

La coda Claude usa `chat_queue` e lo stesso dispatcher (capability `queue`): il
modulo crea lo snapshot (`queue_settings`) e la richiesta (`queued_request`).
L'eco del prompt porta l'elemento a `sent`. Con un piano in attesa la coda resta
ferma e riparte dopo l'annullamento o al termine del turno approvato.

Gli allegati Claude sono immagini PNG, JPEG, GIF, WebP e PDF, inviati come
blocchi `image` o `document`; gli altri binari sono rifiutati esplicitamente.

Il rewind Claude crea un fork prima del messaggio scelto, senza modificare la
sessione originale. Con file, il primo prompt di un turno con checkpoint diventa
il confine salvato in `chats.claude_files_from`: solo i punti da quel prompt in
poi possono ripristinare file. Il ripristino usa `rewind_files` su un client
temporaneo ripreso dalla sessione, prima del fork; un errore lascia la
conversazione invariata e l'esito è `uncertain`, senza retry. L'SDK non elenca i
file prima del rewind né riporta quali ripristina, quindi l'anteprima non mostra
un elenco. Una nuova chat viene inizializzata nativamente al primo invio.
Il selettore di ragionamento Claude invia `effort` anche con Auto; Claude Code
può applicare un livello inferiore in base al modello e alle impostazioni.

`total_cost_usd` è cumulativo per sessione, mentre `usage` riguarda il turno.
Bureau mostra costo stimato e quota cache durante il turno, ricavando il costo
dalla differenza dei totali cumulativi ricevuti quando il totale precedente è
disponibile; la quota cache è
`cache_read / (input + cache_read + cache_creation)`. Questi dettagli restano
solo nella memoria della pagina e nei risultati transitori dei job, mai nel
database Bureau. Le sessioni riaperte mostrano il modello dalla cronologia
nativa, senza costo o quota cache; l'SDK non espone il totale storico dopo la
chiusura del turno. Di conseguenza Bureau non offre statistiche mensili Claude.
`GET /api/claude/settings`
restituisce le versioni e lo stato dei due SDK, metodo di autenticazione Claude,
eventuale uso di `ANTHROPIC_API_KEY` e hash/data del commit attivo.

### Provider Copilot Studio

[`providers/studio/`](../providers/studio/) usa Direct Line dal backend, senza
il runtime CLI locale di Copilot. La cronologia è gestita da Bureau; Studio
può servire anche come runner per titoli e subject Git, tramite conversazioni
temporanee separate dalle chat visibili.

Secret e token Direct Line sono cifrati con Fernet, con chiave nello stesso
profilo; salvataggio e rimozione richiedono HTTPS e l'API non restituisce il
valore. Gli ID utente sono `dl_<UUID>`; gli errori riportano operazione e codice
stabile, mai secret o messaggi remoti. Un 403 non dimostra da solo una causa.

## Confini di sicurezza e integrazioni

Accesso con hash password e cookie firmati da chiave persistente; shell e
MCP agiscono come l'utente del servizio. L'eliminazione controlla job e lock CLI.
I permessi delegati al provider non costituiscono un confine di sicurezza
comune. Vedi anche [sicurezza e privacy](../SECURITY.md).

L'accesso root temporaneo (`bureau/services/root_access.py`, Linux e macOS) usa la
cache di `sudo`, senza componenti privilegiati. La finestra è globale: gli agenti
condividono UID e, per Copilot e Codex, anche il processo, quindi un limite per
sessione non sarebbe reale. Per questo richiede la password di sistema e non un
semplice interruttore, che un agente potrebbe attivare. La password è verificata
con `sudo -k -v`, che ignora la cache: con la sola `sudo -v` una finestra già
aperta si potrebbe prolungare con qualsiasi password. Un thread rinnova la cache
fino alla scadenza e poi la svuota con `sudo -K`. Lo stato è solo in memoria: se
Bureau termina in modo anomalo, l'accesso scade con il timeout di `sudo`. Lo stesso
accade se il computer resta sospeso oltre quel timeout: al risveglio il rinnovo fallisce
e la finestra si chiude.

Su Windows (`bureau/services/windows_root_access.py`) la conferma è il prompt UAC, che
avvia `root_helper.py` elevato nella sessione dell'utente: nessun servizio permanente.
L'helper ascolta solo su loopback; le due parti provano con HMAC di conoscere una chiave
casuale salvata nel profilo, accessibile quindi a tutti i processi dello stesso utente.
Non esiste un'operazione di proroga: una nuova finestra richiede un nuovo prompt e
sostituisce l'helper precedente. L'helper sopravvive al riavvio di Bureau, che lo
ritrova da `root_helper.json`, e termina al logout. Alla revoca i comandi avviati
finiscono; `stop.ps1` li interrompe, perché non può terminare processi elevati.

## Servizio e aggiornamenti

### Supervisione

Riavvio e aggiornamento controllano attività e code di Bureau e rewind non
riconciliati, non le sessioni CLI esterne. Il riavvio richiede supervisione
verificata: con systemd `MainPID`
deve coincidere col processo e `Restart` essere `always` o `on-failure`; con
launchd deve coincidere il `pid` di `launchctl print` e il LaunchAgent avere
`KeepAlive` attivo, anche solo con `SuccessfulExit` falso; su
Windows il task avvia `pythonw.exe` e `run-hidden.py`, che lancia
`run-bureau.ps1` con `CREATE_NO_WINDOW` e ne attende la chiusura. Lo script
PowerShell imposta `BUREAU_SUPERVISOR_PID` e avvia l'app tramite lo stesso
launcher senza console, che scrive i log del servizio. L'app verifica che il
supervisore sia attivo e fra i propri antenati. Gli installer aggiornano il task esistente
a servizio fermo; `stop` riconosce e arresta il supervisore e i suoi figli. Il rilancio
effettivo è garantito dallo script, non verificabile dall'app.

### Aggiornamenti da GitHub Release

L'updater non segue branch o upstream: ricava il repository GitHub dall'URL
configurato in `origin`, verifica l'identità via API e seleziona la release
pubblicata con versione SemVer stabile più alta. L'API pubblica è letta senza
autenticazione; per repository privati usa `gh api` con l'identità non
interattiva dell'utente del servizio. Il tag remoto viene risolto a un commit
completo, anche per tag annotati. La conferma lega repository, branch (anche
`HEAD` scollegato), revisione iniziale, ID release, tag, versione e SHA.
Il collaudo reale e le precauzioni per i due host sono descritti in
[TESTING](TESTING.md#aggiornamenti-da-github-release).
Prima di modificare il checkout il servizio rilegge quella release, ne
riverifica tag e SHA e controlla pulizia e ascendenza Git. Una release
successiva non cambia la selezione; tag spostati, release ritirate, storie
divergenti e verifiche fallite bloccano l'operazione. Le verifiche fallite
restano errori in cache, mai uno stato «aggiornato». L'aggiornamento di un
branch è fast-forward; in detached HEAD resta detached. Nessun downgrade,
reset o stash. Gli script manuali invocano lo stesso selettore e verificatore
e aggiornano i requisiti base e gli SDK già installati. Richiedono servizio
fermo e porta libera: non avviano né arrestano Bureau, nemmeno dopo la
conferma. Con un'istanza attiva si usa l'aggiornamento in Impostazioni che
controlla job, code e rewind. Il Git manuale per i commit intermedi resta
fuori da Bureau.

### Installazione e portabilità

Portabilità Windows: `os.kill(pid, 0)` termina il processo (`process_exists` usa
`OpenProcess`); il lock d'istanza usa `msvcrt.locking`; file e
sottoprocessi usano UTF-8 esplicito e file scritti LF.

Gli installer utente hanno nomi simmetrici in `deploy/linux/`, `deploy/macos/` e
`deploy/windows/`: `install`, `start`, `stop`, `status`, `update`,
`uninstall`. L'installazione da zero risolve l'ultima GitHub Release stabile
e clona il tag; da un checkout esistente usa invece la revisione già presente.
Linux installa i prerequisiti mancanti con apt e registra systemd.
Windows usa winget per Git/Python e un'attività pianificata con sessione
interattiva per accedere ai profili e alle credenziali dell'utente.
macOS registra un LaunchAgent dell'utente, senza `sudo`: gira nella sessione
grafica, dove sono disponibili profili e portachiavi. Gli script sono compatibili
con Bash 3.2 e non usano i segnaposto `/usr/bin/git` e `/usr/bin/python3`, che senza
Command Line Tools aprono solo una finestra di installazione. `stop` scarica il
LaunchAgent con `launchctl bootout` e lascia il plist, quindi Bureau riparte al login
successivo. Se `bootout` segnala un errore, invia SIGTERM al processo e controlla che
launchd non lo rilanci. Ogni installazione a servizio fermo riscrive il plist con `PATH` e
percorsi correnti. Sui Mac Intel `constraints.txt` fissa l'ultima versione di
`cryptography` che ha wheel per quella architettura.
Tutti avviano Bureau e verificano l'endpoint HTTPS prima di dichiarare
successo. Il rilevatore provider controlla CLI, SDK necessari e credenziali
locali Studio senza invocare agenti o verificare autenticazioni remote; in
assenza di provider avvisa ma lascia accessibili login e Impostazioni.

Alla registrazione, l'unità systemd acquisisce il `PATH` della shell e i
percorsi espliciti delle CLI (`COPILOT_BIN`, `CLAUDE_BIN`, `CODEX_BIN`,
`ANTIGRAVITY_BIN`), dei profili (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`) e della
coppia TLS. Per modificarli usare `sudo systemctl edit bureau.service`,
senza inserire segreti nell'unità. Il LaunchAgent macOS acquisisce le stesse
variabili, ma viene riscritto a ogni installazione: per modificarle fermare Bureau
e rieseguire `install.sh` impostandole tutte, perché quelle assenti vengono rimosse.
Su Windows usare variabili d'ambiente persistenti dell'utente. `status` indica dove leggere i log del supervisore.

I comandi verificano che unità, LaunchAgent o attività appartengano a clone e utente
correnti prima di modificarle. `stop` arresta il servizio systemd,
il LaunchAgent o l'attività e l'albero di processi supervisionato Windows, poi verifica che
la porta HTTPS configurata non ascolti più. Su Windows la sola terminazione del task
non basta: si registrano i discendenti prima di fermarlo e si ricontrollano
PID e data di creazione prima di terminare i superstiti. Su Linux e macOS `uninstall`
rimuove supervisione e virtualenv, conservando clone e dati. Su Windows, dopo
conferma, rimuove l'intero checkout; un'ulteriore conferma elimina anche la
directory dati Bureau. I profili nativi dei provider restano invariati.

`bureau_tls_port` nella directory dati dell'istanza contiene la porta HTTPS
scelta dall'installer come intero decimale ASCII. Il bootstrap inoltra
la scelta al checkout; la reinstallazione conserva il valore predefinito
proposto se l'utente non ne seleziona un altro.
Solo l'assenza del file implica il default `7891`; un valore non valido è un
errore. `Config.tls_port`, la sonda HTTPS locale e gli script di gestione
leggono questa configurazione; non è definita nell'unità systemd, nel LaunchAgent o nel task.

### Listener HTTPS e certificati

Uvicorn è l'unico server, identico su Linux, macOS e Windows: un processo, un solo
listener HTTPS sulla porta configurata, senza porta HTTP di ripiego o header proxy
fidati. Un problema TLS o di bind interrompe l'avvio con esito non zero;
l'access log Uvicorn è disattivato per evitare duplicati e `bureau.access`
registra richieste e status. Allo spegnimento gli stream SSE dei job si chiudono
prima dell'attesa di Uvicorn, altrimenti una pagina aperta la prolungherebbe
fino al limite di 10 secondi, che resta per i client irraggiungibili. `SessionMiddleware` usa `bureau_secret` e cookie
firmati Secure, HttpOnly e SameSite=Lax.

Su Windows Uvicorn usa il loop di `bureau/services/windows_loop.py`: il
proactor di asyncio chiude il socket in ascolto se una connessione cade mentre
viene accettata (`WinError 64`), lasciando il processo attivo ma
irraggiungibile e quindi non riavviato dal supervisore. Il loop ripete solo
quell'accettazione; gli altri errori mantengono il comportamento standard.

Il certificato server viene da `BUREAU_TLS_CERT`/`BUREAU_TLS_KEY`, se entrambi
impostati (un solo percorso è un errore esplicito), altrimenti da una CA locale
generata e rinnovata in `bureau_tls/`. Con un certificato fornito non viene
generata una CA: `ensure_tls_certificates` non viene chiamata, la coppia è
validata subito con `SSLContext.load_cert_chain` invece di scoprirne un errore
al primo handshake, e `/api/tls/ca` resta 503 perché non c'è una CA locale da
scaricare. Con la CA locale i SAN derivano da hostname, FQDN, risoluzione
del nome e `ip -j address show`; su macOS da `ifconfig` e dal nome Bonjour
(`<nome>.local`) al posto di `ip`. Includono gli indirizzi privati e quelli
dello spazio condiviso (RFC 6598). Dopo il login è possibile scaricare solo
il certificato della CA locale. Il service worker è network-only: nessuna
cache di API, credenziali o conversazioni.

Con la CA locale, al riavvio il servizio rigenera il certificato server se
cambiano gli indirizzi. Per forzare il rinnovo a servizio fermo, rinominare
`server.crt` e riavviare tramite gli [script di gestione](guide/README-it.md#gestione-del-servizio).
Rinominare invece l'intera directory `bureau_tls/` genera una nuova CA al
riavvio: proteggere il backup delle chiavi e ripetere la
[verifica sui dispositivi](guide/README-it.md#accedi-dal-browser).

## Notifiche Web Push

Le push sono opt-in per browser e origin: SQLite conserva le iscrizioni, mentre
la chiave VAPID è generata al primo utilizzo e conservata in `bureau_push/` con
permessi privati. API autenticate su HTTPS registrano, rinnovano e rimuovono le
iscrizioni; le mutazioni verificano anche origine e intestazione anti-CSRF. Gli
endpoint sono limitati ai servizi push supportati e l'invio non segue redirect.
I job asincroni segnalano gli stati terminali di tutti i provider e, per Copilot
e Claude, le domande pendenti. L'invio cifrato avviene fuori dal loop del job;
iscrizioni scadute restano inattive finché non vengono rimosse o sostituite,
evitando di riattivarle silenziosamente; gli altri errori sono registrati nei
log, senza ritentare. Il TTL delle domande non supera la loro scadenza. Il
payload cifrato contiene cartella, titolo e anteprima limitata dell'evento;
il service worker mostra un avviso e apre la chat.
Rinnovi non consegnati al server vengono sincronizzati alla riapertura. Le
notifiche locali restano separate e sono sospese dove la push è attiva.

## Non-obiettivi

L'integrazione GitHub nativa, gli agenti di revisione nella UI e la conversione
delle cronologie tra provider sono fuori ambito.
