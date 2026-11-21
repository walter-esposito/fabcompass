import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type SplitCheck, type SplitResult } from "../../api/client";

// Modello piu' grande del piatto (2026-11-21): compare solo quando serve.
// OrcaForge lo divide in pezzi che ci stanno, con i fori per i perni di
// allineamento; ogni pezzo si stampa con il flusso normale.

function b64File(b64: string, name: string): File {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new File([bytes], name, { type: "model/stl" });
}

export default function SplitModel({
  file,
  machineId,
  onPick,
}: {
  file: File | null;
  machineId: string;
  onPick: (f: File) => void;
}) {
  const { t } = useTranslation();
  const [check, setCheck] = useState<SplitCheck | null>(null);
  const [res, setRes] = useState<SplitResult | null>(null);
  const [picked, setPicked] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  // file prodotti qui: sceglierne uno non deve far sparire l'elenco
  const ours = useRef(new Set<File>());

  useEffect(() => {
    if (!file || !machineId || ours.current.has(file)) return;
    setRes(null);
    setCheck(null);
    setErr("");
    if (!/\.(stl|obj|ply)$/i.test(file.name)) return;
    api
      .fdmSplitCheck(file, machineId)
      .then(setCheck)
      .catch(() => setCheck(null));
  }, [file, machineId]);

  async function doSplit() {
    if (!file) return;
    setBusy(true);
    setErr("");
    try {
      setRes(await api.fdmSplit(file, machineId));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  function pick(b64: string, name: string) {
    const f = b64File(b64, name);
    ours.current.add(f);
    setPicked(name);
    onPick(f);
  }

  if (!res && (!check || check.fits !== false)) return null;
  return (
    <div className="split-box">
      {!res && check && (
        <>
          <strong>{t("Il modello è più grande del piatto")}</strong>
          <p className="small">
            {t("Misura {{x}} × {{y}} × {{z}} mm, il piatto {{bx}} × {{by}} × {{bz}} mm. Lo divido in {{n}} pezzi che ci stanno, con i fori per i perni che li tengono allineati quando li incolli.", {
              x: check.size?.[0],
              y: check.size?.[1],
              z: check.size?.[2],
              bx: check.bed?.[0],
              by: check.bed?.[1],
              bz: check.bed?.[2],
              n: check.parts,
            })}
          </p>
          <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void doSplit()}>
            {busy ? t("Divido il modello…") : t("Dividi in {{n}} pezzi", { n: check.parts })}
          </button>
        </>
      )}
      {res && (
        <>
          <strong>{t("Modello diviso in {{n}} pezzi", { n: res.parts.length })}</strong>
          <p className="small muted">
            {t("Stampa un pezzo alla volta: scegli il pezzo, poi continua con i passi. Alla fine stampa i perni, infilali nei fori e incolla i pezzi.")}
          </p>
          <ul className="split-list">
            {res.parts.map((p) => (
              <li key={p.filename} className={picked === p.filename ? "is-on" : ""}>
                <span>
                  <strong>{p.name}</strong>
                  <span className="muted small"> · {p.size.join(" × ")} mm</span>
                </span>
                <button type="button" className="btn btn-ghost" onClick={() => pick(p.stl_b64, p.filename)}>
                  {picked === p.filename ? `✓ ${t("Scelto")}` : t("Stampa questo")}
                </button>
              </li>
            ))}
            {res.pins_stl_b64 && (
              <li className={picked === res.pins_filename ? "is-on" : ""}>
                <span>
                  <strong>{t("Perni di allineamento")}</strong>
                  <span className="muted small"> · {t("{{n}} perni da 5 mm (+1 di scorta)", { n: res.pins })}</span>
                </span>
                <button type="button" className="btn btn-ghost" onClick={() => pick(res.pins_stl_b64!, res.pins_filename)}>
                  {picked === res.pins_filename ? `✓ ${t("Scelto")}` : t("Stampa questo")}
                </button>
              </li>
            )}
          </ul>
          {res.notes.map((n) => (
            <div key={n} className="muted small">{t(n)}</div>
          ))}
        </>
      )}
      {err && <div className="status-err">{err}</div>}
    </div>
  );
}
