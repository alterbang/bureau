# Guida a Bureau

[Read in English](README.md), con capitoli in più su
[Git](git.md), [lavoro in corso](working.md) e [personalizzazione](customize.md).

## Sommario

- **Panoramica:** [Screenshot e demo](#screenshot-e-demo), [cosa gira in locale](#cosa-gira-in-locale) e [app mobile e notifiche](#app-mobile-e-notifiche)

- **Per iniziare:** [Installazione](#installazione), [configurazione dei provider](#configura-i-tuoi-provider) e [accesso dal browser](#accedi-dal-browser), anche [fuori casa](#fuori-casa)

- **Sessioni:** [La prima chat](#la-prima-chat), [prompt ricorrenti](#programmare-prompt-ricorrenti), [impostazioni](#trovare-unimpostazione), [statistiche](#statistiche-crediti-e-cache) e [inoltro tra istanze](#inoltro-tra-istanze)

- **Manutenzione:** [Gestione del servizio](#gestione-del-servizio), [accesso root temporaneo](#accesso-root-temporaneo) e [dati e backup](#dati-e-backup)

- **Documentazione del progetto:** [Architettura](../ARCHITECTURE.md), [come contribuire](../../CONTRIBUTING.md), [sicurezza e privacy](../../SECURITY.md) e [novità](../../CHANGELOG.md)

---

## Screenshot e demo

La stessa sessione su desktop e telefono, con dati di esempio. Seleziona
uno screenshot per vederlo a dimensione intera.

<p align="center">
  <a href="../screenshots/desktop-it.png"><img src="../screenshots/desktop-it.png" width="840" alt="Bureau su desktop con elenco delle sessioni, chat e ispettore Git"></a>
</p>
<p align="center"><em>Desktop — Elenco delle sessioni, chat e ispettore Git</em></p>

<br>

<p align="center">
  <a href="../screenshots/mobile-it.png"><img src="../screenshots/mobile-it.png" width="320" alt="La stessa conversazione sulla ricerca dei sentieri vista dal telefono"></a>
</p>
<p align="center"><em>Mobile — La stessa conversazione su telefono</em></p>

### Bureau in azione

**Desktop** — Passa a Claude mentre GitHub Copilot continua a lavorare.

<p align="center">
  <img src="../screenshots/switch-it.gif" width="840" alt="Chiedi a Copilot di aggiungere un pulsante di esportazione, scegli entrambi i formati GPX e GeoJSON e apri la sessione Claude subito sotto. L’indicatore verde di Copilot resta acceso.">
</p>

<details>
  <summary><strong>Desktop</strong> — Controlla le modifiche Git e gli strumenti usati</summary>
  <br>
  <p align="center">
    <img src="../screenshots/inspector-it.gif" width="840" alt="Demo animata: apri l’ispettore della sessione per vedere il branch, i file modificati e gli strumenti usati dall’agente.">
  </p>
</details>

<details>
  <summary><strong>Mobile</strong> — Riprendi la conversazione dal telefono</summary>
  <br>
  <p align="center">
    <img src="../screenshots/reply-it.gif" width="320" alt="Demo animata: chiedi all’agente di aggiungere test per la ricerca e leggi i risultati sul telefono.">
  </p>
</details>

## Cosa gira in locale?

**Il browser si collega direttamente a Bureau.** Non serve attivare [Copilot CLI Remote](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/steer-remotely), [Claude Code Remote Control](https://code.claude.com/docs/en/remote-control) o [l’accesso remoto a Codex nell’app ChatGPT](https://learn.chatgpt.com/docs/remote-connections).

**Ospiti l’interfaccia, non i modelli.** Bureau usa i tuoi account e gli
strumenti dei provider. Restano validi i costi e i limiti di ciascun provider.
Gli agenti possono eseguire comandi e modificare file con i permessi
dell’utente che esegue Bureau. [Leggi le note su sicurezza e privacy](../../SECURITY.md).

Bureau non sincronizza la cronologia con il cloud. Il provider continua a
elaborare le richieste secondo le proprie politiche sulla privacy e mantiene
le proprie impostazioni di sincronizzazione. Ad esempio, [la sincronizzazione
delle sessioni di Copilot CLI](https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/session-data#session-syncing)
è distinta dal controllo remoto.

### Sul telefono o su un secondo computer

Installa Bureau sul telefono come **app web progressiva (PWA)** direttamente
dal browser. Le [notifiche Web Push](#app-mobile-e-notifiche) ti avvisano
quando termina un lavoro o quando Copilot, Claude o Codex ti fanno una domanda,
**anche ad app chiusa**.

**[Porta una sessione su un altro Bureau](#inoltro-tra-istanze).**
Inoltra una sessione Copilot o Claude direttamente a un’altra istanza
sulla tua rete privata e riprendi lì la conversazione, senza esportarla
a mano.

---

## Installazione

Bureau gira direttamente sul computer come **servizio supervisionato**.

Esegui l’installer per
[Linux](#linux), [macOS](#macos) o [Windows](#windows) con il tuo utente abituale. Lo script
verifica la presenza di Git e Python 3.11 o successivo, ti chiede di scegliere
una password, avvia Bureau e controlla che risponda via HTTPS.

> [!TIP]
> **Vuoi solo dare un’occhiata?** Puoi [accedere e provare la guida](#accedi-dal-browser)
> anche senza provider. Per iniziare subito a chattare, [configura prima il provider](#configura-i-tuoi-provider)
> così l’installer potrà rilevarne la CLI.

I comandi rapidi eseguono uno script da `main` che su una macchina nuova
installa l’ultima release stabile di GitHub. Se preferisci leggere il codice
prima di eseguirlo, clona il repository, passa al [tag della release](https://github.com/alterbang/bureau/releases/latest)
che ti interessa, esamina lo script per [Linux](../../deploy/linux/install.sh),
[macOS](../../deploy/macos/install.sh) o [Windows](../../deploy/windows/install.ps1) nel clone ed esegui da lì il
[comando di installazione](#gestione-del-servizio). Da un clone si installa
la revisione selezionata.

### Linux

Servono `curl`, systemd e accesso a `sudo`. Esegui lo script **senza**
`sudo`. Lo script registra `bureau.service` per l’avvio automatico
all’accensione. Se `apt-get` non è disponibile, installa prima Git,
Python 3.11 o successivo con `venv` e `iproute2`.

Scegli la porta HTTPS (Invio mantiene quella salvata o usa `7891` per una
nuova installazione) e la cartella: la predefinita `~/.local/share/bureau`,
la sottocartella `bureau` della directory corrente oppure un percorso
personalizzato. Se riconfiguri un checkout esistente, viene usato quel checkout.

```bash
curl -fL https://raw.githubusercontent.com/alterbang/bureau/main/deploy/linux/install.sh -o bureau-install.sh && bash ./bureau-install.sh
```

### macOS

Esegui lo script **senza** `sudo`, dal Terminale della tua sessione grafica. Se
manca Git, macOS propone di installare i Command Line Tools: completa
l’installazione e riesegui lo script. Se manca Python 3.11 o successivo,
l’installer usa Homebrew, se disponibile; altrimenti scaricalo da
[python.org](https://www.python.org/downloads/macos/).

Bureau gira come LaunchAgent: parte quando accedi al Mac e resta in esecuzione
finché non esci dalla sessione. macOS può segnalare un nuovo elemento in
background. Quando il Mac è in stop, Bureau e i suoi lavori sono sospesi.

La scelta della porta e della cartella è la stessa di Linux.

```bash
curl -fL https://raw.githubusercontent.com/alterbang/bureau/main/deploy/macos/install.sh -o bureau-install.sh && bash ./bureau-install.sh
```

### Windows

Esegui questa riga in PowerShell. L’installer usa `winget` se manca Git
o Python. L’attività pianificata **Bureau** parte all’accesso a Windows e
resta in esecuzione finché la sessione è aperta.

Scegli la porta HTTPS (Invio
mantiene quella salvata o usa `7891` per una nuova installazione) e la cartella:
la predefinita `%LOCALAPPDATA%\Programs\Bureau`, la sottocartella `bureau`
della directory corrente oppure un percorso personalizzato. Se riconfiguri un
checkout esistente, viene usato quel checkout.

```powershell
irm https://raw.githubusercontent.com/alterbang/bureau/main/deploy/windows/install.ps1 | iex
```

### Opzioni dell’installer

L’installer include automaticamente nell’ambiente Python di Bureau (`.venv`) l’SDK di ogni CLI GitHub Copilot o Claude rilevata. Il rilevamento usa il `PATH` dell’installer e gli eventuali `COPILOT_BIN` o `CLAUDE_BIN`; non verifica l’autenticazione.

Puoi anche includere esplicitamente gli SDK per CLI non ancora installate. Gli altri provider non richiedono SDK. `none` disattiva la selezione automatica, ma non disinstalla gli SDK già presenti.

| Opzione | Linux | macOS | Windows |
| --- | --- | --- | --- |
| GitHub Copilot SDK | `--providers copilot` | `--providers copilot` | `-Providers copilot` |
| Claude Agent SDK | `--providers claude` | `--providers claude` | `-Providers claude` |
| Entrambi gli SDK | `--providers all` | `--providers all` | `-Providers all` |
| Disattivare la selezione automatica degli SDK | `--providers none` | `--providers none` | `-Providers none` |
| Porta HTTPS (predefinita `7891`) | Richiesta interattiva o `--port 8443` | Richiesta interattiva o `--port 8443` | Richiesta interattiva |

**Linux e macOS:** aggiungi le opzioni dopo `./bureau-install.sh` nel comando rapido.

**Windows:** scarica lo script ed eseguilo con `-File`. Per esempio, per
installare entrambi gli SDK (la porta viene richiesta interattivamente):

```powershell
$installer = Join-Path $env:TEMP 'bureau-install.ps1'
iwr -UseBasicParsing https://raw.githubusercontent.com/alterbang/bureau/main/deploy/windows/install.ps1 -OutFile $installer
if ($?) { powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Providers all }
```

## Configura i tuoi provider

Configura almeno un provider con l’utente che esegue Bureau. GitHub Copilot
è facoltativo. Se hai installato la CLI di Copilot o Claude **dopo** Bureau
e manca il relativo SDK, [arresta Bureau e riesegui l’installer](#gestione-del-servizio)
per rilevare la CLI e aggiungere l’SDK.

| Provider | Configurazione sul computer che esegue Bureau |
| --- | --- |
| GitHub Copilot | Installa [GitHub Copilot CLI](https://docs.github.com/en/copilot/how-tos/copilot-cli/use-copilot-cli/overview) ed effettua l’accesso. |
| Claude | Installa [Claude Code](https://code.claude.com/docs/en/setup) e accedi con `claude auth login`. Se il servizio ha una chiave `ANTHROPIC_API_KEY`, questa ha la precedenza. |
| Codex | Installa [Codex CLI](https://developers.openai.com/codex/cli/) con supporto per `app-server` ed esegui `codex login`. |
| Antigravity | Installa la [CLI di Antigravity](https://antigravity.google/docs/getting-started?tab=cli) ed esegui `agy acp --login`. La modalità Agent approva automaticamente comandi e modifiche ai file. |
| Copilot Studio | Salva un secret Direct Line in **Impostazioni → Agenti**. Bureau usa l’endpoint europeo. |

**Per aggiungere un provider**, crea un modulo in `providers/` e dichiarane
le funzionalità nel
[registro dei provider](../../providers/registry.py). Bureau usa queste informazioni
per mostrare i controlli supportati da ciascun provider.

## Accedi dal browser

Per impostazione predefinita Bureau crea un’autorità di certificazione (CA)
locale. Verificala prima di installarla su un dispositivo: il dispositivo
accetterà tutti i certificati firmati da quella CA.

1. Copia sul dispositivo solo il certificato della CA tramite un canale
   fidato. Il percorso è `~/.bureau/bureau_tls/ca.crt` su Linux e macOS o
   `%LOCALAPPDATA%\Bureau\bureau_tls\ca.crt` su Windows.

2. Confronta l’impronta SHA-256 con quella mostrata dall’installer, poi
   installa il certificato come CA attendibile. Su iOS abilita anche la
   fiducia completa in **Impostazioni → Generali → Info → Impostazioni
   attendibilità certificati**.

3. Apri l’indirizzo HTTPS mostrato dall’installer o da `status`. Da un altro
   dispositivo sostituisci `localhost` con il nome del computer sulla LAN o
   il suo IP privato (per un Mac, anche il nome `.local`), mantenendo la porta indicata. Accedi con la password
   scelta durante l’installazione.

Se hai già un certificato attendibile, prima dell’installazione imposta
`BUREAU_TLS_CERT` e `BUREAU_TLS_KEY` nell’ambiente del servizio con i percorsi
assoluti della catena di certificati e della chiave privata. Salta i passaggi
sulla CA locale.

## Fuori casa

Bureau funziona attraverso una VPN privata. Con Tailscale:

1. Installa Tailscale sul computer che esegue Bureau e sul telefono, con lo
   stesso account.

2. Se Bureau era già in esecuzione, riavvia il servizio. All’avvio aggiunge al
   certificato l’indirizzo Tailscale del computer.

3. Sul telefono installa la CA come descritto sopra, poi apri `https://` seguito
   dall’indirizzo `100.x` del computer e dalla porta, `7891` se non l’hai
   cambiata. Con MagicDNS attivo funziona anche il nome breve; il nome completo
   `.ts.net` non è nel certificato.

## App mobile e notifiche

Apri l’indirizzo HTTPS di Bureau sul dispositivo e installa l’app dal browser:

- **Android:** apri il menu di Chrome e scegli **Installa app**.

- **iPhone o iPad:** in Safari scegli **Condividi → Aggiungi alla schermata Home**.
  Se compare l’opzione **Apri come app web**, attivala, poi tocca **Aggiungi**.
  Per le notifiche Web Push servono iOS o iPadOS 16.4 o successivo e l’app
  aggiunta alla schermata Home.

Apri Bureau dalla schermata Home e accedi. In **Impostazioni → Notifiche**
attiva **Attive su questo dispositivo**, concedi il permesso e tocca
**Invia push di prova**. Ripeti su ogni dispositivo.

Tocca la notifica di un lavoro per aprire la chat corrispondente. Per farlo,
il dispositivo deve poter raggiungere Bureau sulla rete privata. Le anteprime
dei messaggi possono apparire sulla schermata di blocco.

---

## La prima chat

La guida interattiva si apre al primo accesso in ogni profilo del browser.
Puoi chiuderla con Esc e riaprirla da
**Impostazioni → Servizio → Avvia la guida interattiva**. Non invia messaggi.
Puoi scegliere tra italiano e inglese in **Impostazioni → Aspetto → Lingua dell’istanza**.

1. In **Impostazioni → Agenti** verifica che il tuo provider sia attivo.
   Riavvia il servizio se richiesto. **Confronto funzionalità** mostra
   modalità e strumenti supportati da ogni provider, anche se disattivato.

2. Nella barra a sinistra scegli provider, modello e modalità. Cambiando
   provider apri una chat separata. Usa **Nuova chat** per iniziare un’altra
   conversazione con lo stesso provider.

3. Digita `/`, o premi il pulsante **/**, per vedere i comandi disponibili e `@` per citare un file del progetto. Se trovi `/cwd`, usalo per
   scegliere la cartella del progetto, oppure premi il nome della cartella sotto
   il composer. Se la chat non può cambiare cartella, come una chat Claude già
   avviata o una chat Antigravity, se ne apre una nuova in quella scelta. Poi prova a chiedere: *Come si
   eseguono i test di questo progetto?*

Apri l’**Ispettore sessione** a destra per vedere lo stato Git, gli strumenti
usati e i messaggi in coda. Seleziona il titolo di un riquadro per espanderlo
o comprimerlo: il browser ricorda lo stato di ogni riquadro.
Ritrovi le conversazioni in **Cartelle** o **Cronologia**. **Cerca**, nella barra laterale, trova parole nei titoli e nei messaggi di tutte le chat e apre il punto esatto. Quando ci sono risposte non lette, una riga sopra l'elenco filtra entrambe le viste mostrando solo quelle chat.

<p align="center">
  <img src="../screenshots/search-it.png" width="840" alt="Risultati della ricerca di sentiero, raggruppati per chat, con le parole trovate evidenziate">
</p>

Per GitHub Copilot, **Istruzioni della sessione** elenca i file riportati
dall’SDK alla fine dell’ultimo turno completato in Bureau, nell’ordine in cui
l’SDK li combina. L’elenco mostra i percorsi, non il contenuto dei file.

Premi **⋯** accanto a un messaggio ricevuto, tienilo premuto o apri il suo menu contestuale
per copiarne il testo originale o inserirlo come citazione Markdown nel composer.

Evita di usare la stessa sessione contemporaneamente da
Bureau e dalla CLI. **Elimina** cancella anche la cronologia nativa, non
solo la voce nella barra laterale.

Le opzioni **Fusion (Auto)** e **Fusion High (Auto)** di Copilot sono
sperimentali. High può consumare più crediti. I permessi degli agenti
variano in base al provider e non isolano il sistema. Lavora solo in
cartelle fidate e controlla le modifiche.
La modalità **Accept edits** di Claude scrive i file nella cartella del progetto
senza chiedere e chiede conferma per comandi shell, strumenti MCP e file esterni.
In **Auto** è Claude a controllare ogni azione; i modelli che non supportano Auto
chiedono invece conferma per scritture e comandi. Ogni approvazione vale per una
sola chiamata.

Per Codex, **Agent (chiedi approvazione)** parte in sola lettura e permette di
decidere se concedere gli accessi richiesti da Codex. **Agent** standard opera
senza sandbox. Durante un turno puoi correggere le istruzioni in corso o mettere
in coda un messaggio separato. I livelli di ragionamento dipendono dal modello.

Per Claude, Codex e GitHub Copilot, il cerchio sotto il composer mostra dopo ogni turno
l’uso del contesto, se disponibile, e diventa arancione dall’80%. Selezionalo per vedere il dettaglio per
categoria quando il modello lo fornisce.

### Far conoscere Bureau all’agente

Gli agenti non sanno di essere usati da Bureau. Scrivi `/badge`,
il sinonimo `/bureau`, oppure premi **Avvia sessione nel Bureau** in una chat vuota
(nascosto se la chat lavora nella cartella di Bureau), per inviare una breve introduzione che rimanda l’agente a
[docs/awareness.md](../awareness.md). L’agente risponde e attende istruzioni:
consuma un turno. Se apre la chat, il messaggio successivo ne diventa il titolo,
dove la rinomina è supportata. Basta una volta per chat. Bureau mostra un
tesserino illustrato; il testo completo resta nella cronologia nativa. In modalità Ask alcuni agenti non possono leggere il file. Non disponibile per Copilot Studio.

Nelle chat Claude puoi chiedere un file della cartella del progetto e scaricarlo
da un link nella chat (fino a 100 MB), oppure chiedere una notifica push quando
vuoi tu. Eliminando la chat si eliminano anche i file inviati. Ask e Plan non
offrono questi strumenti.

Per far usare a Claude Chrome o Edge del computer che ospita Bureau, installa lì
l’[estensione Claude in Chrome](https://claude.ai/chrome), accedi con lo stesso
account Claude e attiva **Impostazioni → Agenti → Claude nel browser**. È
disattivato di default: in Agent e Auto, Claude può agire senza chiedere conferma
sui siti in cui hai già fatto l’accesso.

Dopo un turno di Claude può comparire sopra il composer un prossimo messaggio
suggerito: toccalo, o premi Tab con il composer vuoto, poi modificalo o invialo.
Si disattiva in **Impostazioni → Agenti → Suggerimenti di Claude**.

### Generare immagini

In modalità Agent usa `/image [low|medium|high] [descrizione]` per chiedere
un’immagine anziché una risposta testuale. Prova `/image una mappa dei sentieri ad acquerello`.
Senza descrizione, `/image` usa il contesto della chat, se presente.

GitHub Copilot (anche Autopilot), Codex e Antigravity possono usare gli
strumenti nativi se l’account e il modello lo consentono. Ad esempio,
`/image high un gatto` imposta la qualità nativa su Copilot. Su Codex e
Antigravity il livello facoltativo indica il dettaglio visivo nel prompt,
senza controllare la qualità nativa o il costo. La generazione può
consumare crediti aggiuntivi.

Apri l’anteprima o scegli **Scarica immagine**
per salvare l’originale. La scheda mostra i dettagli disponibili, come prompt,
modello, dimensioni, qualità e crediti. Gli allegati sono una funzione distinta.

Le immagini collegate come `file:///` nella chat possono essere visualizzate
dal computer su cui gira Bureau (PNG, JPEG, GIF, WebP o AVIF; fino a 32 MiB).
Restano locali e devono essere ancora presenti nel percorso originale. Gli utenti
autenticati possono accedere alle immagini locali leggibili dal servizio Bureau.

### Programmare prompt ricorrenti

Apri **Pianificate** nella barra laterale per eseguire un prompt ogni ora,
ogni giorno, nei giorni feriali o ogni settimana. Ogni esecuzione apre una nuova
chat con provider, modello, modalità e cartella scelti. Gli orari sono quelli del
computer che ospita Bureau, che deve essere acceso con il servizio attivo; un orario
mancato viene recuperato una sola volta al riavvio, entro sette giorni. Le modalità
che chiedono conferma aspettano la tua risposta: scegline una che possa finire da
sola, e solo per cartelle fidate. Le esecuzioni consumano limiti o crediti del
provider.

Premi **Nuova attività** per crearne una. Ogni attività mostra la prossima esecuzione e
le ultime: selezionane una per aprire la sua chat. **Esegui ora** la avvia subito;
**Metti in pausa** la conserva senza eseguirla.

<p align="center">
  <img src="../screenshots/schedule-it.gif" width="840" alt="Demo animata: apri Pianificate, crea un’attività che esegue i test nei giorni feriali alle 07:30 e trovi la prossima esecuzione nell’elenco.">
</p>

### Lavorare in un worktree separato

In una chat dentro un repository Git, scrivi `/worktree`, oppure premi il nome del
branch sotto il composer e poi **Nuova chat in un worktree separato**. Bureau apre
una nuova chat su una copia a parte del progetto, con un proprio branch
`bureau/…`. Si parte dall’ultimo commit: le modifiche non salvate in un commit e i
file ignorati, come `.env` o `node_modules`, non vengono copiati. La chat resta
sotto la cartella del progetto originale. Eliminando la chat si rimuove il
worktree, se non contiene modifiche fuori da un commit; il branch resta se ha
commit non uniti altrove.

<p align="center">
  <img src="../screenshots/worktree-it.png" width="640" alt="Il menu del branch sotto il composer, con la voce Nuova chat in un worktree separato">
</p>

### Copiare una chat o tornare a un messaggio precedente

Per Copilot, Claude e Codex, **Copia** crea una chat indipendente in una cartella
esistente senza copiare i file né cambiare branch Git. **Rewind** di Claude
crea una nuova chat prima del messaggio selezionato. Con **Conversazione e file**
riporti a quel punto anche i file del progetto; è disponibile per i messaggi inviati
da Bureau da quando esistono i checkpoint dei file.
**Rewind** di Codex crea una nuova chat fino al turno selezionato, escluso.
Non ripristina i file. Scegli il messaggio iniziale del secondo turno o di uno
successivo, non un messaggio inviato durante il turno.
**Plan** di Claude attende approvazione prima di implementare; alle sue domande
si può rispondere nella chat.

### Trovare un’impostazione

**Impostazioni** si apre su un indice di otto pagine. Ogni voce mostra lo stato attuale
della sua pagina, per esempio gli agenti attivi o la versione installata. Scrivi in
**Cerca** per andare direttamente a una singola impostazione. Sul telefono la pagina
scorre sopra l’indice.

| Pagina | Cosa contiene |
| --- | --- |
| **Aspetto** | Palette, sfondo, animazioni, logo in filigrana, lingua |
| **Notifiche** | Notifiche push su questo dispositivo |
| **Agenti** | Agenti attivi, Claude nel browser, suggerimenti di Claude, secret Direct Line, confronto funzionalità, accesso root temporaneo |
| **Consumi** | Quote, limiti del piano e statistiche locali |
| **Strumenti** | Server MCP, skill e plugin |
| **Git e titoli** | Chi scrive titoli, commit e note di release; account GitHub predefinito |
| **Accesso e dispositivi** | Certificato della CA, trasferimento delle chat tra istanze |
| **Servizio** | Aggiornamenti, riavvio, log, versioni, guida interattiva |

<p align="center">
  <img src="../screenshots/settings-it.gif" width="840" alt="Demo animata: apri le Impostazioni, controlla i limiti del piano Claude nella pagina Consumi, poi cerca sfondo e vai a quell’impostazione.">
</p>

### Statistiche, crediti e cache

Apri **Impostazioni → Consumi**. Distingui la quota mensile
dell’account Copilot dai consumi giornalieri registrati sul computer. Per Codex
controlla l’uso globale e gli eventuali limiti comunicati dall’account. Trovi
token e cache nei dettagli delle risposte per i turni registrati da Bureau.
Per Claude controlla i limiti del piano,
aggiornati dopo ogni turno; richiedono un abbonamento Claude. Le statistiche locali
non sono una fattura: uno zero può indicare che non sono stati registrati eventi.

<p align="center">
  <img src="../screenshots/usage-it.png" width="840" alt="Pagina Consumi con la quota mensile di GitHub Copilot e i crediti giornalieri registrati in locale">
</p>

Nei dettagli di una risposta Copilot, i crediti riguardano il turno. La percentuale
di cache indica quanti token di input sono stati letti dalla cache, non lo sconto
economico. Un dato mancante non equivale a zero. Durante il lavoro il contesto
disponibile può comparire solo temporaneamente.

## Inoltro tra istanze

Usa **Inoltra** per inviare una chat Copilot o Claude a un’altra istanza
di Bureau, per esempio da un computer fisso a un portatile. Il destinatario
riceve una nuova chat per lo stesso provider e l’originale resta sul mittente.
Si trasferisce solo la cronologia, non i file del progetto, gli allegati, le
impostazioni della chat o i lavori in corso.

> [!WARNING]
> **Usa l’inoltro solo su una rete privata fidata.** Bureau non verifica il
> certificato del destinatario. Un impostore potrebbe intercettare il token e
> la cronologia.

1. In **Impostazioni → Accesso e dispositivi → Trasferimento chat tra Bureau** genera
   un token e salvalo su entrambe le istanze.

2. Seleziona **Test** nelle Impostazioni, poi **Inoltra** nel menu della
   chat. In entrambi i casi indica il nome o l’IP del destinatario e,
   separatamente, la sua porta HTTPS se diversa da `7891`.

3. Se non ricevi conferma, controlla l’elenco delle chat sul destinatario
   prima di riprovare.

---

## Gestione del servizio

Esegui i comandi dalla cartella di installazione, con l’utente che ha
installato Bureau. La cartella predefinita è `~/.local/share/bureau` su
Linux e macOS o `%LOCALAPPDATA%\Programs\Bureau` su Windows.

| Azione | Linux | macOS | Windows (PowerShell) |
| --- | --- | --- | --- |
| Mostrare stato, URL e percorso dei log | `bash deploy/linux/status.sh` | `bash deploy/macos/status.sh` | `.\deploy\windows\status.ps1` |
| Arrestare | `bash deploy/linux/stop.sh` | `bash deploy/macos/stop.sh` | `.\deploy\windows\stop.ps1` |
| Avviare | `bash deploy/linux/start.sh` | `bash deploy/macos/start.sh` | `.\deploy\windows\start.ps1` |
| Installare o riconfigurare | `bash deploy/linux/install.sh` | `bash deploy/macos/install.sh` | `.\deploy\windows\install.ps1` |
| Aggiornare a servizio fermo | `bash deploy/linux/update.sh` | `bash deploy/macos/update.sh` | `.\deploy\windows\update.ps1` |
| Disinstallare | `bash deploy/linux/uninstall.sh` | `bash deploy/macos/uninstall.sh` | `.\deploy\windows\uninstall.ps1` |

**Riavvio e aggiornamento.** Attendi la fine dei lavori in corso e in coda,
poi risolvi eventuali rewind in sospeso. In **Impostazioni → Servizio**
scegli **Riavvia servizio** oppure leggi le note in **Aggiornamenti Bureau**
e seleziona **Aggiorna e riavvia**. Bureau installa solo la release stabile
che confermi. Le CLI dei provider si aggiornano separatamente. Se un
aggiornamento non riesce, controlla i log prima di riavviare: il ripristino
non è automatico.

**Dal terminale.** Arrestare Bureau interrompe i lavori in corso. Per
aggiornare esegui `stop`, poi `update` e, solo se l’aggiornamento riesce,
`start`.

Per aggiungere un SDK o cambiare porta, esegui `stop` e poi
`install` con le opzioni desiderate. L’installer avvia Bureau e conserva
la porta salvata se non ne indichi una. Il rilevamento automatico degli SDK
avviene anche quando reinstalli a servizio fermo. Su macOS, riesegui
l’installer a servizio fermo se cambi il `PATH` o la posizione di una CLI. Su Windows, riesegui
l’installer a servizio fermo per aggiornare un task esistente al lanciatore
senza finestra.

### Accesso root temporaneo

Disponibile su Linux, macOS e Windows.

#### Linux e macOS

Per consentire `sudo` agli agenti solo quando serve, scegli **Attiva** in
**Impostazioni → Agenti → Accesso root temporaneo**, oppure scrivi `/root 15m`,
`/root 2h` o `/root 3g` in una chat. Inserisci la password di sistema nella
finestra di dialogo, mai nel messaggio. Il limite è 30 giorni.

Finché l’accesso è attivo, gli agenti di **tutte** le chat possono usare `sudo`
e l’intestazione mostra il tempo residuo: selezionalo per revocare, oppure
scrivi `/root off`. Anche il riavvio di Bureau lo revoca. I processi già avviati
come root continuano. Le modalità Codex con sandbox non possono comunque usare `sudo`.

L’accesso a tempo ha senso solo se di norma `sudo` chiede la password. Se le
Impostazioni segnalano `NOPASSWD`, trova la regola con
`sudo grep -r NOPASSWD /etc/sudoers /etc/sudoers.d`. Prima di rimuoverla con
`visudo`, esegui `sudo -k; sudo -v` per verificare di conoscere la password e
tieni aperta una shell root finché non hai riprovato.

<p align="center">
  <img src="../screenshots/root-it.png" width="480" alt="Finestra Accesso root temporaneo con durata di 2 ore e campo per la password di sistema">
</p>

`sudo` deve condividere l’autorizzazione tra i processi. Raspberry Pi OS lo fa già,
macOS di norma no. Se Bureau lo richiede, esegui con l’utente di Bureau:

```bash
echo "Defaults:$(id -un) timestamp_type=global" | sudo tee /etc/sudoers.d/bureau-timestamp
sudo chmod 440 /etc/sudoers.d/bureau-timestamp && sudo visudo -c
```

Con questa impostazione, anche usare `sudo` nel tuo terminale autorizza gli agenti
fino alla scadenza di `sudo`, di solito da 5 a 15 minuti. Esegui `sudo -K` per
chiuderla prima.

Se il computer resta in stop fino alla scadenza di `sudo`, l’accesso termina prima del
tempo scelto.

#### Windows

Usa la stessa impostazione o `/root`, poi conferma la richiesta di Controllo account
utente (UAC) sul desktop del PC, di persona o da desktop remoto. Se non appare in primo
piano, controlla la barra delle applicazioni. Senza durata l’accesso vale fino al logout
da Windows; `/root 15m`, `/root 2h` o `/root 3g` impostano un limite.

Gli agenti eseguono i comandi da amministratore con `bureau-root <programma> [argomenti]`.
Il comando non può chiedere input. Gli agenti di **tutte** le chat possono usarlo finché
non revochi l’accesso. Il riavvio di Bureau dalle Impostazioni non lo revoca; `stop.ps1`
sì, e interrompe i comandi da amministratore ancora in corso. Se UAC è impostato per non
notificare mai, Bureau rifiuta l’attivazione.

### Dati e backup

Bureau conserva impostazioni, dati dei lavori, allegati, credenziali, chiavi
e certificati TLS in `~/.bureau` su Linux e macOS o `%LOCALAPPDATA%\Bureau` su Windows.

> [!NOTE]
> **Questa cartella da sola non è un backup completo.** Copilot, Claude e Codex
> conservano la cronologia delle sessioni nei rispettivi profili. Salva
> separatamente quei profili e i tuoi progetti. Proteggi i backup con la stessa
> cura con cui proteggi il computer.

### Disinstallazione e reinstallazione

**Linux e macOS** — La disinstallazione rimuove servizio e ambiente Python dopo conferma,
conservando clone e dati.

**Windows** — La disinstallazione richiede conferma ed elimina definitivamente
l’intera cartella di installazione, inclusi file personali e modifiche Git.
Una seconda conferma elimina `%LOCALAPPDATA%\Bureau`; altrimenti i dati sono
conservati. Profili e sessioni native dei provider non vengono rimossi. La
disinstallazione rifiuta percorsi contenenti collegamenti: risolvili
manualmente prima di riprovare.

Per reinstallare, usa il comando online sopra
o una copia dell’installer salvata fuori dalla cartella eliminata: entrambi
chiedono porta e cartella. Se i dati sono stati conservati, Invio mantiene la porta salvata.

Se non usi più la CA locale, rimuovila dalle autorità attendibili di ogni dispositivo.
