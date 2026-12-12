import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import GrblSetup from "../../components/GrblSetup";
import ReadinessPanel from "../../components/Readiness";
import type { MachineProfile } from "../../types";

// Scheda «Collega il laser» (2026-12-12): la prima volta con un laser a
// diodo via USB. Porta, impostazioni lette dalla macchina con le correzioni
// ($32 modalità laser, $30 potenza massima, area, velocità), poi fuoco e
// prova del materiale. Engine: services/cnc/grbl_setup.py.

export default function ConnectPanel() {
  const { t } = useTranslation();
  const [machines, setMachines] = useState<MachineProfile[]>([]);
  const [mine, setMine] = useState<string[]>([]);
  const [machineId, setMachineId] = useState("");

  useEffect(() => {
    Promise.all([api.machines(), api.myMachines().catch(() => ({ ids: [] as string[] }))])
      .then(([ms, my]) => {
        const usb = ms.filter((m) => m.process === "laser" && m.gcode_dialect === "grbl_laser");
        setMachines(usb);
        setMine(my.ids);
        setMachineId((cur) => cur || usb.find((m) => my.ids.includes(m.id))?.id || "");
      })
      .catch(() => setMachines([]));
  }, []);

  const sorted = useMemo(
    () => [...machines].sort((a, b) => Number(mine.includes(b.id)) - Number(mine.includes(a.id)) || a.name.localeCompare(b.name)),
    [machines, mine],
  );
  const m = machines.find((x) => x.id === machineId);
  const driver = m ? String((m.connection as { driver?: string }).driver ?? "") : "";

  return (
    <div className="guided">
      <div className="panel guided-step">
        <h3>
          <span className="guided-n">1</span> {t("Quale laser hai?")}
        </h3>
        <div className="guided-help">
          {t(
            "Qui ci sono i laser a diodo che si collegano con il cavo USB (Grbl): Ortur, Atomstack, Sculpfun, Creality Falcon, Longer, Mecpow e gli altri. Per xTool D1 e D1 Pro il collegamento è in Wi‑Fi, nel passo «Prima di avviare il lavoro»; per i galvo come il B4 c'è la scheda «Cristallo».",
          )}
        </div>
        <label>
          {t("Laser")}
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            <option value="">{t("Scegli…")}</option>
            {sorted.map((x) => (
              <option key={x.id} value={x.id}>
                {x.name}
                {mine.includes(x.id) ? ` — ${t("la tua")}` : ""}
              </option>
            ))}
          </select>
        </label>
        {driver && <div className="muted small">{t("Driver del cavo USB: {{d}}.", { d: driver })}</div>}
      </div>

      {machineId && (
        <>
          <div className="panel guided-step">
            <h3>
              <span className="guided-n">2</span> {t("Collegalo e controlla le impostazioni")}
            </h3>
            <GrblSetup machineId={machineId} />
          </div>
          <div className="panel guided-step">
            <h3>
              <span className="guided-n">3</span> {t("Prima del primo lavoro")}
            </h3>
            <ol className="small">
              <li>
                {t("Occhiali per la lunghezza d'onda del tuo laser (i diodi blu sono 445–455 nm), aria che porta via il fumo, niente di infiammabile vicino.")}
              </li>
              <li>
                <Link to="/laser?tab=fuoco">{t("Metti a fuoco il laser")}</Link>
                {" — "}
                {t("con la prova a rampa, se non sei sicuro.")}
              </li>
              <li>
                <Link to="/laser?tab=prova">{t("Fai la prova del materiale")}</Link>
                {" — "}
                {t("una griglia di potenze e velocità su un ritaglio: scegli la casella migliore.")}
              </li>
              <li>{t("Poi il primo lavoro vero: prova del riquadro con il laser al minimo, e resta vicino alla macchina.")}</li>
              <li>{t("Alla fine segna «Com'è andata?»: ti serve per la volta dopo.")}</li>
            </ol>
            <ReadinessPanel machineId={machineId} />
          </div>
        </>
      )}
    </div>
  );
}
