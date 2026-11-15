import { useTranslation } from "react-i18next";

// "Come va sul piatto" dei generatori (QR 3D, Biglietto, Portachiavi):
// - lato con scritte/QR in alto (normale) oppure SUL PIATTO: il pezzo
//   viene capovolto e la faccia da leggere prende la superficie del piatto
//   (liscia o goffrata), migliore da scansionare. Serve a 2 colori, con
//   scritte/QR a filo (engine: face_down).
// - copie: lo stesso pezzo ripetuto sul piatto (engine: copies).

const COPIES = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20];

export default function PlateOptions({
  faceDown,
  onFaceDown,
  copies,
  onCopies,
}: {
  faceDown: boolean;
  onFaceDown: (v: boolean) => void;
  copies: number;
  onCopies: (v: number) => void;
}) {
  const { t } = useTranslation();
  return (
    <>
      <div className="guided-row">
        <label>
          {t("Lato da leggere")}
          <div className="seg">
            <button type="button" className={!faceDown ? "active" : ""} onClick={() => onFaceDown(false)}>
              {t("In alto")}
            </button>
            <button type="button" className={faceDown ? "active" : ""} onClick={() => onFaceDown(true)}>
              {t("Sul piatto (più liscio)")}
            </button>
          </div>
        </label>
        <label>
          {t("Copie sul piatto")}
          <select value={copies} onChange={(e) => onCopies(Number(e.target.value))}>
            {COPIES.map((c) => (
              <option key={c} value={c}>
                {c === 1 ? t("1 pezzo") : t("{{n}} pezzi", { n: c })}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="muted small">
        {faceDown
          ? t("Il pezzo viene stampato capovolto: la faccia con scritte e QR nasce sul piatto e ne prende la superficie (liscia su un piatto liscio, opaca su un piatto ruvido). Così il QR si legge meglio. Funziona a 2 colori, con le scritte a filo; nell'anteprima lo vedi dritto.")
          : t("Le scritte e il QR sono gli ultimi strati in alto.")}
        {copies > 1 && " " + t("Le copie vengono disposte da sole sul piatto; se non ci stanno tutte te lo dico quando prepari la stampa.")}
      </div>
    </>
  );
}
