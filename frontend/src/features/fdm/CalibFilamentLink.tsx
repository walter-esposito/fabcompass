// Dopo «Salva questo valore» (2026-12-13, richiesta dell'utente): di che
// filamento si tratta? Marca, tipo e colore, scelti fra le bobine del
// Magazzino; se la bobina non c'è si aggiunge da qui. Così il Magazzino sa
// quali bobine sono calibrate e su quale stampante.
import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type FilamentSpool } from "../../api/client";
import { readinessChanged } from "../../components/Readiness";

type Choice = { vendor: string; material: string; color: string; color_name: string };

const memKey = (machine: string, preset: string) => `fabcompass.calib.filamento.${machine}|${preset}`;
const norm = (s: string | null | undefined) => (s ?? "").trim().replace(/\s+/g, " ").toLowerCase();

function remembered(machine: string, preset: string): Choice | null {
  try {
    const v = JSON.parse(localStorage.getItem(memKey(machine, preset)) ?? "null");
    return v && v.vendor && v.material ? v : null;
  } catch {
    return null;
  }
}

function spoolLabel(s: FilamentSpool) {
  return s.name || [s.vendor, s.material].filter(Boolean).join(" ");
}

export default function CalibFilamentLink({
  machineId,
  preset,
  test,
  material,
  onLinked,
}: {
  machineId: string;
  preset: string;
  test: string;
  material: string;
  onLinked?: () => void;
}) {
  const { t } = useTranslation();
  const [spools, setSpools] = useState<FilamentSpool[]>([]);
  const mem = useMemo(() => remembered(machineId, preset), [machineId, preset]);
  const [vendor, setVendor] = useState(mem?.vendor ?? "");
  const [type, setType] = useState(mem?.material ?? material);
  const [color, setColor] = useState(mem?.color ?? "");
  const [colorName, setColorName] = useState(mem?.color_name ?? "");
  const [newColor, setNewColor] = useState(false);
  const [addSpool, setAddSpool] = useState(true);
  const [done, setDone] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(!mem);

  useEffect(() => {
    api
      .spools(false)
      .then((r) => setSpools(r.spools.filter((s) => !s.archived)))
      .catch(() => setSpools([]));
  }, []);

  const vendors = useMemo(
    () => [...new Map(spools.filter((s) => s.vendor).map((s) => [norm(s.vendor), s.vendor as string])).values()],
    [spools],
  );
  const types = useMemo(() => {
    const own = spools.filter((s) => !vendor || norm(s.vendor) === norm(vendor)).map((s) => s.material);
    return [...new Map([material, ...own].filter(Boolean).map((m) => [norm(m), m])).values()];
  }, [spools, vendor, material]);
  const sameKind = spools.filter((s) => norm(s.vendor) === norm(vendor) && norm(s.material) === norm(type));
  const match = sameKind.find((s) => (s.color ?? "").toLowerCase() === color.toLowerCase());
  const needsSpool = !!vendor.trim() && !!type.trim() && !match;

  async function link(ch: Choice, createSpool: boolean) {
    setErr("");
    setBusy(true);
    try {
      if (createSpool) {
        await api.spoolAdd({
          name: [ch.vendor, ch.material, ch.color_name].filter(Boolean).join(" "),
          vendor: ch.vendor,
          material: ch.material,
          color: ch.color || null,
          initial_g: 1000,
          remaining_g: 1000,
        });
      }
      await api.calibLink({
        machine_id: machineId,
        test,
        vendor: ch.vendor,
        material: ch.material,
        color: ch.color || undefined,
        color_name: ch.color_name || undefined,
        filament_preset: preset || undefined,
      });
      localStorage.setItem(memKey(machineId, preset), JSON.stringify(ch));
      setDone([ch.vendor, ch.material, ch.color_name].filter(Boolean).join(" "));
      setEditing(false);
      readinessChanged();
      onLinked?.();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  // dalla seconda prova in poi: stesso filamento della volta prima, un clic
  useEffect(() => {
    if (mem && !done) void link(mem, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!editing && (done || mem)) {
    return (
      <div className="calib-fil is-linked">
        <span className="status-ok">
          ✓ {t("Legato al filamento «{{f}}»: nel Magazzino le sue bobine risultano calibrate su questa stampante.", { f: done || [mem?.vendor, mem?.material, mem?.color_name].filter(Boolean).join(" ") })}
        </span>{" "}
        <button type="button" className="btn btn-ghost btn-small" onClick={() => setEditing(true)}>
          {t("È un altro filamento")}
        </button>
        {err && <div className="status-err">{err}</div>}
      </div>
    );
  }

  return (
    <div className="calib-fil">
      <h4>{t("Di che filamento si tratta?")}</h4>
      <p className="muted small">
        {t("Così nel Magazzino vedi quali bobine sono già calibrate. Il colore non cambia i valori: stessa marca e stesso tipo valgono per tutti i colori, ma FabCompass si ricorda su quale l'hai provata.")}
      </p>
      {spools.length > 0 && (
        <div className="calib-fil-spools">
          {spools.slice(0, 12).map((s) => (
            <button
              key={s.id}
              type="button"
              className={match?.id === s.id ? "calib-fil-spool is-on" : "calib-fil-spool"}
              disabled={!s.vendor}
              title={s.vendor ? "" : t("Questa bobina non ha la marca: aggiungila nel Magazzino.")}
              onClick={() => {
                setVendor(s.vendor ?? "");
                setType(s.material);
                setColor(s.color ?? "");
                setColorName("");
                setNewColor(false);
              }}
            >
              <span className="calib-fil-dot" style={{ background: s.color ?? "transparent" }} />
              {spoolLabel(s)}
            </button>
          ))}
        </div>
      )}
      <div className="calib-fil-grid">
        <label>
          {t("Marca")}
          <input list="calib-fil-vendors" value={vendor} onChange={(e) => setVendor(e.target.value)} placeholder={t("es. Sunlu, eSun, Bambu")} />
          <datalist id="calib-fil-vendors">
            {vendors.map((v) => (
              <option key={v} value={v} />
            ))}
          </datalist>
        </label>
        <label>
          {t("Tipo")}
          <input list="calib-fil-types" value={type} onChange={(e) => setType(e.target.value)} placeholder={t("es. PLA, PLA+, PLA Silk, PETG")} />
          <datalist id="calib-fil-types">
            {types.map((v) => (
              <option key={v} value={v} />
            ))}
          </datalist>
        </label>
        <div className="calib-fil-colors">
          <span>{t("Colore")}</span>
          <div className="calib-fil-spools">
            {sameKind.map((s) => (
              <button
                key={s.id}
                type="button"
                className={!newColor && (s.color ?? "").toLowerCase() === color.toLowerCase() ? "calib-fil-spool is-on" : "calib-fil-spool"}
                onClick={() => {
                  setColor(s.color ?? "");
                  setNewColor(false);
                }}
              >
                <span className="calib-fil-dot" style={{ background: s.color ?? "transparent" }} />
                {spoolLabel(s)}
              </button>
            ))}
            <button
              type="button"
              className={newColor || (sameKind.length === 0) ? "calib-fil-spool is-on" : "calib-fil-spool"}
              onClick={() => {
                setNewColor(true);
                if (!color) setColor("#ffffff");
              }}
            >
              {t("Un altro colore")}
            </button>
          </div>
          {(newColor || sameKind.length === 0) && (
            <div className="calib-fil-newcolor">
              <input type="color" value={color || "#ffffff"} onChange={(e) => setColor(e.target.value)} aria-label={t("Colore")} />
              <input value={colorName} onChange={(e) => setColorName(e.target.value)} placeholder={t("nome del colore, es. rosso")} />
            </div>
          )}
        </div>
      </div>
      {needsSpool && (
        <label className="calib-check">
          <input type="checkbox" checked={addSpool} onChange={(e) => setAddSpool(e.target.checked)} />
          {t("Questa bobina non è nel Magazzino: aggiungila (1 kg, poi correggi i grammi nel Magazzino)")}
        </label>
      )}
      <div className="conn-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || !vendor.trim() || !type.trim()}
          onClick={() =>
            void link({ vendor: vendor.trim(), material: type.trim(), color, color_name: colorName.trim() }, needsSpool && addSpool)
          }
        >
          {t("Lega al filamento")}
        </button>
        <button type="button" className="btn btn-ghost" onClick={() => setEditing(false)} hidden={!mem && !done}>
          {t("Annulla")}
        </button>
      </div>
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}
