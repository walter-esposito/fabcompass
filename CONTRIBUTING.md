# Contributing to FabCompass

**English** · [Italiano](#contribuire-a-fabcompass-italiano)

Thank you! FabCompass is free and kept by one person, so every test on a
real machine is worth a lot.

## The most useful help: try it on your machine

Many functions have only been tested in software (see *What has been
tested* in the [README](README.md)). If you own a printer, laser or CNC:

1. Try a function and tell how it went with the **Machine test** issue
   template, even if everything worked.
2. Add photos of the result if you can.

## Reporting a bug

Use the **Bug report** template. Very useful:

- the FabCompass version (Windows Settings → Apps → Installed apps);
- the machine and how it is connected (Wi-Fi, USB, file on SD card);
- the engine log: `%USERPROFILE%\.orcaforge\logs\engine.log`. Read it
  before attaching it and remove IP addresses or names you do not want to
  publish.

**Never** attach `connections.json`: it contains your access codes.
Security problems go through the [security policy](SECURITY.md), not in
public issues.

## Proposing an idea

Use the **Idea** template and explain what you want to make, not only the
button you would like. FabCompass is for people who are not experts, so
every new function must guide the user step by step.

## Code contributions

Open an issue first for anything bigger than a small fix, so we can agree
on the approach. Setup: see *For developers* in the [README](README.md).

Rules of the project:

- **The interface text is written in Italian**, then translated in
  `frontend/src/i18n/locales/en.json` (the key is the Italian sentence).
- A new function comes with a lesson and a quiz in
  `frontend/src/features/academy/lessons.ts`, and with its entry or keywords in
  `frontend/src/features/guida/tools.ts` so it can be found by searching.
- Add tests: `python -m pytest tests` inside `engine/` must pass, and
  `npx tsc --noEmit` inside `frontend/` must report no errors.
- Keep the existing line endings of each file (some are CRLF).
- No affiliate links, tracking or paid features in the app: FabCompass is
  free forever.
- Code comments are mostly in Italian; English is welcome too.

By sending a contribution you agree that it is published under the
[AGPL-3.0](LICENSE) licence, like the rest of the project.

---

<a id="contribuire-a-fabcompass-italiano"></a>

# Contribuire a FabCompass (italiano)

[English](#contributing-to-fabcompass) · **Italiano**

Grazie! FabCompass è gratuito e lo cura una sola persona: ogni prova su una
macchina vera vale tantissimo.

## L'aiuto più utile: provalo sulla tua macchina

Molte funzioni sono state provate solo al computer (vedi *Cosa è stato
provato* nel [README](README.md#italiano)). Se hai una stampante, un laser
o una CNC:

1. Prova una funzione e racconta com'è andata con il modello di issue
   **Prova su una macchina**, anche se è andato tutto bene.
2. Se puoi, aggiungi le foto del risultato.

## Segnalare un errore

Usa il modello **Errore**. Sono molto utili:

- la versione di FabCompass (Impostazioni di Windows → App → App installate);
- la macchina e come è collegata (Wi-Fi, USB, file sulla scheda SD);
- il registro del motore: `%USERPROFILE%\.orcaforge\logs\engine.log`.
  Leggilo prima di allegarlo e togli gli indirizzi IP o i nomi che non
  vuoi pubblicare.

**Non allegare mai** `connections.json`: contiene i tuoi codici di accesso.
I problemi di sicurezza vanno segnalati come spiegato nelle
[regole di sicurezza](SECURITY.md#regole-di-sicurezza-italiano), non nelle
issue pubbliche.

## Proporre un'idea

Usa il modello **Idea** e spiega cosa vuoi realizzare, non solo il
pulsante che vorresti. FabCompass è per chi non è esperto: ogni nuova
funzione deve guidare passo per passo.

## Contribuire con il codice

Per qualsiasi cosa più grande di una piccola correzione apri prima una
issue, così ci mettiamo d'accordo sul modo. Per preparare il computer vedi
*Per sviluppatori* nel [README](README.md#italiano).

Regole del progetto:

- **I testi dell'interfaccia si scrivono in italiano**, poi si traducono in
  `frontend/src/i18n/locales/en.json` (la chiave è la frase italiana).
- Una nuova funzione arriva con una lezione e un quiz in
  `frontend/src/features/academy/lessons.ts`, e con la sua voce o le parole chiave
  in `frontend/src/features/guida/tools.ts`, così si trova cercando.
- Aggiungi i test: `python -m pytest tests` dentro `engine/` deve passare
  e `npx tsc --noEmit` dentro `frontend/` non deve dare errori.
- Mantieni le terminazioni di riga di ogni file (alcuni sono CRLF).
- Niente link di affiliazione, tracciamenti o funzioni a pagamento
  nell'app: FabCompass è gratis per sempre.
- I commenti nel codice sono soprattutto in italiano; va bene anche
  l'inglese.

Inviando un contributo accetti che sia pubblicato con la licenza
[AGPL-3.0](LICENSE), come il resto del progetto.
