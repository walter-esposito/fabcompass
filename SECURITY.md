# Security policy

**English** · [Italiano](#regole-di-sicurezza-italiano)

## Supported versions

Only the latest release receives fixes. FabCompass updates itself: when a
new version is out, the app offers to install it at startup.

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Use
[private vulnerability reporting](../../security/advisories/new) instead
(tab *Security* → *Report a vulnerability*). Only the maintainer will see
it.

Useful things to include: the FabCompass version, what an attacker can do,
the steps to reproduce it. Do not include your own passwords or the
contents of `~/.orcaforge/connections.json`.

You will get an answer as soon as possible. FabCompass is a free project
kept by one person, so there is no bug bounty, but you will be thanked in
the release notes if you wish.

## What counts as a security problem

FabCompass runs a local engine on `127.0.0.1` and talks to printers,
lasers and CNC machines on your home network. Examples:

- the engine accepting requests from other computers or from web pages;
- saved printer passwords or access codes being exposed;
- a file (model, SVG, G-code, update) that can run code on your PC;
- a way to make a machine move or turn on its laser without the user
  pressing start.

---

<a id="regole-di-sicurezza-italiano"></a>

# Regole di sicurezza (italiano)

[English](#security-policy) · **Italiano**

## Versioni seguite

Le correzioni arrivano solo nell'ultima versione. FabCompass si aggiorna da
solo: quando esce una nuova versione, all'avvio l'app propone di
installarla.

## Segnalare un problema di sicurezza

Per favore **non aprire una issue pubblica** per i problemi di sicurezza.
Usa la [segnalazione privata](../../security/advisories/new) (scheda
*Security* → *Report a vulnerability*): la vede solo chi cura il progetto.

Scrivi la versione di FabCompass, cosa può fare chi sfrutta il problema e
i passi per riprodurlo. Non mettere le tue password né il contenuto di
`~/.orcaforge/connections.json`.

Avrai una risposta il prima possibile. FabCompass è gratuito e lo cura una
sola persona, quindi non ci sono premi in denaro, ma se vuoi sarai
ringraziato nelle note della versione.

## Cosa è un problema di sicurezza

FabCompass avvia un motore locale su `127.0.0.1` e parla con stampanti,
laser e CNC della rete di casa. Per esempio:

- il motore che accetta richieste da altri computer o da pagine web;
- password o codici di accesso delle stampanti salvati che finiscono in
  vista;
- un file (modello, SVG, G-code, aggiornamento) che riesce a eseguire
  programmi sul PC;
- un modo per far muovere una macchina o accendere il laser senza che
  l'utente abbia premuto avvio.
