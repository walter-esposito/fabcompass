// Controllo delle slide animate dell'Accademia (npm run check:slides):
// ogni lezione ha le sue slide, ogni scena si disegna a ogni istante senza
// numeri rotti, i testi sono corti e tradotti. Con --html <file> salva i
// fotogrammi per guardarli; con --missing elenca le frasi senza inglese.
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import { writeFileSync } from "node:fs";
import en from "../src/i18n/locales/en.json";
import { LESSONS } from "../src/features/academy/lessons";
import { DECKS } from "../src/features/academy/slides/decks";
import { SCENES } from "../src/features/academy/slides/scenes";

const missing = new Set<string>();
const dict = en as Record<string, string>;
const words = (s: string) => /[a-zàèéìòù]{2}/i.test(s) && !/^[\d\s.,×÷=+()°-]*(mm|g|nm|kHz|cm)?$/.test(s);
await i18n.use(initReactI18next).init({
  lng: process.argv.includes("--en") || process.argv.includes("--missing") ? "en" : "it",
  resources: { en: { translation: dict } },
  keySeparator: false,
  nsSeparator: false,
  interpolation: { escapeValue: false },
  parseMissingKeyHandler: (k: string) => {
    if (i18n.language === "en" && words(k)) missing.add(k);
    return k;
  },
});

const errors: string[] = [];
const seen = new Map<string, string[]>();
for (const l of LESSONS) {
  const deck = DECKS[l.id];
  if (!deck?.length) {
    errors.push(`${l.id}: nessuna slide`);
    continue;
  }
  deck.forEach((s, i) => {
    i18n.t(s.h);
    if (s.d) i18n.t(s.d);
    if (s.h.length > 48) errors.push(`${l.id}/${i + 1}: titolo lungo (${s.h.length}): ${s.h}`);
    if ((s.d?.length ?? 0) > 95) errors.push(`${l.id}/${i + 1}: riga lunga (${s.d!.length}): ${s.d}`);
    const key = `${s.s} ${JSON.stringify(s.o ?? {})}`;
    seen.set(key, [...(seen.get(key) ?? []), `${l.id}/${i + 1}`]);
  });
}
for (const id of Object.keys(DECKS)) if (!LESSONS.some((l) => l.id === id)) errors.push(`${id}: slide senza lezione`);
const used = new Set([...seen.keys()].map((k) => k.split(" ")[0]));
for (const s of Object.keys(SCENES)) if (!used.has(s)) errors.push(`scena mai usata: ${s}`);

const draw = (key: string, p: number) => {
  const [name] = key.split(" ");
  const o = JSON.parse(key.slice(name.length + 1));
  return renderToStaticMarkup(h("svg", { viewBox: "0 0 400 225", xmlns: "http://www.w3.org/2000/svg" }, SCENES[name as keyof typeof SCENES](p, o)));
};
let html = "";
const shots = [0.45, 1];
for (const key of seen.keys()) {
  try {
    for (let f = 0; f <= 40; f++) {
      const out = draw(key, f / 40);
      const bad = out.match(/NaN|undefined|Infinity|(?:width|height|r|rx)="-[\d.]+"/);
      if (bad) {
        errors.push(`${key} a p=${f / 40}: ${bad[0]}`);
        break;
      }
    }
    html += `<div>${shots.map((p) => draw(key, p)).join("")}<b>${seen.get(key)![0]} ${key.slice(0, 40).replace(/</g, "&lt;")}</b></div>`;
  } catch (e) {
    errors.push(`${key}: ${String(e)}`);
  }
}
const at = process.argv.indexOf("--html");
if (at > 0) writeFileSync(process.argv[at + 1], html);
if (process.argv.includes("--missing")) console.log(JSON.stringify([...missing], null, 0));
else {
  const n = Object.values(DECKS).reduce((a, d) => a + d.length, 0);
  console.log(`${Object.keys(DECKS).length} lezioni, ${n} slide, ${Object.keys(SCENES).length} scene, ${missing.size} frasi senza inglese`);
  errors.forEach((e) => console.log("ERRORE", e));
  process.exitCode = errors.length || missing.size ? 1 : 0;
}
