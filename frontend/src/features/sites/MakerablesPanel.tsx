import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Trans, useTranslation } from "react-i18next";
import { formatHint } from "../../api/formats";
import type { SiteFileMeta } from "../../types";

// Makerables (community progetti Makera) - SEMPRE ASSISTITO.
// Nessuna API pubblica e i termini Makera vietano spider/crawl/scrape
// (makera.com/policies/terms-of-service, sez. 13(i), verificato
// 2026-11-01): l'app non cerca e non scarica nulla dal sito. L'utente
// scarica i file nel browser e li sceglie qui; l'app li indirizza al
// percorso giusto conservando link e licenza del progetto.

const SITE = "https://www.makerables.com/it/projects";

const GCODE_EXT = ["nc", "cnc", "gcode", "tap"];
const DRAWING_EXT = ["dxf", "svg"];
const MODEL_EXT = ["stl", "3mf", "obj", "ply"];

function ext(name: string): string {
  return (name.split(".").pop() ?? "").toLowerCase();
}

// "40mm-coin-vise-2-sided-cnc-milling" -> "40mm coin vise 2 sided cnc milling"
function titleFromUrl(url: string): string {
  const m = /\/project\/([^/?#]+)/.exec(url);
  return m ? decodeURIComponent(m[1]).replace(/-/g, " ") : "";
}

export default function MakerablesPanel() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [url, setUrl] = useState("");
  const [license, setLicense] = useState("");
  const [file, setFile] = useState<File | null>(null);

  const kind = file ? ext(file.name) : "";
  const meta: SiteFileMeta = {
    source: "Makerables",
    title: titleFromUrl(url) || null,
    license: license.trim() || null,
    url: url.trim() || null,
  };

  function go(path: string) {
    if (!file) return;
    navigate(path, { state: { incoming: { file, meta } } });
  }

  return (
    <div className="panel sites-mw">
      <div className="sites-mw-head">
        <h3>{t("Makerables (Makera)")}</h3>
        <span className="badge badge-warn">{t("Assistito")}</span>
      </div>
      <p className="muted">
        {t("Progetti gratuiti per Carvera e Makera Z1. I termini di Makera non permettono all'app di cercare o scaricare dal sito in automatico: lo fai tu dal browser in pochi passi, poi l'app ti porta nel percorso giusto.")}
      </p>
      <ol className="account-steps">
        <li>
          <Trans
            i18nKey="makerables.step1"
            defaults="Apri Makerables, cerca il progetto e premi <strong>Scarica</strong> (può servire l'accesso con un account Makera)."
            components={{ strong: <strong /> }}
          />
          <div>
            <button
              className="btn btn-ghost"
              type="button"
              onClick={() => window.open(SITE, "_blank", "noopener")}
            >
              {t("Apri Makerables ↗")}
            </button>
          </div>
        </li>
        <li>
          {t("Incolla il link del progetto e la licenza indicata sulla pagina (es. CC BY-NC-ND 4.0): restano associati al lavoro.")}
          <div className="guided-row">
            <input
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="https://www.makerables.com/it/project/…"
            />
            <input
              type="text"
              value={license}
              onChange={(e) => setLicense(e.target.value)}
              placeholder={t("licenza (es. CC BY-NC-ND 4.0)")}
            />
          </div>
        </li>
        <li>
          {t("Scegli il file scaricato:")}
          <input
            type="file"
            accept={[...GCODE_EXT, ...DRAWING_EXT, ...MODEL_EXT, "step", "stp", "f3d"]
              .map((e) => `.${e}`)
              .join(",")}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </li>
      </ol>

      {file && (
        <div className="guided-op guided-op-on">
          <div className="muted">
            {file.name}: {formatHint(kind)}
          </div>
          {GCODE_EXT.includes(kind) && (
            <>
              <div className="guided-help">
                {t("È il \"File NC\" del progetto: G-code già calcolato dall'autore per la sua macchina (Carvera, Carvera Air o Z1) con i suoi utensili. Usalo così com'è solo se è per la tua macchina; altrimenti scarica il \"File modello\" o un DXF.")}
              </div>
              <div className="conn-actions">
                <button className="btn btn-secondary" onClick={() => go("/importa")}>
                  {t("Carica il G-code così com'è (Importa)")}
                </button>
              </div>
            </>
          )}
          {DRAWING_EXT.includes(kind) && (
            <div className="conn-actions">
              <button className="btn btn-secondary" onClick={() => go("/cnc")}>
                {t("Apri nella CNC guidata")}
              </button>
              <button className="btn btn-secondary" onClick={() => go("/laser")}>
                {t("Apri nel laser guidato")}
              </button>
            </div>
          )}
          {MODEL_EXT.includes(kind) && (
            <div className="conn-actions">
              <button className="btn btn-secondary" onClick={() => go("/fdm")}>
                {t("Apri nella stampa 3D guidata")}
              </button>
            </div>
          )}
        </div>
      )}
      {(license.toUpperCase().includes("NC") || license.toUpperCase().includes("ND")) && (
        <div className="guided-help">
          {t("Licenza {{lic}}: \"NC\" = niente uso commerciale, \"ND\" = niente modifiche al file da ridistribuire. Va bene per uso personale; cita sempre l'autore.", { lic: license.trim() })}
        </div>
      )}
    </div>
  );
}