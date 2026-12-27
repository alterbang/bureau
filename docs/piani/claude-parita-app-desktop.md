# Piano: ridurre il divario tra Claude in Bureau e nell'app desktop

Stato al 24/12/2026: fasi 1 e 2 eseguite, le successive sono proposte. Il preset di
sistema `claude_code` è già impostato in `providers/claude/config.py`.

## Punto di partenza

Confronto tra una sessione dell'app desktop e una aperta da Bureau in modalità
Agent (SDK 0.2.193, CLI incluso 2.1.346):

- **Uguali:** file, ricerca, shell, subagent, web, `AGENTS.md`, memoria
  persistente.
- **Mancanti in Bureau (prima della fase 1):** server MCP, browser, controllo del PC, strumenti e
  servizi propri dell'app, alcune skill, l'agente `claude-code-guide`.
- **Diverso:** il modello (Sonnet 5.5 in Bureau, Sonnet 5.6 nell'app).

L'obiettivo non è la parità completa: gestione di sessioni, pannelli e finestre
appartiene all'app desktop e non ha un equivalente utile in Bureau.

## Fase 1: configurazione (eseguita)

Provata con una sessione SDK avviata con le stesse opzioni di Bureau, non
dall'interfaccia.

- **Browser:** server `playwright` nel registro MCP di Bureau
  (`@playwright/mcp@0.0.88`, headless, profilo isolato, Microsoft Edge: Chrome
  non è installato). Come ogni server attivo, è selezionato per default nelle
  chat di tutti i provider; si disattiva dalle impostazioni MCP.
- **Correzione necessaria:** Bureau accettava solo comandi MCP che iniziavano
  con `/`; ora accetta anche i percorsi assoluti di Windows.
- **PATH del server:** il PATH di sistema del PC contiene una virgoletta
  spaiata (`C:\Program Files\PowerShell\7"`), per cui `npx` non trova `node`.
  Il server imposta un proprio PATH; correggere quello di sistema lo renderebbe
  superfluo.
- **Skill `docx`, `pptx`:** nessuna installazione. Sono già sincronizzate
  dall'account in `~/.claude/skills/synced` e disponibili nella sessione. La
  gestione skill e plugin di Bureau riguarda solo Copilot.
- **Connettori claude.ai:** dopo il login, Claude Docs si collega senza
  configurazione.

## Fase 2: modello e versione del CLI (eseguita)

`claude-agent-sdk` aggiornato da 0.2.193 a 0.2.205 (CLI 2.1.358), modificando
solo la sua riga in `constraints.txt`: `utilities/refresh-constraints.sh`
richiede un virtualenv in formato Unix e aggiornerebbe tutte le dipendenze.

- Il selettore offre Sonnet 5.6 e Opus 5.6. Il default resta Sonnet 5.5: per
  usare 5.6 va scelto nella chat.
- Suite completa: 692 test, 46 saltati, nessun errore.
- Prova reale con le opzioni di Bureau: nuova chat, ripresa, domanda
  interattiva, rewind dei file e interruzione. Non provata dall'interfaccia.

## Fase 3: piccole modifiche al codice

- **Claude in Chrome:** il CLI ha l'opzione `--chrome`, passabile con
  `extra_args`. Prima va provato che funzioni tramite SDK. Se sì, impostazione
  del provider Claude, disattivata di default, in fondo alle impostazioni e con
  testi in italiano e inglese. Chrome resta quello del PC che ospita Bureau,
  anche quando si scrive da un altro dispositivo.
- **`claude-code-guide`:** definibile con `ClaudeAgentOptions.agents`. Utilità
  bassa: farlo solo se serve davvero.

## Fase 4: strumenti propri di Bureau

Un server MCP interno all'SDK (`create_sdk_mcp_server`), registrato dal
provider Claude, per le funzioni dell'app che hanno senso da remoto:

1. **Invio di un file:** Claude pubblica un file e Bureau mostra il link HTTPS
   per scaricarlo. Servono limiti sui percorsi consentiti, autenticazione e
   nessun percorso arbitrario nell'URL.
2. **Notifica:** riuso delle notifiche push esistenti.

Widget grafici e pannelli richiedono rendering dedicato nel frontend: da
valutare solo dopo, se emerge un bisogno concreto.

## Escluso

| Funzione | Motivo |
| --- | --- |
| Controllo del PC | Nessuna opzione nell'help del CLI incluso; richiederebbe un server MCP di terzi con accesso completo al desktop |
| Gestione sessioni, finestre, terminale dell'app | Bureau ha già la propria interfaccia |
| Strumenti per le PR dell'app | `gh` da shell copre l'uso |
| Claude Docs, artifact, attività programmate dell'app | Dipendono da servizi dell'app; rivalutare i connettori dopo la fase 1 |

## Sicurezza

Le modalità di Bureau restano invariate. In Agent (`bypassPermissions`) un
browser con sessioni autenticate o i connettori dell'account sono utilizzabili
senza conferme; chi vuole confermare ogni chiamata MCP ha già la modalità
Accept edits. La modalità Plan esclude gli MCP (`strict_mcp_config`) e la modalità
Ask non ha strumenti integrati. Per il browser usare un profilo separato.

## Verifica

Dopo ogni fase, ripetere da Bureau la richiesta di elenco di strumenti, skill,
server MCP, istruzioni e modello, e provare almeno una chiamata reale per ogni
capacità aggiunta: comparire nell'elenco non basta.
