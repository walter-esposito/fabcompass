import { useEffect, useMemo, useRef, useState } from "react";
import { ask } from "../ask";
import { useTranslation } from "react-i18next";
import { api, type LocalMapsState, type MapRegion } from "../api/client";

// Mappe di una nazione sul PC (facoltative, 2026-12-13): edifici, strade e
// acqua arrivano dai server di OpenStreetMap (Overpass), che a volte sono
// occupati o bloccano. Chi vuole scarica una volta la sua nazione (o una
// regione, per le nazioni grandi) da Geofabrik e non dipende più da loro.

export default function LocalMapsPanel() {
  const { t, i18n } = useTranslation();
  const [st, setSt] = useState<LocalMapsState | null>(null);
  const [regions, setRegions] = useState<MapRegion[] | null>(null);
  const [country, setCountry] = useState("");
  const [region, setRegion] = useState("");
  const [size, setSize] = useState<{ mb: number; disk_mb: number; problem: string } | null>(null);
  const [err, setErr] = useState("");
  const [open, setOpen] = useState(false);
  const timer = useRef<number | null>(null);

  async function refresh() {
    try {
      const s = await api.localMaps();
      setSt(s);
      if (s.job.running) timer.current = window.setTimeout(() => void refresh(), 1000);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => {
    void refresh();
    return () => {
      if (timer.current) window.clearTimeout(timer.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!open || regions) return;
    api
      .localMapRegions()
      .then((r) => {
        setRegions(r.regions);
      })
      .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, [open, regions]);

  const names = useMemo(() => {
    let dn: Intl.DisplayNames | null = null;
    try {
      dn = new Intl.DisplayNames([i18n.language || "it"], { type: "region" });
    } catch {
      dn = null;
    }
    return (r: MapRegion) => (r.iso && dn ? dn.of(r.iso) ?? r.name : r.name);
  }, [i18n.language]);

  const countries = useMemo(() => {
    if (!regions) return [];
    const continents = new Set(regions.filter((r) => !r.parent).map((r) => r.id));
    return regions
      .filter((r) => r.parent && continents.has(r.parent))
      .sort((a, b) => names(a).localeCompare(names(b)));
  }, [regions, names]);
  const subs = useMemo(
    () => (regions ?? []).filter((r) => r.parent === country).sort((a, b) => a.name.localeCompare(b.name)),
    [regions, country],
  );
  const target = region || country;

  useEffect(() => {
    setSize(null);
    if (!target) return;
    let alive = true;
    api
      .localMapSize(target)
      .then((r) => alive && setSize(r))
      .catch(() => alive && setSize(null));
    return () => {
      alive = false;
    };
  }, [target]);

  async function download() {
    setErr("");
    try {
      setSt(await api.localMapDownload(target));
      timer.current = window.setTimeout(() => void refresh(), 800);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  async function remove(id: string, mb: number) {
    if (!(await ask(t("Tolgo questa mappa? Libera {{mb}} MB; potrai riscaricarla quando vuoi.", { mb })))) return;
    try {
      setSt(await api.localMapRemove(id));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    }
  }

  const job = st?.job;
  const installed = st?.installed ?? [];
  const phase =
    job?.phase === "download"
      ? t("Scarico la mappa…")
      : t("Preparo la mappa: tengo solo edifici, strade, acqua e nomi dei luoghi…");

  return (
    <details className="local-maps" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        {t("Mappa della nazione sul PC (facoltativa)")}
        {installed.length > 0 && (
          <span className="muted small"> · {installed.map((m) => m.name).join(", ")}</span>
        )}
      </summary>
      <p className="small">
        {t(
          "Edifici, strade e acqua arrivano dai server di OpenStreetMap, che a volte sono occupati o non rispondono. Se vuoi, scarica una volta la mappa della tua nazione (per le nazioni grandi, della tua regione): da lì in poi li prendo dal tuo PC. Le quote del terreno arrivano ancora da internet, ma restano salvate dopo il primo uso.",
        )}
      </p>
      {installed.length > 0 && (
        <ul className="local-maps-list">
          {installed.map((m) => (
            <li key={m.id}>
              <b>{m.name}</b>{" "}
              <span className="muted small">
                {t("{{b}} edifici, {{s}} strade, {{p}} luoghi · {{mb}} MB · del {{d}}", {
                  b: (m.counts.edifici ?? 0).toLocaleString(),
                  s: (m.counts.strade ?? 0).toLocaleString(),
                  p: (m.counts.luoghi ?? 0).toLocaleString(),
                  mb: m.mb,
                  d: m.date,
                })}
              </span>{" "}
              <button type="button" className="link-btn" onClick={() => void remove(m.id, m.mb)}>
                {t("Togli")}
              </button>
            </li>
          ))}
        </ul>
      )}
      {job?.running ? (
        <>
          <div className="optional-model-bar">
            <div style={{ width: Math.round(job.pct) + "%" }} />
          </div>
          <div className="muted small">
            {phase} {Math.round(job.pct)}%
          </div>
        </>
      ) : (
        open && (
          <div className="local-maps-pick">
            {!regions && !err && <div className="muted small">{t("Carico l'elenco delle nazioni…")}</div>}
            {regions && (
              <>
                <label className="field">
                  <span>{t("Nazione")}</span>
                  <select
                    value={country}
                    onChange={(e) => {
                      setCountry(e.target.value);
                      setRegion("");
                    }}
                  >
                    <option value="">{t("Scegli…")}</option>
                    {countries.map((c) => (
                      <option key={c.id} value={c.id}>
                        {names(c)}
                      </option>
                    ))}
                  </select>
                </label>
                {subs.length > 0 && (
                  <label className="field">
                    <span>{t("Regione")}</span>
                    <select value={region} onChange={(e) => setRegion(e.target.value)}>
                      <option value="">{t("Tutta la nazione")}</option>
                      {subs.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.name}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {target && size !== null && (
                  size.problem ? (
                    <div className="status-warn small">{size.problem}</div>
                  ) : (
                    <>
                      <button type="button" className="btn btn-primary" onClick={() => void download()}>
                        {t("Scarica la mappa ({{mb}} MB)", { mb: Math.max(1, Math.round(size.mb)) })}
                      </button>
                      <div className="muted small">
                        {t("Sul PC occuperà circa {{disk}} MB. Prepararla richiede qualche minuto (circa 5 per 400 MB) e parecchia memoria: meglio non fare altri lavori pesanti nel frattempo.", { disk: Math.max(1, size.disk_mb) })}
                      </div>
                    </>
                  )
                )}
                <div className="muted small">
                  {t("Mappe da Geofabrik, dati © OpenStreetMap e collaboratori (licenza ODbL). Il file scaricato si cancella dopo la preparazione: sul PC resta la mappa pronta da usare.")}
                </div>
              </>
            )}
          </div>
        )
      )}
      {(job?.error || err) && <div className="status-err small">{job?.error || err}</div>}
    </details>
  );
}
