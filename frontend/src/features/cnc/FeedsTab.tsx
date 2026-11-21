import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type CncFeedMaterial, type CncFeeds } from "../../api/client";
import type { MachineProfile } from "../../types";
import { Step } from "../../components/Guided";

// Velocita' e avanzamenti (2026-11-21, engine services/cnc/feeds.py):
// giri x taglienti x carico per dente, profondita' per passata e passo
// laterale prudenti, con la spiegazione del calcolo.

const DIAMETERS = [0.8, 1, 1.5, 2, 3, 3.175, 4, 6, 6.35, 8];

export default function FeedsTab({
  machines,
  machineId,
  setMachineId,
}: {
  machines: MachineProfile[];
  machineId: string;
  setMachineId: (id: string) => void;
}) {
  const { t } = useTranslation();
  const [materials, setMaterials] = useState<CncFeedMaterial[]>([]);
  const [material, setMaterial] = useState("compensato");
  const [toolType, setToolType] = useState<"endmill" | "vbit">("endmill");
  const [dia, setDia] = useState(3.175);
  const [flutes, setFlutes] = useState(2);
  const [res, setRes] = useState<CncFeeds | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api.cncFeedMaterials().then((r) => setMaterials(r.materials)).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!machineId) return;
    api
      .cncFeeds(machineId, material, dia, flutes, toolType)
      .then((r) => {
        setRes(r);
        setError("");
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [machineId, material, dia, flutes, toolType]);

  return (
    <div className="grid2">
      <div>
        <p className="muted">
          {t("Quanto deve girare la fresa e quanto veloce deve andare? Scegli macchina, materiale e fresa: il calcolo usa valori prudenti per le CNC da hobby.")}
        </p>
        <Step n={1} title={t("Macchina e materiale")}>
          <label>
            {t("CNC")}
            <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
              {machines.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("Materiale")}
            <select value={material} onChange={(e) => setMaterial(e.target.value)}>
              {materials.map((m) => (
                <option key={m.id} value={m.id}>
                  {t(m.name)}
                </option>
              ))}
            </select>
          </label>
        </Step>
        <Step n={2} title={t("Fresa")}>
          <label>
            {t("Tipo")}
            <div className="seg">
              <button type="button" className={toolType === "endmill" ? "active" : ""} onClick={() => setToolType("endmill")}>
                {t("Fresa piatta")}
              </button>
              <button type="button" className={toolType === "vbit" ? "active" : ""} onClick={() => setToolType("vbit")}>
                {t("Fresa a V")}
              </button>
            </div>
          </label>
          <label>
            {t("Diametro (mm)")}
            <select value={String(dia)} onChange={(e) => setDia(Number(e.target.value))}>
              {DIAMETERS.map((d) => (
                <option key={d} value={d}>
                  {String(d).replace(".", ",")} mm
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("Taglienti")}
            <div className="seg">
              {[1, 2, 3, 4].map((n) => (
                <button key={n} type="button" className={flutes === n ? "active" : ""} onClick={() => setFlutes(n)}>
                  {n}
                </button>
              ))}
            </div>
          </label>
          <div className="muted small">{t("I taglienti sono le spirali della fresa: le frese da legno ne hanno di solito 1 o 2.")}</div>
        </Step>
      </div>
      <div className="panel">
        <h3>{t("Valori consigliati")}</h3>
        {error && <div className="status-err">{error}</div>}
        {res && (
          <>
            <table className="cnc-feeds">
              <tbody>
                <tr>
                  <td>{t("Giri del mandrino")}</td>
                  <td>
                    <strong>{res.rpm}</strong> {t("giri/min")}
                  </td>
                </tr>
                <tr>
                  <td>{t("Avanzamento")}</td>
                  <td>
                    <strong>{res.feed}</strong> mm/min
                  </td>
                </tr>
                <tr>
                  <td>{t("Discesa")}</td>
                  <td>
                    <strong>{res.plunge}</strong> mm/min
                  </td>
                </tr>
                <tr>
                  <td>{t("Profondità per passata")}</td>
                  <td>
                    <strong>{String(res.stepdown).replace(".", ",")}</strong> mm
                  </td>
                </tr>
                <tr>
                  <td>{t("Passo laterale nelle tasche")}</td>
                  <td>
                    <strong>{String(res.stepover).replace(".", ",")}</strong> mm
                  </td>
                </tr>
              </tbody>
            </table>
            <div className="muted small">{t(res.why)}</div>
            {res.note && <div className="hint-warn">{t(res.note)}</div>}
            <div className="muted small">
              {t("Come capire se va bene: trucioli piccoli e asciutti = giusto; polvere fine o legno bruciato = la fresa gira troppo veloce per quanto avanza (alza l'avanzamento o abbassa i giri); fischi e vibrazioni = passate troppo profonde.")}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
