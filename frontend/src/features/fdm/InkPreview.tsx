import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api } from "../../api/client";

// Anteprima di come un logo/immagine caricato diventa rilievo (Portachiavi,
// Biglietto): l'engine usa la stessa conversione del pezzo (quadratini da
// ~0,25 mm per la misura del logo). Nero = in rilievo.

export default function InkPreview({ imageB64, sizeMm }: { imageB64: string; sizeMm: number }) {
  const { t } = useTranslation();
  const [png, setPng] = useState("");
  const [cellMm, setCellMm] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!imageB64 || !(sizeMm > 0)) return;
    let alive = true;
    const h = window.setTimeout(() => {
      api
        .imageInk(imageB64, sizeMm)
        .then((r) => {
          if (!alive) return;
          setPng(r.png_b64);
          setCellMm(r.cell_mm);
          setError("");
        })
        .catch((e) => alive && setError(e instanceof Error ? e.message : String(e)));
    }, 400);
    return () => {
      alive = false;
      window.clearTimeout(h);
    };
  }, [imageB64, sizeMm]);
  if (error) return <div className="status-err small">{error}</div>;
  if (!png) return null;
  return (
    <figure className="ink-preview">
      <img src={"data:image/png;base64," + png} alt="" />
      <figcaption className="muted small">
        {t("Così verrà in rilievo (nero = in rilievo, quadratini da {{c}} mm). Se i dettagli si perdono, fai il logo più grande.", {
          c: cellMm.toLocaleString(undefined, { maximumFractionDigits: 2 }),
        })}
      </figcaption>
    </figure>
  );
}
