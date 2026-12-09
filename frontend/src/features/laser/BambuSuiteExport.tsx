import { useState } from "react";
import { useTranslation } from "react-i18next";

// «Per Bambu Suite e MakerWorld» (2026-11-27, richiesta dell'utente: caricare
// i lavori laser su MakerWorld, sezione Laser e taglio, che vuole il .lac di
// Bambu Suite). FabCompass non scrive il .lac (formato non pubblico, nessuno
// ha mai verificato un .lac scritto da fuori): scarica un SVG in mm con i
// colori che Bambu Suite usa per le lavorazioni (engine
// laser/raster.program_svg); il .lac lo salva Bambu Suite. Solo link al
// download gratuito di Bambu Suite, niente affiliati.

const SUITE_URL = "https://bambulab.com/en/download";
const MW_URL = "https://makerworld.com";

export default function BambuSuiteExport({
  getSvg,
  filename,
  disabled,
}: {
  getSvg: () => Promise<Blob>;
  filename: string;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  async function download() {
    setBusy(true);
    setErr("");
    try {
      const blob = await getSvg();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="gen-downloads bambu-suite">
      <summary>{t("Per Bambu Suite e MakerWorld (file SVG)")}</summary>
      <button type="button" className="btn btn-secondary" disabled={disabled || busy} onClick={() => void download()}>
        {busy ? t("Preparo il file…") : t("Scarica l'SVG ({{name}})", { name: filename })}
      </button>
      {err && <div className="status-err small">{err}</div>}
      <div className="muted small">
        {t("Nel file i colori dicono cosa fare: nero = incisione piena, immagine in grigi = incisione di una foto, blu = linee incise, rosso = taglio. Misure in millimetri, giuste. Potenza e velocità non passano: le sceglie Bambu Suite in base al materiale.")}
      </div>
      <ol className="small">
        <li>
          {t("Apri Bambu Suite (gratuito:")}{" "}
          <a href={SUITE_URL} target="_blank" rel="noreferrer">
            {t("pagina dei download di Bambu Lab")}
          </a>
          {t(") e crea un progetto nuovo per il tuo laser.")}
        </li>
        <li>{t("Importa l'SVG (trascinalo nella finestra o usa Importa): le parti arrivano già alla misura giusta.")}</li>
        <li>{t("Controlla le lavorazioni: le parti rosse su «Taglio», quelle blu su «Incisione di linee», quelle nere e l'immagine su «Incisione». Scegli il materiale: potenza e velocità arrivano da lì.")}</li>
        <li>{t("Salva il progetto: Bambu Suite crea il file .lac.")}</li>
        <li>
          {t("Su")}{" "}
          <a href={MW_URL} target="_blank" rel="noreferrer">
            MakerWorld
          </a>{" "}
          {t("premi «Carica», scegli la sezione Laser e taglio e aggiungi il .lac, con le foto vere del pezzo inciso.")}
        </li>
      </ol>
      <div className="muted small">
        {t("Lo stesso SVG si apre anche in LightBurn, xTool Creative Space e Inkscape.")}
      </div>
    </details>
  );
}
