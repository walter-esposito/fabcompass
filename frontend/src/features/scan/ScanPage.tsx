import { useCallback, useEffect, useRef, useState } from "react";
import { ask } from "../../ask";
import { Link, useNavigate } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { api, type Scan } from "../../api/client";
import OptionalModelGate from "../../components/OptionalModelGate";
import StlPreview from "../fdm/StlPreview";
import { openInPrintTab } from "../mobile/PrintTab";
import { download, share } from "../../saveFile";
import "./scan.css";

// «Copia un oggetto» (2026-12-26): foglio da stampare, video dal telefono,
// ricostruzione sul PC, pezzo 3D da stampare. La stessa pagina sul PC e sul
// telefono (`phone`): cambia solo dove porta «Stampa».

const STEPS: [NonNullable<Scan["step"]>, string][] = [
  ["frames", "Scelgo le immagini più nitide"],
  ["points", "Cerco i particolari in ogni immagine"],
  ["cameras", "Capisco da dove hai ripreso"],
  ["dense", "Misuro la superficie"],
  ["surface", "Unisco i punti"],
  ["solid", "Chiudo il pezzo e faccio la base"],
];
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const num = (s: string) => Number(s.replace(",", "."));

async function toB64(f: Blob): Promise<string> {
  const url = await new Promise<string>((ok, no) => {
    const r = new FileReader();
    r.onload = () => ok(String(r.result));
    r.onerror = () => no(r.error);
    r.readAsDataURL(f);
  });
  return url.slice(url.indexOf(",") + 1);
}

// I due giri e l'inquadratura, in un disegno solo
function HowTo() {
  const { t } = useTranslation();
  return (
    <svg className="scan-how" viewBox="0 0 320 150" role="img" aria-label={t("Un giro basso e uno dall'alto, con l'oggetto fermo al centro del foglio")}>
      <path d="M70,118L250,118L290,142L30,142Z" fill="#e8eaee" />
      {[[80, 126], [104, 135], [226, 124], [246, 136], [130, 138], [200, 137], [62, 137], [262, 129]].map(([x, y], i) => (
        <path key={i} d={`M${x},${y}l9,-3l5,5l-8,3z`} fill={i % 2 ? "#777" : "#222"} />
      ))}
      <path d="M143,126V92Q143,84 150,82V66Q150,56 160,56T170,66V82Q177,84 177,92V126Z" fill="var(--fdm)" />
      <ellipse cx="160" cy="100" rx="128" ry="26" fill="none" stroke="var(--accent)" strokeWidth="2.5" strokeDasharray="7 6" />
      <ellipse cx="160" cy="38" rx="78" ry="15" fill="none" stroke="var(--info)" strokeWidth="2.5" strokeDasharray="7 6" />
      {([[34, 98, "var(--accent)", 0, "1"], [240, 34, "var(--info)", 35, "2"]] as const).map(([x, y, c, r, n]) => (
        <g key={n} transform={`translate(${x} ${y}) rotate(${r})`}>
          <rect x="-9" y="-16" width="18" height="32" rx="4" fill="var(--panel)" stroke={c} strokeWidth="2.5" />
          <text y="5" textAnchor="middle" fontSize="14" fontWeight="800" fill={c}>
            {n}
          </text>
        </g>
      ))}
    </svg>
  );
}

// Sul telefono il foglio passa dal menu di condivisione: lì ci sono Stampa e
// Salva immagine. I file si preparano prima, perché il menu si apre solo se
// parte subito dal tocco.
function PhoneSheet({ size, lang }: { size: string; lang: string }) {
  const { t } = useTranslation();
  const [files, setFiles] = useState<{ pdf: File; png: File } | null>(null);
  const [err, setErr] = useState("");
  const [view, setView] = useState("");
  useEffect(() => {
    let on = true;
    Promise.all([api.scanSheetFile(size, lang, "pdf"), api.scanSheetFile(size, lang, "png")])
      .then(([pdf, png]) => on && setFiles({ pdf, png }))
      .catch((e) => on && setErr(msg(e)));
    return () => {
      on = false;
    };
  }, [size, lang]);
  useEffect(() => () => void (view && URL.revokeObjectURL(view)), [view]);
  return (
    <>
      <div className="scan-row">
        <button type="button" className="btn btn-secondary" disabled={!files} onClick={() => files && void share(files.pdf)}>
          {t("Stampa o invia il foglio")}
        </button>
        <button type="button" className="btn btn-secondary" disabled={!files} onClick={() => files && void share(files.png)}>
          {t("Salva l'immagine")}
        </button>
      </div>
      {err && <div className="error" role="alert">{t(err)}</div>}
      <details onToggle={(e) => e.currentTarget.open && files && !view && setView(URL.createObjectURL(files.png))}>
        <summary>{t("Il menu non si apre?")}</summary>
        <p>{t("Tieni premuto sull'immagine qui sotto e scegli «Salva in Foto».")}</p>
        {view && <img className="scan-sheet" src={view} alt={t("Il foglio da stampare")} />}
      </details>
    </>
  );
}

function NewScan({ phone, onAdded }: { phone: boolean; onAdded: (s: Scan) => void }) {
  const { t, i18n } = useTranslation();
  const [ruler, setRuler] = useState("100");
  const [name, setName] = useState("");
  const [quality, setQuality] = useState("veloce");
  const [sent, setSent] = useState<number | null>(null);
  const [err, setErr] = useState("");
  const abort = useRef<(() => void) | null>(null);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      abort.current?.();
    };
  }, []);
  const r = num(ruler);
  const badRuler = !(r >= 80 && r <= 120);
  const lang = i18n.language?.startsWith("it") ? "it" : "en";

  async function upload(f: File) {
    setErr("");
    if (!/^video\//.test(f.type) && !/\.(mp4|mov|m4v|webm|mkv|3gp|avi)$/i.test(f.name)) {
      setErr(t("Serve un video: MP4 o MOV vanno bene."));
      return;
    }
    // qualche telefono dà nomi senza estensione
    const file = /\.\w{2,4}$/.test(f.name) ? f : new File([f], `${f.name || "video"}.${f.type.includes("quicktime") ? "mov" : "mp4"}`, { type: f.type });
    setSent(0);
    const up = api.scanUpload(
      file,
      { name: name.trim(), ruler_mm: r, quality },
      (k) => alive.current && setSent(k),
    );
    abort.current = up.abort;
    try {
      const s = await up.done;
      if (!alive.current) return;
      setName("");
      onAdded(s);
    } catch (e) {
      if (alive.current && msg(e) !== "abort") setErr(t(msg(e)));
    } finally {
      abort.current = null;
      if (alive.current) setSent(null);
    }
  }

  if (sent !== null)
    return (
      <section className="panel scan-new">
        <h2>{t("Carico il video…")}</h2>
        <div className="scan-bar" role="progressbar" aria-valuenow={Math.round(sent * 100)} aria-valuemin={0} aria-valuemax={100}>
          <span style={{ width: `${sent * 100}%` }} />
        </div>
        <p>
          <strong>{Math.round(sent * 100)}%</strong> · {t("Tieni aperta questa pagina e lo schermo acceso fino alla fine del caricamento.")}
        </p>
        <button type="button" className="btn btn-secondary" onClick={() => abort.current?.()}>
          {t("Annulla")}
        </button>
      </section>
    );
  return (
    <section className="panel scan-new">
      <ol className="scan-steps">
        <li>
          <h2>{t("Stampa il foglio e mettici sopra l'oggetto")}</h2>
          {phone ? (
            <PhoneSheet size="a4" lang={lang} />
          ) : (
            <a className="btn btn-secondary" href={api.scanSheetUrl("a4", lang)} target="_blank" rel="noreferrer">
              {t("Apri il foglio da stampare")}
            </a>
          )}
          <p>{t("Stampalo al 100%, su carta non lucida: dà al pezzo le misure vere.")}</p>
          <details>
            <summary>{t("Non puoi stampare?")}</summary>
            <p>{t("Usa un giornale aperto. Alla fine ti chiederò quanto è alto l'oggetto.")}</p>
          </details>
        </li>
        <li>
          <h2>{t("Giraci intorno con il telefono")}</h2>
          <HowTo />
          <ul className="scan-tips">
            <li>{t("Due giri lenti: uno basso, quasi all'altezza dell'oggetto, e uno dall'alto. Un minuto in tutto.")}</li>
            <li>{t("Ti muovi tu: l'oggetto e il foglio restano fermi.")}</li>
            <li>{t("Tanta luce, niente flash. L'oggetto sempre intero nell'inquadratura.")}</li>
          </ul>
          <details>
            <summary>{t("È liscio o lucido?")}</summary>
            <p>{t("Lucido: opacizzalo con talco o spray per scansioni. Tutto di un colore: fai dei puntini con un pennarello lavabile o attacca pezzetti di nastro colorato.")}</p>
          </details>
          <Link to="/accademia?lesson=fdm-31">{t("Guarda come si fa (slide animate)")}</Link>
        </li>
        <li>
          <h2>{t("Carica il video")}</h2>
          {err && <div className="error" role="alert">{err}</div>}
          <label className={badRuler ? "btn btn-primary scan-upload scan-off" : "btn btn-primary scan-upload"}>
            {t("Riprendi o scegli il video")}
            <input
              type="file"
              accept="video/*,.mov,.mp4,.m4v"
              disabled={badRuler}
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = "";
                if (f) void upload(f);
              }}
            />
          </label>
          <details className="scan-more">
            <summary>{t("Altre scelte (facoltative)")}</summary>
            <div className="scan-row">
              <label className="scan-field scan-name">
                {t("Nome")}
                <input value={name} maxLength={60} placeholder={t("Oggetto copiato")} onChange={(e) => setName(e.target.value)} />
              </label>
              <div className="scan-field">
                {t("Precisione")}
                <div className="scan-pick">
                  {(
                    [
                      ["veloce", t("Veloce")],
                      ["preciso", t("Preciso")],
                    ] as const
                  ).map(([k, l]) => (
                    <button key={k} type="button" className={quality === k ? "scan-chip on" : "scan-chip"} aria-pressed={quality === k} onClick={() => setQuality(k)}>
                      {l}
                    </button>
                  ))}
                </div>
              </div>
              <label className="scan-field">
                {t("La riga del foglio misura")}
                <span>
                  <input inputMode="decimal" value={ruler} onChange={(e) => setRuler(e.target.value)} aria-invalid={badRuler} /> mm
                </span>
              </label>
            </div>
            {badRuler && <p className="status-err">{t("Deve essere circa 100 mm: ristampa il foglio al 100%.")}</p>}
            {phone ? (
              <details>
                <summary>{t("Oggetto più grande di 15 cm? Usa il foglio A3")}</summary>
                <PhoneSheet size="a3" lang={lang} />
              </details>
            ) : (
              <p>
                {t("Oggetto più grande di 15 cm?")}{" "}
                <a href={api.scanSheetUrl("a3", lang)} target="_blank" rel="noreferrer">
                  {t("Usa il foglio A3")}
                </a>
              </p>
            )}
          </details>
          <p className="muted small">{t("Il video resta sul tuo PC e si cancella da solo quando il pezzo è pronto.")}</p>
        </li>
      </ol>
    </section>
  );
}

function Result({ s, phone, onChange }: { s: Scan; phone: boolean; onChange: (s: Scan) => void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const [b64, setB64] = useState("");
  const [h, setH] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const size = s.size_mm;
  const key = size?.join("x");
  useEffect(() => {
    let on = true;
    setErr("");
    api
      .scanStl(s.id, s.name)
      .then(async (f) => {
        const x = await toB64(f);
        if (!on) return;
        setFile(f);
        setB64(x);
      })
      .catch((e) => on && setErr(msg(e)));
    return () => {
      on = false;
    };
  }, [s.id, s.name, key]);

  const v = num(h);
  async function resize() {
    setBusy(true);
    setErr("");
    try {
      onChange(await api.scanSize(s.id, v));
      setH("");
    } catch (e) {
      setErr(t(msg(e)));
    } finally {
      setBusy(false);
    }
  }
  function print() {
    if (!file) return;
    if (phone) {
      openInPrintTab(file);
      navigate("/m/stampa");
    } else navigate("/fdm", { state: { incoming: { file } } });
  }
  function save() {
    if (!file) return;
    if (phone) void share(file);
    else download(file);
  }
  const mm = (x: number) => x.toLocaleString(undefined, { maximumFractionDigits: 1 });
  return (
    <div className="scan-result">
      {b64 ? <StlPreview stlB64={b64} zUp height={phone ? "300px" : "420px"} /> : !err && <p className="muted">{t("Apro il pezzo…")}</p>}
      {size && (
        <p className="scan-size">
          <strong>{size.map(mm).join(" × ")} mm</strong> <span className="muted">{t("larghezza × profondità × altezza")}</span>
        </p>
      )}
      {!s.real && <div className="scan-warn">{t("Manca una cosa: quanto è alto l'oggetto? Misuralo e scrivilo qui sotto (il foglio stampato nel video non si è visto).")}</div>}
      {s.warnings.map((w) => (
        <div className="scan-warn" key={w.text}>
          {t(w.text, w.values)}
        </div>
      ))}
      <form
        className="scan-row"
        onSubmit={(e) => {
          e.preventDefault();
          void resize();
        }}
      >
        <label className="scan-field">
          {s.real ? t("Correggi l'altezza, se col calibro è diversa") : t("Altezza vera")}
          <span>
            <input inputMode="decimal" value={h} placeholder={size ? mm(size[2]) : ""} onChange={(e) => setH(e.target.value)} /> mm
          </span>
        </label>
        <button type="submit" className="btn btn-secondary" disabled={busy || !(v >= 3 && v <= 2000)}>
          {t("Applica")}
        </button>
      </form>
      {err && <div className="error" role="alert">{err}</div>}
      <div className="scan-row">
        <button type="button" className="btn btn-primary" disabled={!file || !s.real} onClick={print}>
          {t("Stampalo in 3D")}
        </button>
        {!phone && (
          <>
            <button type="button" className="btn btn-secondary" disabled={!s.real} onClick={() => navigate(`/cnc?tab=idee&idea=oggetto&scan=${s.id}`)}>
              {t("Scolpiscilo con la CNC")}
            </button>
            <button type="button" className="btn btn-secondary" disabled={!s.real} onClick={() => navigate(`/laser?tab=idee&idea=oggetto&scan=${s.id}`)}>
              {t("Taglialo a fette con il laser")}
            </button>
          </>
        )}
        <button type="button" className="btn btn-secondary" disabled={!file} onClick={save}>
          {phone ? t("Salva o invia l'STL") : t("Scarica STL")}
        </button>
      </div>
      {phone && <p className="muted small">{t("Lo vuoi in legno, con la CNC o il laser? Apri questo oggetto dal PC.")}</p>}
    </div>
  );
}

function ScanCard({ s, open, phone, onToggle, onChange, onGone }: { s: Scan; open: boolean; phone: boolean; onToggle: () => void; onChange: (s: Scan) => void; onGone: () => void }) {
  const { t } = useTranslation();
  const [err, setErr] = useState("");
  const [bad, setBad] = useState(false);
  const step = STEPS.findIndex(([k]) => k === s.step);
  const live = s.state === "running" || s.state === "waiting";
  async function remove() {
    if (!(await ask(live ? t("Fermo e cancello «{{n}}»?", { n: s.name }) : t("Cancello «{{n}}»?", { n: s.name })))) return;
    try {
      await api.scanDelete(s.id);
      onGone();
    } catch (e) {
      setErr(t(msg(e)));
    }
  }
  async function retry() {
    try {
      onChange(await api.scanRetry(s.id));
    } catch (e) {
      setErr(t(msg(e)));
    }
  }
  return (
    <article className="panel scan-card" id={`scan-${s.id}`}>
      <div className="scan-head">
        {s.photo && !bad ? <img src={api.scanPhotoUrl(s.id)} alt="" onError={() => setBad(true)} /> : <span className="scan-noimg" aria-hidden="true" />}
        <div>
          <h3>{s.name}</h3>
          {s.state === "waiting" && <p className="muted">{t("In attesa: ne preparo una alla volta.")}</p>}
          {s.state === "running" && (
            <>
              <p>
                {t(STEPS[Math.max(0, step)][1])}… <span className="muted">{t("passo {{a}} di {{b}}", { a: Math.max(0, step) + 1, b: STEPS.length })}</span>
              </p>
              <div className="scan-bar" role="progressbar" aria-valuenow={Math.round(s.progress * 100)} aria-valuemin={0} aria-valuemax={100}>
                <span style={{ width: `${s.progress * 100}%` }} />
              </div>
              <p className="muted small">{t("Puoi chiudere la pagina: il PC continua da solo. Di solito 10-20 minuti.")}</p>
            </>
          )}
          {s.state === "done" && s.size_mm && <p className="status-ok">{t("Pronto")}</p>}
          {s.state === "error" && <p className="status-err">{t(s.error ?? "")}</p>}
        </div>
      </div>
      {open && s.state === "done" && <Result s={s} phone={phone} onChange={onChange} />}
      {err && <div className="error" role="alert">{err}</div>}
      <div className="scan-row scan-actions">
        {s.state === "done" && (
          <button type="button" className={open ? "btn btn-secondary" : "btn btn-primary"} aria-expanded={open} onClick={onToggle}>
            {open ? t("Chiudi") : t("Apri il pezzo")}
          </button>
        )}
        {s.can_retry && (
          <button type="button" className="btn btn-secondary" onClick={() => void retry()}>
            {t("Riprova")}
          </button>
        )}
        <button type="button" className="btn btn-ghost" onClick={() => void remove()}>
          {live ? t("Ferma e cancella") : t("Cancella")}
        </button>
      </div>
    </article>
  );
}

export default function ScanPage({ phone = false }: { phone?: boolean }) {
  const { t } = useTranslation();
  const [ready, setReady] = useState<boolean | null>(null);
  const [scans, setScans] = useState<Scan[] | null>(null);
  const [open, setOpen] = useState("");
  const [err, setErr] = useState("");
  const alive = useRef(true);
  const refresh = useCallback(async () => {
    try {
      const r = await api.scanList();
      if (!alive.current) return;
      setScans(r.scans);
      setErr("");
    } catch (e) {
      if (alive.current) setErr(msg(e));
    }
  }, []);
  useEffect(() => {
    alive.current = true;
    void refresh();
    return () => {
      alive.current = false;
    };
  }, [refresh]);
  const busy = !!scans?.some((s) => s.state === "running" || s.state === "waiting");
  useEffect(() => {
    if (!busy) return;
    const id = window.setInterval(() => void refresh(), 2500);
    return () => window.clearInterval(id);
  }, [busy, refresh]);
  const swap = (n: Scan) => setScans((l) => (l ?? []).map((x) => (x.id === n.id ? n : x)));

  const body = (
    <>
      {err && <div className="error" role="alert">{t(err)}</div>}
      <OptionalModelGate
        id="scan3d"
        onReady={setReady}
        title={t("Prima volta: servono due programmi gratuiti")}
        text={(mb) => t("COLMAP e OpenMVS, {{mb}} MB, si scaricano una volta sola e lavorano sul tuo PC: video e foto non escono di casa.", { mb })}
      />
      {(scans ?? []).filter((s) => s.state === "running" || s.state === "waiting").map(card)}
      {ready && (
        <NewScan
          phone={phone}
          onAdded={(s) => {
            setScans((l) => [s, ...(l ?? [])]);
            window.scrollTo({ top: 0, behavior: "smooth" });
          }}
        />
      )}
      {(scans ?? []).some((s) => s.state === "done" || s.state === "error") && <h2>{t("I tuoi oggetti")}</h2>}
      {(scans ?? []).filter((s) => s.state === "done" || s.state === "error").map(card)}
    </>
  );
  function card(s: Scan) {
    return (
      <ScanCard
        key={s.id}
        s={s}
        phone={phone}
        open={open === s.id}
        onToggle={() => setOpen((o) => (o === s.id ? "" : s.id))}
        onChange={swap}
        onGone={() => setScans((l) => (l ?? []).filter((x) => x.id !== s.id))}
      />
    );
  }
  const sub = t("Riprendi un oggetto con il telefono: FabCompass ne fa un pezzo 3D da stampare, scolpire o tagliare a fette.");
  if (phone)
    return (
      <div className="scan">
        <h1>{t("Copia un oggetto")}</h1>
        <p className="muted">{sub}</p>
        {body}
      </div>
    );
  return (
    <section className="page scan">
      <div className="page-head">
        <div>
          <p className="overline">{t("PRODUZIONE")}</p>
          <h1>{t("Copia un oggetto")}</h1>
          <p className="sub">{sub}</p>
        </div>
      </div>
      <p className="muted">
        {t("Più comodo dal telefono: riprendi e carichi dalla stessa pagina.")} <Link to="/server">{t("Collega il telefono")}</Link>
      </p>
      {body}
    </section>
  );
}
