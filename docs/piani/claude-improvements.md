# Piano: allineare il provider Claude a Copilot e usare più funzioni dell'Agent SDK

Stato: approvato dall'utente. Implementate la Fase 1 (punti 1, 2, 5) e la Fase 2 (punti 1-6); steering, rewind con file, file binari e aggiornamento a caldo restano sospesi in attesa delle verifiche reali della Fase 0.

## 1. Contesto

Il provider Claude di Bureau (`providers/claude/`, SDK `claude_agent_sdk` 0.2.193 nel `.venv`) usa una parte ridotta dell'SDK:

- un `ClaudeSDKClient` per turno, chiuso a fine turno;
- opzioni base (`cwd`, `setting_sources`, `thinking` adattivo, `effort`, `permission_mode`, `mcp_servers`, `tools`, `can_use_tool` solo per `AskUserQuestion`);
- permessi in `bypassPermissions` in Agent;
- rewind solo della conversazione, tramite fork (`fork_session`), senza ripristino dei file;
- nessuno steering, nessun evento di contesto, nessun risultato dei tool.

Copilot ha queste funzioni nella UI. Obiettivo: colmare i gap rispetto a Copilot e aggiungere funzioni native Claude oggi non usate.

Decisioni dell'utente:

- In Agent il default resta `bypassPermissions`.
- Nuova modalità **Approve**: scrittura, cancellazione e comandi chiedono conferma in UI; le letture (file locali, remoti, web) non chiedono mai permesso, come la modalità Ask di Bureau.
- Ambito: parità con Copilot e nuove feature.

Vincoli del repo (da `AGENTS.md`):

- capability dichiarate in `providers/registry.py`, mai branch su `provider == "claude"`;
- ogni testo UI ha una chiave in `bureau/locales/{it,en}.json` o `providers/claude/locales/`;
- nessun testo UI aggiuntivo non richiesto;
- nuove voci di Impostazioni in fondo, con **Generale** come prima scheda;
- `docs/*.md` e `app.py`, `static/app.js`, `static/index.html`, `README*.md` in CRLF;
- nessun retry automatico dei prompt;
- nessun dato persistente nel repo; la cronologia viene dalle sessioni native;
- le modifiche backend richiedono "Vai in Impostazioni e seleziona Riavvia servizio".

## 2. Stato verificato nel codice

Gap rispetto a Copilot:

| Gap | Stato attuale | Riferimento |
| --- | --- | --- |
| Steering durante il lavoro | `steer_job` chiama `provider_registry.module("copilot")` e richiede `runner == "sdk"`; per Claude non è disponibile | `bureau/core/jobs.py:1120-1238` |
| Rewind con file | `rewind_points` restituisce `can_restore_files: False`, `file_count: 0`; `fork_rewind` non tocca i file | `providers/claude/integration.py:150-189` |
| Uso del contesto | nessun evento `sdk.context`; `jobs.py:230` lo accetta già con `current_tokens` e `token_limit` | `bureau/core/jobs.py:230-242` |
| Risultati dei tool | emesso solo `tool.execution_start` da `ToolUseBlock`; i `ToolResultBlock` non vengono letti | `providers/claude/runtime.py:156-160` |
| Permessi interattivi | `_handle_tool` permette tutto tranne `AskUserQuestion`, e in Plan nega i tool non di lettura | `providers/claude/runtime.py:192-243` |
| File binari | capability `binary_files` assente per Claude | `providers/registry.py:232-237` |

Capability Claude attuali (`providers/registry.py:229-264`): `bureau_mcp`, `images`, `text_files`, `model_catalog`, `permissions`, `abort`, `rename`, `copy`, `transfer`, `git_commands`, `auto_model_preserves_selection`, `working_directory`, `transient_usage`, `submission`, `reasoning_effort`, `plan`, `rewind`, `rewind_fork`. Modi: `ask`, `agent`, `plan`.

Non pianificati: `change_directory` (il transcript dipende dalla cwd) e statistiche mensili (l'SDK non espone il totale storico, vedi `docs/ARCHITECTURE.md`, sezione "Provider Claude").

Dati SDK confermati nel `.venv` (0.2.193):

- `ClaudeSDKClient.query(prompt | AsyncIterable)`: accetta un iterabile di messaggi utente. Se e come un messaggio inviato durante un turno attivo venga accodato o applicato dalla CLI non è ancora verificato.
- `rewind_files(user_message_id)`: richiede `enable_file_checkpointing=True` e `extra_args={"replay-user-messages": None}` per ricevere `UserMessage` con `uuid`.
- `get_context_usage()`: restituisce `totalTokens`, `maxTokens`, `rawMaxTokens`, `percentage`, `model`, `isAutoCompactEnabled`, `categories`.
- `ToolResultBlock(tool_use_id, content, is_error)`: arriva dentro `UserMessage`.
- `SystemInitData`: `tools`, `mcp_servers`, `slash_commands`, `skills`, `plugins`, `agents`, `model`, `permissionMode`, `capabilities`.
- Messaggi `TaskStartedMessage`, `TaskProgressMessage`, `TaskUpdatedMessage`, `TaskNotificationMessage`; stop con `stop_task(task_id)`.
- `get_mcp_status()`, `toggle_mcp_server(name, enabled)`, `reconnect_mcp_server(name)`.
- `include_hook_events`, `forward_subagent_text`, `max_budget_usd`, `max_turns`, `fallback_model`, `add_dirs`, `task_budget`.

`claude --help` non è disponibile nel PATH di questo host: i flag CLI vanno verificati con il binario configurato (`providers/claude/config.py`, `cli_bin()`).

## 3. Fase 0: verifiche prima del codice (solo lettura o script in `/tmp`)

Nessuna modifica al prodotto. Ogni punto ha un esito che decide se la voce successiva entra nel piano.

1. **Accodamento durante il turno**: con un client reale, inviare un secondo `query()` mentre il primo è in corso. Registrare se la CLI accetta il messaggio, quando lo applica (prossimo tool, prossimo turno, o mai) e se emette un `UserMessage` con `uuid` di conferma. Esito: se non è confermabile, lo steering Claude esce dal piano.
2. **File checkpointing**: con `enable_file_checkpointing=True` e `replay-user-messages`, verificare: (a) il `uuid` dei `UserMessage` utente; (b) `rewind_files` su un client riconnesso con `resume=<session>`; (c) se esiste un'anteprima dei file toccati. Esito: se (b) non funziona su client riconnesso, la modalità file del rewind va rivista.
3. **Init**: confermare la forma di `SystemInitData` in una sessione reale, in particolare `skills`, `slash_commands`, `plugins`, `mcp_servers`.
4. **Contesto**: confermare che `get_context_usage()` funzioni con un client attivo e a fine turno, e il costo in tempo.
5. **Task**: lanciare un task in background (es. `Bash` con `run_in_background`) e registrare la sequenza dei messaggi `Task*`.
6. **Binario**: confermare quale `claude` viene usato (`cli_bin()`) e la sua versione rispetto alla 0.2.193.

Output della Fase 0: una nota breve in `docs/TESTING.md` solo se diventa conoscenza durevole; altrimenti solo nel report del lavoro.

## 4. Fase 1: parità con Copilot

### 4.1 Risultati dei tool

- File: `providers/claude/runtime.py`, nel loop `receive_response()`.
- Leggere `UserMessage.content` con `ToolResultBlock`; emettere `tool.execution_complete` con `toolCallId = tool_use_id`, `success = not is_error`, `result` troncato.
- Il formato deve coincidere con quello che `jobs.py:208` e `static/modules/tool-activity.js` già leggono per Copilot. Verificare il contratto Copilot (`providers/copilot/runtime.py:579`, `672`) prima di scrivere.
- UI: solo se il rendering condiviso non basta; nessun testo nuovo.

### 4.2 Contesto

- File: `providers/claude/runtime.py`, dopo `ResultMessage` e prima di `claude.result`, o in un hook di fine turno.
- Chiamare `client.get_context_usage()` (client ancora connesso) e emettere `sdk.context` con `current_tokens = totalTokens`, `token_limit = maxTokens`.
- `jobs.py:230-242` accetta solo valori interi validi, quindi nessun cambio lato job.
- Errore di `get_context_usage`: loggare e continuare senza emettere l'evento (non è un errore del turno). Questo è un fallimento esplicito nel log, non un fallback silenzioso del risultato.

### 4.3 Steering

- Capability nuova: `steering` in `providers/registry.py` per Claude e Copilot.
- Operazione nuova: `steer_turn` nel manifest Claude, sul modello di `providers/copilot/runtime.py:675` (`steer_turn(job_id, request_id, guidance)`).
- `bureau/core/jobs.py:1120` `steer_job`: sostituire `provider_registry.module("copilot")` con il modulo del provider della chat (`chat_provider(db, row["chat_id"])`), e il controllo `runner == "sdk"` con la capability `steering`. Il controllo `provider_disabled_error` resta.
- Claude: `ClaudeSdkManager.clients[job_id]` contiene il client; inviare `client.query(text)` sullo stesso loop (`self.run`).
- ACK: l'uuid del `UserMessage` di conferma, se la Fase 0 lo conferma; altrimenti stato `uncertain` con la regola esistente (nessun retry automatico).
- Riuso: tabella `job_steers`, route `/api/chat/jobs/<id>/steer`, `static/modules/job-guidance.js`.

### 4.4 Rewind con file

- `providers/claude/config.py`: aggiungere `enable_file_checkpointing=True` e `extra_args["replay-user-messages"] = None` (attenzione: `claude_options` oggi imposta già `extra_args` in Plan con `append-system-prompt`; unire i due dizionari).
- Persistere, per turno, l'uuid del primo `UserMessage` utente (`message_uuid` già passa per `reply_uuid`; aggiungere un campo dedicato in `claude.result` o in un evento a parte).
- `rewind_points` (`providers/claude/integration.py:150`): impostare `can_restore_files` e `file_count` solo se la Fase 0 conferma che il checkpoint esiste per quel punto; per chat create prima di questa modifica, `can_restore_files: False`.
- Modalità `conversation-and-files` in `bureau/core/rewind.py` (`rewind_session`, righe 421-520 circa): chiamare `rewind_files(uuid)` su un client temporaneo riconnesso con `resume=<session>`, poi fare il fork come oggi.
- Capability: `rewind_files` in `providers/registry.py`, separata da `rewind_fork`.
- Il fallimento di `rewind_files` deve essere un errore esplicito, senza ripristino parziale silenzioso; registrare in log quali file sono stati ripristinati, se la CLI lo riporta.

### 4.5 Modalità Approve

- Manifest Claude: aggiungere `approve` in `modes` e `mode_labels` (`provider.claude.approve_mode`, con chiavi it/en).
- `bureau/web/runtime.py:578` `CHAT_MODE_PERMISSIONS`: aggiungere la voce per `approve`, con lo stesso set di permessi di Agent (`("all",)`) salvo diversa indicazione; verificare `static/modules/chat-permissions.js:4` e `mcp-helpers.js:7`, che oggi trattano `agent` e `autopilot` come modalità con tutti i permessi. Il set deve includere `approve`.
- `providers/claude/config.py` `claude_options`: per `approve`, `permission_mode="default"` e `can_use_tool` attivo (come oggi solo in job asincroni, `runtime.py:94`).
- `providers/claude/runtime.py` `_handle_tool`:
  - auto-allow (nessuna domanda): `Read`, `Glob`, `Grep`, `WebSearch`, `WebFetch`, `AskUserQuestion` (già gestito), e i tool MCP dichiarati di sola lettura se l'SDK li espone con annotazioni `readOnlyHint` (`McpToolAnnotations`, verificare);
  - chiede con `turn.ask()` (`providers/claude/interactions.py`): `Edit`, `Write`, `NotebookEdit`, `Bash`, e ogni tool non classificato; opzioni "Consenti" e "Nega", con nome tool e argomenti nella domanda;
  - `Bash` chiede sempre, perché non si può dimostrare che un comando sia di sola lettura;
  - rifiuto o scadenza: `PermissionResultDeny` con messaggio esplicito, nessun retry.
- Interfaccia: riuso di `static/modules/job-interactions.js`. Testi nuovi solo se strettamente necessari (etichette dei pulsanti), con chiavi it/en.
- `validate_submission` e `chat_submission.py:368`: accettare `approve` nel provider Claude.
- Decisione aperta: per "Consenti" una sola volta o per sessione (`PermissionUpdate`)? Default proposto: una sola volta, per sicurezza. Confermare prima di implementare.

### 4.6 File binari (bassa priorità)

Aggiungere `binary_files` solo se la Fase 0 mostra che il tool `Read` gestisce PDF e immagini sul percorso passato. Altrimenti nessuna modifica.

## 5. Fase 2: funzioni nuove dell'SDK

1. **Metadati dall'init**: leggere `SystemMessage` `subtype == "init"` (oggi scartato in `runtime.py`, ramo `SystemMessage`). Salvare `skills`, `slash_commands`, `plugins`, `mcp_servers` in una cache per chat, e usarli per i suggerimenti slash e lo stato MCP senza client extra.
2. **Subagent**: i messaggi con `parent_tool_use_id` oggi vengono scartati (`runtime.py`, ramo `if getattr(message, "parent_tool_use_id", None): continue`). Raggruppare i messaggi sotto il tool che li ha generati; per la cronologia riaperta, `list_subagents` e `get_subagent_messages`.
3. **MCP live**: `get_mcp_status`, `toggle_mcp_server`, `reconnect_mcp_server` su un client temporaneo (stesso schema di `list_models`, `runtime.py:65-80`), esposti come route del provider. UI in `renderMcpServers`. Nessuna modifica alla configurazione MCP salvata.
4. **Task in background**: gestire `TaskStartedMessage`, `TaskProgressMessage`, `TaskUpdatedMessage`, `TaskNotificationMessage` come eventi di progresso del job (`tool.execution_start`-like, nuovo tipo `claude.task.*`). `stop_task` come azione, con la regola della doc SDK: chiudere il task su stato terminale da qualsiasi messaggio.
5. **Osservabilità hook**: `include_hook_events=True` per mostrare gli hook come eventi di progresso; nessun hook personalizzato di Bureau.
6. **Limiti di turno** (in fondo a Impostazioni → Claude): `max_budget_usd`, `max_turns`, `fallback_model`, `add_dirs` per chat. Ogni opzione richiede la sua chiave e una scheda o card in fondo.
7. **`set_model` e `set_permission_mode` a caldo**: solo se la Fase 0 mostra che il riavvio per turno è un costo reale.

Esclusi, con motivo:

- `sandbox`: Bureau isola già per modalità;
- `output_format`: non serve a una chat interattiva;
- `tag_session`, `session_store`: non servono;
- `plugins` dell'SDK: le plugin native arrivano già da `setting_sources`.

## 6. File critici

- `providers/claude/config.py`, `runtime.py`, `integration.py`, `interactions.py`, `stream.py`, `models.py`
- `providers/registry.py` (capability `steering`, `rewind_files`, modalità `approve`, operazioni nuove)
- `bureau/core/jobs.py` (`steer_job` generalizzato, `tool.execution_complete`, `sdk.context`)
- `bureau/core/rewind.py` (modalità file)
- `bureau/web/runtime.py` (`CHAT_MODE_PERMISSIONS`, route MCP e task)
- `bureau/services/chat_submission.py`, `chat_permissions` in `chat_metadata.py`
- `static/modules/job-guidance.js`, `job-interactions.js`, `tool-activity.js`, `job-progress.js`, `chat-permissions.js`, `mcp-helpers.js`
- `bureau/locales/{it,en}.json`, `providers/claude/locales/`
- `docs/ARCHITECTURE.md` (sezione "Provider Claude", CRLF): aggiornare solo per decisioni durevoli (approve, rewind file, steering)
- `README.md`, `README-it.md`: solo se cambia l'uso (nuova modalità)

## 7. Verifica

Comandi reali, da riportare con esito:

```
.venv/bin/python -m unittest discover -s tests
.venv/bin/python -m unittest discover -s tests -p 'test_http_behavior.py'
node tests/run_js_tests.js
node --check static/app.js
git -c core.whitespace=cr-at-eol diff --check
```

Test da aggiungere in `tests/test_claude_provider.py` e nei test JS:

- manifest: capability `steering`, `rewind_files`, modalità `approve`, operazioni nuove;
- `claude_options` per ogni modalità, incluso `extra_args` unito in Plan e Approve;
- classificazione tool in Approve (lettura automatica, scrittura e Bash in chiesta);
- steering: provider risolto dalla chat, rifiuto se la capability manca;
- rewind con file: errore esplicito se il checkpoint manca;
- `sdk.context` emesso con valori validi e scartato con valori non validi;
- `tool.execution_complete` allineato al contratto Copilot;
- Impostazioni: nuove voci in fondo, chiavi it/en presenti.

Verifica end-to-end: solo su una chat Claude di test, mai sull'istanza che ospita la sessione corrente. Riportare solo i comandi realmente eseguiti.

Dopo le modifiche backend: "Vai in Impostazioni e seleziona Riavvia servizio".

## 8. Decisioni ancora aperte

1. "Consenti" in Approve: una sola volta (proposto) o per sessione?
2. Gli MCP di sola lettura in Approve: accettare l'annotazione `readOnlyHint` dell'SDK, o chiedere sempre?
3. Fase 2 (subagent, task, MCP live): implementare tutta la fase o solo la parte di MCP e task?
4. Impostazioni dei limiti di turno (Fase 2, punto 6): sono un default globale o per chat?

## 9. Ordine di esecuzione proposto

1. Fase 0 (verifiche, nessuna modifica al repo).
2. Fase 1.1 e 1.2 (risultati tool e contesto): sono le più sicure.
3. Fase 1.3 (steering), dopo l'esito della verifica 1.
4. Fase 1.5 (Approve), dopo la risposta alla decisione 1.
5. Fase 1.4 (rewind file), dopo la verifica 2.
6. Fase 2, in base alle decisioni 3 e 4.

Ogni passo: test, diff, poi il successivo. Nessun commit senza richiesta esplicita.
