import { useTranslation } from "react-i18next";

// Avviso "il telefono leggerà il QR?" dei generatori con QR (Portachiavi,
// Biglietto). Un QR stampato si legge solo se i quadratini hanno un colore
// diverso dallo sfondo e PIÙ SCURO: con un solo colore c'è solo l'ombra del
// rilievo (quasi mai basta), con scritte chiare su base scura molte
// fotocamere non lo riconoscono.

function luminance(hex: string): number {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return 0.5;
  const n = Number.parseInt(m[1], 16);
  const ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}

export default function QrHint({
  hasQr,
  twoColors,
  baseColor,
  featureColor,
}: {
  hasQr: boolean;
  twoColors: boolean;
  baseColor: string;
  featureColor: string;
}) {
  const { t } = useTranslation();
  if (!hasQr) return null;
  let msg = "";
  if (!twoColors) {
    msg = t("Con un solo colore il QR si vede solo dall'ombra del rilievo e il telefono di solito non lo legge. Scegli «2 colori»: quadratini scuri su base chiara.");
  } else {
    const lb = luminance(baseColor);
    const lf = luminance(featureColor);
    if (lf >= lb) {
      msg = t("Il QR ha i quadratini più chiari dello sfondo: molti telefoni non lo leggono. Scegli una base chiara e le scritte scure (es. bianco e nero).");
    } else if ((lb + 0.05) / (lf + 0.05) < 3) {
      msg = t("I due colori sono poco diversi: il telefono potrebbe non leggere il QR. Usa colori molto diversi, es. bianco e nero.");
    }
  }
  if (!msg) return null;
  return <div className="hint-warn small">⚠ {msg}</div>;
}
