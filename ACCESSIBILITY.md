# Accessibility

**English** · [Italiano](#accessibilita-italiano)

FabCompass is made for people who are not experts, so being easy to use is
part of its purpose. This page says honestly what works today, what does
not, and how to tell us about a barrier.

## What we aim for

- Plain language: short sentences, every technical word explained, step by
  step guides, lessons with quizzes.
- Everything usable with keyboard and screen reader, readable contrast,
  no information given only by colour.
- Safety first: on CNC and laser, stopping a machine must always be easy
  to reach.

## Supported environments

- Windows (64 bit). macOS and Linux will come after the beta.
- Interface in Italian and English.
- Most functions work without internet; the AI runs on your PC.

## What works today

- Buttons and controls have text labels; many icons have a description
  for screen readers (`aria-label`).
- Most pictures that carry information have an alternative text;
  decorative ones are skipped by screen readers.
- Animations are reduced when Windows asks for less motion
  (*Settings → Accessibility → Visual effects → Animation effects*).
- Machine checks use a symbol as well as a colour (✓, !, ○, –).

## Known limitations

- Only a dark theme; there is no light or high-contrast theme yet.
- The 3D, laser and CNC previews need a mouse or touchpad and are not
  described to screen readers.
- Keyboard navigation works in forms and buttons, but some panels (plate
  editor, drawing on photos) need the mouse.
- FabCompass has not been tested with a screen reader (NVDA, Narrator)
  yet.
- Text size follows the window: there is no setting for larger text yet.

## Report a barrier

Open an issue with the **Bug report** template and write "accessibility"
in the title, or add the `accessibility` label. Tell us what you were
trying to do, what got in the way and which assistive technology you use,
if any. Barriers that stop someone from using a machine safely are fixed
first.

---

<a id="accessibilita-italiano"></a>

# Accessibilità (italiano)

[English](#accessibility) · **Italiano**

FabCompass è fatto per chi non è esperto: essere facile da usare fa parte
del suo scopo. Questa pagina dice con onestà cosa funziona oggi, cosa no e
come segnalarci un ostacolo.

## Cosa vogliamo

- Linguaggio semplice: frasi brevi, ogni parola tecnica spiegata, guide
  passo per passo, lezioni con quiz.
- Tutto usabile con tastiera e lettore di schermo, contrasto leggibile,
  nessuna informazione data solo dal colore.
- Prima la sicurezza: su CNC e laser fermare la macchina deve essere
  sempre a portata di mano.

## Dove funziona

- Windows (64 bit). macOS e Linux arriveranno dopo la beta.
- Interfaccia in italiano e inglese.
- Quasi tutto funziona senza internet; l'intelligenza artificiale gira
  sul tuo PC.

## Cosa funziona oggi

- Pulsanti e comandi hanno un testo; molte icone hanno una descrizione per
  i lettori di schermo (`aria-label`).
- Quasi tutte le immagini che danno informazioni hanno un testo
  alternativo; quelle decorative vengono saltate dai lettori di schermo.
- Le animazioni si riducono quando Windows chiede meno movimento
  (*Impostazioni → Accessibilità → Effetti visivi → Effetti di
  animazione*).
- I controlli delle macchine usano un simbolo oltre al colore (✓, !, ○, –).

## Limiti conosciuti

- C'è solo il tema scuro; non c'è ancora un tema chiaro o ad alto
  contrasto.
- Le anteprime 3D, laser e CNC si usano con mouse o touchpad e non sono
  descritte ai lettori di schermo.
- Con la tastiera si usano moduli e pulsanti, ma alcuni pannelli (piatto
  con più oggetti, disegno sulle foto) richiedono il mouse.
- FabCompass non è ancora stato provato con un lettore di schermo (NVDA,
  Assistente vocale).
- La dimensione del testo segue la finestra: non c'è ancora un'opzione per
  ingrandirlo.

## Segnalare un ostacolo

Apri una issue con il modello **Errore** e scrivi "accessibilità" nel
titolo, oppure aggiungi l'etichetta `accessibility`. Racconta cosa stavi
cercando di fare, cosa te lo ha impedito e quale tecnologia assistiva usi,
se ne usi una. Gli ostacoli che impediscono di usare una macchina in
sicurezza si correggono per primi.
