<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/bureau-header-it-light.png">
    <img src="docs/screenshots/bureau-header-it-dark.png" width="680" alt="Bureau — Un solo posto per i tuoi agenti.">
  </picture>
</h1>

<p align="center">
  <a href="docs/guide/README-it.md#installazione">Installazione</a> ·
  <a href="docs/guide/README-it.md">Guida</a> ·
  <a href="CHANGELOG.md">Novità</a> ·
  <a href="README.md">Read in English</a>
</p>

Bureau trasforma un computer sempre acceso, anche un Raspberry Pi, nella casa
dei tuoi agenti di programmazione. Le tue sessioni di **GitHub Copilot, Claude
e Codex** vivono lì. Le apri dal browser di qualsiasi computer o telefono, e
continuano a lavorare quando lo chiudi.

Sono le stesse sessioni che avvii nel terminale, senza nulla da importare.
Bureau non aggiunge account, relay o telemetria propri.
Funzionano anche **Antigravity** e **Copilot Studio**.

<p align="center">
  <a href="docs/screenshots/desktop-it.png"><img src="docs/screenshots/desktop-it.png" width="840" alt="Bureau su desktop con elenco delle sessioni, chat e ispettore Git"></a>
</p>
<p align="center"><em>Interfaccia reale, dati di esempio.</em></p>

> [!WARNING]
> Bureau è per una sola persona su una rete fidata. Gli agenti lavorano con i
> permessi del tuo utente: non esporlo su Internet.
> Leggi le [note sulla sicurezza](SECURITY.md).

## Cosa puoi fare

- **Lasciarlo lavorare.** Attività e messaggi in coda restano sul server. Se cade la connessione o chiudi il browser il lavoro continua, e il telefono ti avvisa quando finisce.
- **Riprendere qualsiasi sessione.** Le chat di Copilot, Claude e Codex avviate nel terminale compaiono in Bureau, raggruppate per progetto.
- **Decidere dal telefono.** Nelle modalità **Accept edits** di Claude e **Agent (chiedi approvazione)** di Codex l’agente chiede prima di procedere: apri la notifica e scegli **Consenti** o **Nega**.
- **[Programmare i prompt](docs/guide/README-it.md#programmare-prompt-ricorrenti)** ogni ora, giorno, giorno feriale o settimana.
- **[Dare a una chat il suo worktree](docs/guide/README-it.md#lavorare-in-un-worktree-separato)**, così due agenti lavorano sullo stesso repository.
- **[Fare commit dalla chat](docs/guide/git.md)** (guida in inglese). Bureau propone il messaggio, tu lo correggi o lo confermi.
- **Vedere cosa è successo.** Branch, file modificati, strumenti usati e messaggi in coda sono accanto alla conversazione.
- **Cercare in tutte le chat** e aprire il messaggio esatto.
- **[Concedere root per un tempo limitato](docs/guide/README-it.md#accesso-root-temporaneo)** su Linux e Windows. Un badge mostra il tempo residuo e permette di revocarlo.
- **[Spostare una chat su un altro computer](docs/guide/README-it.md#inoltro-tra-istanze)** con Bureau.

<p align="center"><img src="docs/screenshots/mobile-it.png" width="240" alt="La stessa sessione sul telefono"></p>

### Prompt pianificati

Ogni esecuzione apre una nuova chat, pronta da leggere quando vuoi.

<p align="center">
  <a href="docs/screenshots/scheduled-it.png"><img src="docs/screenshots/scheduled-it.png" width="840" alt="Pagina Pianificate con un controllo giornaliero delle dipendenze, le ultime esecuzioni e un riepilogo settimanale in pausa"></a>
</p>

### Impostazioni con ricerca

Otto pagine, ciascuna con il suo stato attuale nell’indice.

<p align="center">
  <a href="docs/screenshots/settings-it.png"><img src="docs/screenshots/settings-it.png" width="840" alt="Impostazioni con l’indice delle pagine a sinistra e la pagina Agenti aperta"></a>
</p>

## Installazione

Servono Git e Python 3.11 o successivo. Esegui l’installer con il tuo utente
abituale: chiede una password, avvia Bureau come servizio e controlla HTTPS.

**Linux** (systemd)

```bash
curl -fL https://raw.githubusercontent.com/alterbang/bureau/main/deploy/linux/install.sh -o bureau-install.sh && bash ./bureau-install.sh
```

**macOS** (Apple Silicon o Intel)

```bash
curl -fL https://raw.githubusercontent.com/alterbang/bureau/main/deploy/macos/install.sh -o bureau-install.sh && bash ./bureau-install.sh
```

**Windows** (PowerShell, senza WSL)

```powershell
irm https://raw.githubusercontent.com/alterbang/bureau/main/deploy/windows/install.ps1 | iex
```

Tutti installano l’ultima release stabile. Per leggere prima il codice, vedi
[l’installazione da un clone](docs/guide/README-it.md#installazione).

Poi [collega browser e telefono](docs/guide/README-it.md#accedi-dal-browser) e
[configura un provider](docs/guide/README-it.md#configura-i-tuoi-provider).
Puoi provare la guida interattiva anche senza.

## Fuori casa

Non pubblicare Bureau su Internet. Raggiungilo con una rete privata come
[Tailscale](https://tailscale.com): il certificato creato da Bureau copre anche
l’indirizzo Tailscale del computer.
[Come collegarsi](docs/guide/README-it.md#fuori-casa).

## Cosa supporta ogni provider

| | Copilot | Claude | Codex | Antigravity | Copilot Studio |
| --- | --- | --- | --- | --- | --- |
| Modalità | Ask, Plan, Agent, Autopilot | Ask, Plan, Accept edits, Auto, Agent | Ask, Agent, Agent (chiedi approvazione) | Agent | Agent |
| Sessioni avviate nel terminale | ✓ | ✓ | ✓ | – | – |
| Correggere o accodare mentre lavora | ✓ | ✓ | ✓ | – | – |
| Rewind e copia delle chat | ✓ | ✓ | ✓ | – | – |
| Inoltro delle chat | ✓ | ✓ | – | – | – |
| Comandi Git nella chat | ✓ | ✓ | ✓ | ✓ | – |
| Generazione di immagini | ✓ | – | ✓ | ✓ | – |

**Impostazioni → Agenti → Confronto funzionalità** ha l’elenco completo. I
provider sono moduli: [aggiungi il tuo](CONTRIBUTING.md), per esempio per
Ollama o Mistral.

## Dove vanno i tuoi dati

Ospiti l’interfaccia, non i modelli. Prompt, codice e output degli strumenti
vanno al provider che scegli, con il tuo account e i suoi limiti. Impostazioni,
lavori, allegati e certificati restano sul tuo computer. Bureau contatta GitHub
per controllare le nuove versioni e, se attivi le notifiche, il servizio push
del tuo browser. [Dettagli](docs/guide/README-it.md#cosa-gira-in-locale).

---

Per lavorare su Bureau leggi [CONTRIBUTING](CONTRIBUTING.md) e
l’[architettura](docs/ARCHITECTURE.md).

Bureau è un progetto open source indipendente. Non è affiliato ad alcuno
dei provider citati, né riceve da loro approvazione o sponsorizzazione.
Marchi, loghi e nomi dei prodotti appartengono ai rispettivi titolari.
I riferimenti servono a identificare i prodotti e a descriverne la compatibilità.

Copyright © 2026 Paolo Franchini · [AGPL-3.0-only](LICENSE)
