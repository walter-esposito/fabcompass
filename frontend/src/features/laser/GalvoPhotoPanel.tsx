import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type GalvoPhotoInfo, type GalvoPhotoPreview, type MetalWork } from "../../api/client";
import MetalSend from "./MetalSend";

// Foto incisa con un laser galvo a fibra, come il ComMarker B4 MOPA
// (2026-12-16, richiesta dell'utente: «nella fotoincisione non c'è il
// ComMarker 30 W MOPA»). I galvo non leggono il G-code: la foto diventa
// puntini su righe (engine services/laser/galvo_photo.py) e va al laser con
// l'invio diretto già usato per i colori sul metallo (MetalSend: verifica
// della lente, contorno con la luce rossa, conferme). Mai provato sul B4 vero.

const MAX_MB = 15;

export default function GalvoPhotoPanel() {
  const { t } = useTranslation();
  const [info, setInfo] = useState<GalvoPhotoInfo | null>(null);
  const [machineId, setMachineId] = useState("");
  const [photo, setPhoto] = useState("");
  const [photoName, setPhotoName] = useState("");
  const [width, setWidth] = useState("50");
  const [material, setMaterial] = useState("inox");
  const [dither, setDither] = useState("puntini");
  const [detail, setDetail] = useState("normale");
  const [background, setBackground] = useState("tieni");
  const [contrast, setContrast] = useState("10");
  const [brightness, setBrightness] = useState("0");
  const [negative, setNegative] = useState(false);
  const [ov, setOv] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<GalvoPhotoPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api
      .galvoPhotoInfo()
      .then((r) => {
        setInfo(r);
        const ok = r.machines.find((m) => !m.why) ?? r.machines[0];
        setMachineId((cur) => cur || ok?.id || "");
      })
      .catch(() => setError(t("Il motore di calcolo non risponde: riavvia FabCompass e riprova.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const machine = info?.machines.find((m) => m.id === machineId);
  const mats = machine?.source ? info?.materials[machine.source] ?? [] : [];
  const mat = mats.find((m) => m.id === material);

  const overrides: Record<string, number> = {};
  for (const [k, v] of Object.entries(ov)) {
    const n = Number(v.replace(",", "."));
    if (v.trim() && Number.isFinite(n)) overrides[k] = n;
  }
  const work: MetalWork | null =
    photo && machine && !machine.why
      ? {
          machine_id: machine.id,
          what: "photo",
          image_b64: photo,
          width: Number(width.replace(",", ".")) || 50,
          material,
          dither,
          detail,
          background,
          contrast: Number(contrast) || 0,
          brightness: Number(brightness) || 0,
          negative,
          params: overrides,
        }
      : null;
  const key = JSON.stringify(work);

  // ogni modifica invalida l'anteprima; si rifà da sola dopo un attimo
  useEffect(() => {
    setPreview(null);
    if (!work) return;
    let cancelled = false;
    const h = window.setTimeout(async () => {
      setBusy(true);
      setError("");
      try {
        const r = await api.galvoPhotoPreview(work);
        if (!cancelled) setPreview(r);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (!cancelled) setBusy(false);
      }
    }, 500);
    return () => {
      cancelled = true;
      window.clearTimeout(h);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  function onFile(f: File | undefined) {
    if (!f) return;
    if (!/\.(png|jpe?g)$/i.test(f.name)) {
      setError(t("Carica un'immagine PNG o JPEG."));
      return;
    }
    if (f.size > MAX_MB * 1024 * 1024) {
      setError(t("L'immagine è troppo grande (massimo {{mb}} MB).", { mb: MAX_MB }));
      return;
    }
    const r = new FileReader();
    r.onload = () => {
      const url = String(r.result || "");
      setPhoto(url.slice(url.indexOf(",") + 1));
      setPhotoName(f.name);
      setError("");
    };
    r.readAsDataURL(f);
  }

  if (!info) return error ? <div className="status-err">{error}</div> : <div className="muted">{t("Carico…")}</div>;

  return (
    <div className="guided">
      <div className="panel guided-step">
        <h3>
          <span className="guided-n">1</span> {t("Laser e foto")}
        </h3>
        <p className="muted small">
          {t("I laser galvo muovono il raggio con due specchietti: non usano il G-code. FabCompass trasforma la foto in puntini e la manda al laser direttamente con il cavo USB, dopo la verifica della lente.")}
        </p>
        <label>
          {t("Laser")}
          <select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
            {info.machines.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
                {m.why ? " — " + t("non adatto") : ""}
              </option>
            ))}
          </select>
        </label>
        {machine?.why && <div className="status-warn">{t(machine.why)}</div>}
        <label>
          {t("Foto (PNG o JPEG)")}
          <input type="file" accept=".png,.jpg,.jpeg" onChange={(e) => onFile(e.target.files?.[0])} />
        </label>
        {photoName && <div className="muted small">{photoName}</div>}
      </div>

      {machine && !machine.why && (
        <div className="panel guided-step">
          <h3>
            <span className="guided-n">2</span> {t("Materiale e misura")}
          </h3>
          <div className="guided-row">
            <label>
              {t("Materiale")}
              <select value={material} onChange={(e) => setMaterial(e.target.value)}>
                {mats.map((m) => (
                  <option key={m.id} value={m.id}>
                    {t(m.label)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("Larghezza (mm)")}
              <input value={width} inputMode="decimal" onChange={(e) => setWidth(e.target.value)} />
            </label>
            <label>
              {t("Come rendere i grigi")}
              <select value={dither} onChange={(e) => setDither(e.target.value)}>
                <option value="puntini">{t("Puntini (consigliato)")}</option>
                <option value="retino">{t("Retino ordinato")}</option>
                <option value="soglia">{t("Bianco e nero")}</option>
              </select>
            </label>
            <label>
              {t("Dettaglio")}
              <select value={detail} onChange={(e) => setDetail(e.target.value)}>
                <option value="fine">{t("Fine (0,04 mm, foto piccole)")}</option>
                <option value="normale">{t("Normale (0,05 mm)")}</option>
                <option value="veloce">{t("Veloce (0,08 mm, foto grandi)")}</option>
              </select>
            </label>
            <label>
              {t("Sfondo")}
              <select value={background} onChange={(e) => setBackground(e.target.value)}>
                <option value="tieni">{t("Tienilo")}</option>
                <option value="ritaglia">{t("Toglilo (IA sul PC)")}</option>
              </select>
            </label>
          </div>
          <details>
            <summary>{t("Avanzate: contrasto e parametri del laser")}</summary>
            <div className="guided-row">
              <label>
                {t("Contrasto")}
                <input value={contrast} inputMode="numeric" onChange={(e) => setContrast(e.target.value)} />
              </label>
              <label>
                {t("Luminosità")}
                <input value={brightness} inputMode="numeric" onChange={(e) => setBrightness(e.target.value)} />
              </label>
              <label className="check">
                <input type="checkbox" checked={negative} onChange={(e) => setNegative(e.target.checked)} /> {t("Negativo")}
              </label>
            </div>
            <div className="guided-row">
              {(machine.source === "mopa" ? (["power", "speed", "freq", "pulse"] as const) : (["power", "speed", "freq"] as const)).map((k) => (
                <label key={k}>
                  {t(
                    {
                      power: "Potenza (%)",
                      speed: "Velocità (mm/s)",
                      freq: "Frequenza (kHz)",
                      pulse: "Durata dell'impulso (ns)",
                    }[k],
                  )}
                  <input
                    value={ov[k] ?? ""}
                    placeholder={mat ? String((mat as unknown as Record<string, number>)[k] ?? "") : ""}
                    inputMode="decimal"
                    onChange={(e) => setOv((cur) => ({ ...cur, [k]: e.target.value }))}
                  />
                </label>
              ))}
            </div>
            <div className="muted small">{t("Vuoto = valore di partenza del materiale.")}</div>
          </details>
        </div>
      )}

      {busy && <div className="muted">{t("Preparo i puntini…")}</div>}
      {error && <div className="status-err">{error}</div>}

      {preview && work && machine && (
        <>
          <div className="panel guided-step">
            <h3>
              <span className="guided-n">3</span> {t("Come verrà")}
            </h3>
            <img className="galvo-photo-preview" src={`data:image/png;base64,${preview.preview_png}`} alt={t("Anteprima")} />
            <div>
              {t("{{w}} × {{h}} mm · circa {{time}} di incisione", { w: preview.size[0], h: preview.size[1], time: preview.time })}
            </div>
            <div className="muted small">
              {t("Potenza {{p}}%, velocità {{s}} mm/s, frequenza {{f}} kHz", {
                p: preview.params.power,
                s: preview.params.speed,
                f: preview.params.freq,
              })}
              {preview.params.pulse ? ", " + t("impulso {{n}} ns", { n: preview.params.pulse }) : ""}
            </div>
            {preview.notes.map((n, i) => (
              <div key={i} className="muted small">
                {t(n)}
              </div>
            ))}
            <div className="status-warn">
              {t("I valori del materiale sono un punto di partenza, mai provati sul tuo laser: la prima volta incidi una foto piccola (20–30 mm) su un ritaglio e poi correggi potenza o velocità.")}
            </div>
          </div>
          <MetalSend
            machine={{
              id: machine.id,
              name: machine.name,
              galvo: true,
              direct: machine.direct,
              heads: machine.heads,
              can_color: machine.can_color,
              lens: machine.lens,
              lens_profile: machine.lens_profile,
            }}
            work={work}
            n={4}
            title={t("Incidi la foto")}
          />
        </>
      )}
    </div>
  );
}
