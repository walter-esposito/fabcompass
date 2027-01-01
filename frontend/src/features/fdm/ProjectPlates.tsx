import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, type ProjectPlate, type QueueItem } from "../../api/client";
import SupportsToggle from "../../components/SupportsToggle";
import StartSheet from "../queue/StartSheet";
import { QUEUE_CHANGED, errText, fmtMin, stateLabel, useOverview } from "../queue/overview";
import FilamentPicker, { materialOf } from "./FilamentPicker";
import { fits, projectStore, useProject, type ProjectRow } from "./projectStore";
import type { FdmMachine } from "./types";
import "./project.css";

// Progetto su più stampanti (2027-01-01): ogni piatto del file va alla
// stampante scelta; si preparano tutti insieme e si avviano uno a uno
// (il piatto libero lo conferma sempre l'utente, stampante per stampante).

export default function ProjectPlates({ onOpen }: { onOpen?: (jobId: string) => void }) {
  const { t } = useTranslation();
  const st = useProject();
  const { data, refresh } = useOverview(8000);
  const [machines, setMachines] = useState<FdmMachine[]>([]);
  const [tools, setTools] = useState<Record<string, number>>({});
  const asked = useRef(new Set<string>());
  const [start, setStart] = useState<{ machineId: string; item: QueueItem } | null>(null);
  const closeStart = useCallback(() => setStart(null), []);
  const [err, setErr] = useState("");
  // righe col filamento già proposto: preparare prima vorrebbe dire annullare
  // tutto appena arriva la proposta (vale come scelta cambiata)
  const [settled, setSettled] = useState<Record<string, string>>({});
  const rows = st?.rows ?? [];

  useEffect(() => {
    let alive = true;
    api
      .machines()
      .then((l) => alive && setMachines(l.filter((m) => m.process === "fdm") as FdmMachine[]))
      .catch((e) => alive && setErr(errText(e)));
    return () => {
      alive = false;
    };
  }, []);

  // quanti colori gestisce ogni stampante scelta (0 = non si sa)
  const chosen = [...new Set(rows.map((r) => r.machineId).filter(Boolean))].sort().join("|");
  useEffect(() => {
    for (const id of chosen.split("|").filter(Boolean)) {
      if (asked.current.has(id)) continue;
      asked.current.add(id);
      api
        .fdmMixing(id)
        .then((m) => setTools((cur) => ({ ...cur, [id]: m.tools })))
        .catch(() => asked.current.delete(id));
    }
  }, [chosen]);

  // stato dei lavori: spesso mentre si preparano, poi ogni tanto (una
  // stampa può partire dalla coda, dall'anteprima o dal telefono)
  const waiting = rows.some((r) => r.state === "draft");
  const watched = rows.some((r) => r.jobId);
  useEffect(() => {
    if (!watched) return;
    let stop = false;
    let id = 0;
    const loop = async () => {
      try {
        const jobs = await api.fdmJobs();
        if (stop) return;
        for (const r of projectStore.get()?.rows ?? []) {
          if (!r.jobId) continue;
          const j = jobs.find((x) => x.id === r.jobId);
          if (!j) projectStore.patch(r.id, { jobId: undefined, state: undefined, sent: undefined });
          else if (r.state === "draft" && j.status === "error") projectStore.patch(r.id, { state: "error", error: j.error ?? "" });
          else if (r.state === "draft" && (j.status === "ready" || j.status === "sent"))
            projectStore.patch(r.id, { state: "ready", sent: j.status === "sent", minutes: j.est_time_min, grams: (j.filament_g ?? []).reduce((a, b) => a + b, 0) });
          else if (r.state === "ready" && j.status === "sent" && !r.sent) projectStore.patch(r.id, { sent: true });
        }
      } catch {
        /* motore occupato: si riprova */
      }
      if (!stop) id = window.setTimeout(() => void loop(), waiting ? 2000 : 10000);
    };
    void loop();
    return () => {
      stop = true;
      window.clearTimeout(id);
    };
  }, [waiting, watched]);

  if (!st) return null;
  const { project } = st;
  const multi = project.plates.length > 1;
  const mine = new Set((data?.machines ?? []).filter((m) => m.process === "fdm").map((m) => m.id));
  const own = machines.filter((m) => mine.has(m.id));
  const others = machines.filter((m) => !mine.has(m.id));
  const queued = (jobId?: string) => !!jobId && Object.values(data?.queues ?? {}).some((q) => q.some((i) => i.job_id === jobId));

  const problem = (r: ProjectRow): string => {
    const p = project.plates.find((x) => x.id === r.plate);
    const m = machines.find((x) => x.id === r.machineId);
    if (!p || !r.machineId) return "";
    if (fits(p, m) === "no")
      return t("Non ci sta: il pezzo più grande è {{w}} × {{d}} mm, alto {{h}} mm. Scegli una stampante più grande.", {
        w: p.biggest_mm[0],
        d: p.biggest_mm[1],
        h: p.size_mm[2],
      });
    const max = tools[r.machineId] ?? 0;
    if (!r.oneColor && max > 0 && p.filaments.length > max)
      return t("Questo piatto ha {{n}} colori, questa stampante ne gestisce {{max}}: scegli «In un colore solo» o un'altra stampante.", { n: p.filaments.length, max });
    return "";
  };
  const todo = rows.filter((r) => r.machineId && !problem(r) && (!r.state || r.state === "error"));
  const ready = rows.filter((r) => r.state === "ready" && r.jobId);
  const toQueue = ready.filter((r) => !r.sent && !queued(r.jobId));
  const sending = rows.some((r) => r.state === "sending");
  const loading = todo.some((r) => settled[r.id] !== r.machineId);

  async function enqueue(list: ProjectRow[]): Promise<Record<string, QueueItem[]> | null> {
    setErr("");
    try {
      let q: Record<string, QueueItem[]> = {};
      for (const r of list) q = (await api.queueAdd(r.jobId!)).queues;
      window.dispatchEvent(new Event(QUEUE_CHANGED));
      await refresh();
      return q;
    } catch (e) {
      setErr(errText(e));
      return null;
    }
  }

  async function launch(r: ProjectRow) {
    const q = await enqueue([r]);
    const item = q?.[r.machineId]?.find((i) => i.job_id === r.jobId);
    if (item) setStart({ machineId: r.machineId, item });
  }

  const card = (p: ProjectPlate) => {
    const mineRows = rows.filter((r) => r.plate === p.id);
    const types = [...new Set(p.filaments.map((f) => f.type).filter(Boolean))];
    return (
      <li key={p.id} className="pp-plate">
        {p.png_b64 ? <img src={`data:image/png;base64,${p.png_b64}`} alt="" /> : <span className="pp-noimg">3D</span>}
        <div className="pp-body">
          <strong className="pp-name">
            {multi ? t("Piatto {{i}}", { i: p.id }) : project.name}
            {p.name && ` · ${p.name}`}
          </strong>
          <span className="muted small pp-objects">
            {p.objects
              .slice(0, 4)
              .map((o) => (o.count > 1 ? `${o.count} × ${o.name}` : o.name))
              .join(", ")}
            {p.objects.length > 4 && ` ${t("e altri {{n}}", { n: p.objects.length - 4 })}`}
          </span>
          <span className="pp-facts muted small">
            {p.size_mm.map((v) => Math.round(v)).join(" × ")} mm
            {p.filaments.map((f) => (
              <i key={f.n} className="pp-dot" style={{ background: f.color }} title={f.color} />
            ))}
            {types.join(" + ")}
          </span>
          {p.lost.length > 0 && (
            <span className="muted small">{t("Del progetto non si porta dietro: {{what}}.", { what: p.lost.map((x) => t(x)).join(", ") })}</span>
          )}
          {types.length > 1 && (
            <span className="hint-warn small">
              {t("Nel progetto questo piatto usa materiali diversi ({{m}}): qui si prepara tutto con un materiale solo, quello che scegli.", { m: types.join(", ") })}
            </span>
          )}
          {mineRows.map((r) => {
            const bad = problem(r);
            const live = data?.machines.find((m) => m.id === r.machineId);
            const mat = materialOf(r.filament);
            const connected = !!live && live.kind !== "none";
            const free = live?.status.state === "idle";
            return (
              <div key={r.id} className="pp-row">
                <div className="pp-pick">
                  <select
                    value={r.machineId}
                    aria-label={t("Stampante per il piatto {{i}}", { i: p.id })}
                    onChange={(e) => projectStore.choose(r.id, { machineId: e.target.value, filament: "" })}
                  >
                    <option value="">{t("Non stamparlo")}</option>
                    {own.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name}
                      </option>
                    ))}
                    {others.length > 0 && (
                      <optgroup label={t("Altre stampanti")}>
                        {others.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.name}
                          </option>
                        ))}
                      </optgroup>
                    )}
                  </select>
                  {live && <span className={free ? "pp-live is-free" : "pp-live"}>{stateLabel(live.status, "fdm", t)}</span>}
                  {mineRows.length > 1 && (
                    <button type="button" className="mat-link small" onClick={() => projectStore.remove(r.id)}>
                      {t("Togli")}
                    </button>
                  )}
                </div>
                {bad && <div className="hint-warn small">{bad}</div>}
                {r.machineId && p.filaments.length > 1 && (
                  <label className="pp-check small">
                    <input type="checkbox" checked={r.oneColor} onChange={(e) => projectStore.choose(r.id, { oneColor: e.target.checked })} />
                    <span>{t("In un colore solo (se la stampante non cambia filamento da sola)")}</span>
                  </label>
                )}
                {r.machineId && (
                  <details className="pp-more">
                    <summary>
                      {t("Filamento")}: <b>{r.filament || t("quello della stampante")}</b>
                    </summary>
                    <FilamentPicker keep key={r.machineId} machineId={r.machineId} value={r.filament} onChange={(f) => projectStore.choose(r.id, { filament: f })} onLoaded={() => setSettled((cur) => ({ ...cur, [r.id]: r.machineId }))} />
                  </details>
                )}
                {r.machineId && r.filament && types.length === 1 && mat !== materialOf(types[0]) && (
                  <div className="hint-warn small">{t("Nel progetto questo piatto è in {{m}}: controlla il filamento scelto.", { m: types[0] })}</div>
                )}
                {(r.state === "sending" || r.state === "draft") && (
                  <div className="muted small" role="status">
                    {t("Preparo la stampa…")}
                  </div>
                )}
                {r.state === "error" && <div className="status-err small">{r.error || t("La preparazione non è riuscita.")}</div>}
                {r.state === "ready" && (
                  <div className="pp-ready">
                    <span className="status-ok small">
                      {[t("Pronto"), fmtMin(r.minutes), r.grams ? `${Math.round(r.grams)} g` : ""].filter(Boolean).join(" · ")}
                    </span>
                    {r.sent && <span className="small">{t("Mandata alla stampante")} ✓</span>}
                    {connected && !r.sent && (
                      <button type="button" className="btn btn-primary" disabled={!free} title={free ? undefined : t("Stampante non libera")} onClick={() => void launch(r)}>
                        {t("Avvia")}
                      </button>
                    )}
                    {queued(r.jobId) ? (
                      <span className="muted small">{t("In coda")} ✓</span>
                    ) : (
                      connected &&
                      !r.sent && (
                        <button type="button" className="btn btn-secondary" onClick={() => void enqueue([r])}>
                          {t("Metti in coda")}
                        </button>
                      )
                    )}
                    {onOpen && (
                      <button type="button" className="btn btn-ghost" onClick={() => onOpen(r.jobId!)}>
                        {connected ? t("Anteprima") : t("Anteprima e file")}
                      </button>
                    )}
                  </div>
                )}
              </div>
            );
          })}
          <button type="button" className="mat-link small pp-add" onClick={() => mineRows.length && projectStore.copy(mineRows[mineRows.length - 1].id)}>
            + {t("Anche su un'altra stampante")}
          </button>
        </div>
      </li>
    );
  };

  return (
    <div className="pp">
      <div className="pp-head">
        <div>
          <strong className="pp-title">{project.name}</strong>
          <div className="muted small">
            {multi
              ? t("{{n}} piatti. Scegli dove stampare ognuno: possono andare su stampanti diverse, anche nello stesso momento.", { n: project.plates.length })
              : t("Scegli le stampanti: lo stesso pezzo parte su tutte.")}
          </div>
        </div>
        <button type="button" className="btn btn-ghost" onClick={() => projectStore.close()}>
          {t("Chiudi il progetto")}
        </button>
      </div>
      <ul className="pp-list">{project.plates.map(card)}</ul>
      <SupportsToggle value={st.supports} onChange={(v) => projectStore.supports(v, st.supportType)} showTree supportType={st.supportType} onSupportTypeChange={(v) => projectStore.supports(st.supports, v)} />
      <p className="muted small">{t("I pezzi si dispongono da soli sul piatto della stampante scelta, con le sue impostazioni. Quelle di stampa salvate nel progetto non si usano.")}</p>
      {err && <div className="status-err">{err}</div>}
      <div className="pp-actions">
        <button type="button" className={todo.length || !ready.length ? "btn btn-primary" : "btn btn-secondary"} disabled={!todo.length || sending || loading} onClick={() => void projectStore.prepare(todo.map((r) => r.id))}>
          {sending || waiting ? t("Preparo i piatti…") : loading ? t("Carico i filamenti…") : t("Prepara i piatti ({{n}})", { n: todo.length })}
        </button>
        {toQueue.length > 1 && (
          <button type="button" className="btn btn-secondary" onClick={() => void enqueue(toQueue)}>
            {t("Metti tutti in coda ({{n}})", { n: toQueue.length })}
          </button>
        )}
      </div>
      {start && (
        <StartSheet
          machineId={start.machineId}
          item={start.item}
          onClose={closeStart}
          onStarted={() => {
            const row = rows.find((r) => r.jobId === start.item.job_id);
            if (row) projectStore.patch(row.id, { sent: true });
            void refresh();
          }}
        />
      )}
    </div>
  );
}
