import { useState } from "react";
import { useNavigate } from "react-router-dom";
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
      <h3>Makerables (Makera) · assistito</h3>
      <p className="muted">
        Progetti gratuiti per Carvera e Makera Z1. I termini di Makera non permettono all'app di
        cercare o scaricare dal sito in automatico: lo fai tu dal browser in pochi passi, poi
        l'app ti porta nel percorso giusto.
      </p>
      <ol className="account-steps">
        <li>
          Apri Makerables, cerca il progetto e premi <strong>Scarica</strong> (può servire
          l'accesso con un account Makera).
          <div>
            <button type="button" onClick={() => window.open(SITE, "_blank", "noopener")}>
              Apri Makerables ↗
            </button>
          </div>
        </li>
        <li>
          Incolla il link del progetto e la licenza indicata sulla pagina (es. CC BY-NC-ND 4.0):
          restano associati al lavoro.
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
              placeholder="licenza (es. CC BY-NC-ND 4.0)"
            />
          </div>
        </li>
        <li>
          Scegli il file scaricato:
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
                È il "File NC" del progetto: G-code già calcolato dall'autore per la sua
                macchina (Carvera, Carvera Air o Z1) con i suoi utensili. Usalo così com'è solo
                se è per la tua macchina; altrimenti scarica il "File modello" o un DXF.
              </div>
              <div className="conn-actions">
                <button onClick={() => go("/importa")}>Carica il G-code così com'è (Importa)</button>
              </div>
            </>
          )}
          {DRAWING_EXT.includes(kind) && (
            <div className="conn-actions">
              <button onClick={() => go("/cnc")}>Apri nella CNC guidata</button>
              <button onClick={() => go("/laser")}>Apri nel laser guidato</button>
            </div>
          )}
          {MODEL_EXT.includes(kind) && (
            <div className="conn-actions">
              <button onClick={() => go("/fdm")}>Apri nella stampa 3D guidata</button>
            </div>
          )}
        </div>
      )}
      {(license.toUpperCase().includes("NC") || license.toUpperCase().includes("ND")) && (
        <div className="guided-help">
          Licenza {license.trim()}: "NC" = niente uso commerciale, "ND" = niente modifiche al
          file da ridistribuire. Va bene per uso personale; cita sempre l'autore.
        </div>
      )}
    </div>
  );
}
