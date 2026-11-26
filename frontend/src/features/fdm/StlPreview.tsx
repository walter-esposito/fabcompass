import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";

// Anteprima 3D della STL generata (generatori FDM: QR 3D, Biglietto,
// Portachiavi, Texture). La STL arriva come base64 dall'engine (stl_b64):
// la si decodifica in ArrayBuffer e la si parse con STLLoader senza
// salvare file su disco.
//
// three.js "puro" (niente @react-three/fiber): la scena si crea tutta
// dentro l'effetto e si smonta in cleanup - StrictMode-safe (il doppio
// mount setup -> cleanup -> setup la ricrea da zero) e l'effetto si
// riesegue a ogni cambio di stlB64 (una nuova anteprima sostituisce la
// precedente, con dispose completo).
//
// Multi-pezzo (prop opzionale parts): anteprima a 2 colori FDM (mode
// rilievo) - ogni pezzo (base + features) diventa un Mesh proprio con
// materiale proprio (color = colorHex del pezzo, double side).
// Centratura e auto-fit camera usano la bounding box COMBINATA di tutti i
// pezzi, cosi' la posizione relativa base/features resta invariata
// (l'engine restituisce le due STL nello stesso sistema di coordinate).
//
// Contenitore ad altezza FISSA in px (prop height, default 420px): stessa
// ancora di .viewer-wrap in ToolpathViewer - three.js scrive
// canvas.style.height in px ad ogni resize (updateStyle=true); senza un
// ancoraggio in px la misura crescerebbe a ogni ciclo (loop di feedback).
//
// Auto-fit camera come ToolpathViewer: bounding sphere, distanza =
// raggio / tan(FOV/2) * 1.3 (min 30), target = centro della sfera.

const FOV = 45;
const VIEW_DIR = new THREE.Vector3(1, 1, 1).normalize();
const BG = "#1c222c";   // non troppo scuro: i filamenti neri devono vedersi
const MESH_COLOR = 0xcdd3da;

// Un pezzo della anteprima multi-pezzo: STL in base64 + colore mesh (hex).
export interface StlPart {
  stlB64: string;
  colorHex: string;
}

// Ritocchi cliccati sul modello (2026-11-26, oggetto 3D da foto): punti e
// raggi in mm, nelle coordinate della STL (prima di centratura e zUp).
export type Vec3 = [number, number, number];
export interface StlMark {
  p: Vec3;
  r: number;
  color: string;
}

// base64 -> ArrayBuffer (stl_b64 e' base64 standard: atob basta).
function base64ToArrayBuffer(b64: string): ArrayBuffer {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes.buffer;
}

// STL base64 -> BufferGeometry: null se la STL e' non valida o vuota.
function parseStl(b64: string): THREE.BufferGeometry | null {
  let g: THREE.BufferGeometry | null = null;
  try {
    const r: unknown = new STLLoader().parse(base64ToArrayBuffer(b64));
    g = r instanceof THREE.Mesh ? r.geometry : (r as THREE.BufferGeometry);
  } catch {
    g = null;
  }
  const pos = g?.getAttribute("position");
  return g && pos && pos.count > 0 ? g : null;
}

export default function StlPreview({
  stlB64,
  parts,
  height = "420px",
  zUp = false,
  onPick,
  marks,
  keepView = false,
}: {
  stlB64: string;
  parts?: StlPart[];
  height?: string;
  // Z del modello verso l'alto (pezzi stampati in piedi, es. litofanie):
  // senza, la Z punta verso chi guarda (pezzi piatti come portachiavi).
  zUp?: boolean;
  // clic (non trascinamento) sul pezzo: il punto toccato, in mm della STL
  onPick?: (p: Vec3) => void;
  // sfere semitrasparenti (ritocchi in attesa dell'anteprima nuova)
  marks?: StlMark[];
  // a ogni anteprima nuova la vista resta dov'era (per ritoccare)
  keepView?: boolean;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const pickRef = useRef(onPick);
  pickRef.current = onPick;
  const viewRef = useRef<{ pos: THREE.Vector3; target: THREE.Vector3 } | null>(null);
  // scena corrente, per aggiornare le sfere senza ricostruire tutto
  const sceneRef = useRef<{ group: THREE.Group; toView: (p: Vec3) => THREE.Vector3; request: () => void } | null>(null);
  const [sceneGen, setSceneGen] = useState(0);

  // Identificativo stabile del contenuto multi-pezzo (lunghezza + ultima
  // porzione + colore per pezzo): l'effetto si riesegue solo quando il
  // contenuto cambia davvero, senza mettere le stringhe base64 intere
  // nell'array dei deps.
  const partsKey = useMemo(
    () =>
      parts
        ? parts.map((p) => `${p.stlB64.length}:${p.stlB64.slice(-24)}:${p.colorHex}`).join("|")
        : "",
    [parts],
  );

  useEffect(() => {
    const container = containerRef.current;
    // Niente STL e niente parts: nessun contesto WebGL (lo stato vuoto e'
    // gestito dal genitore, che monta questo componente solo con la
    // preview pronta).
    if (!container) return;

    // --- Pezzi: il multi-pezzo esplicito (anteprima a 2 colori) ha
    // precedenza sulla singola STL; senza parts e' la singola STL grigia
    // di prima (comportamento invariato).
    const spec: { b64: string; color: string | number }[] =
      parts && parts.length > 0
        ? parts.map((p) => ({ b64: p.stlB64, color: p.colorHex }))
        : stlB64
          ? [{ b64: stlB64, color: MESH_COLOR }]
          : [];
    if (spec.length === 0) return;

    // --- Geometria: decode + parse di una geometria per pezzo. Una STL
    // non valida o vuota si salta; se non resta nulla, niente scena (il
    // genitore mostra comunque dimensioni e download).
    const geometries: THREE.BufferGeometry[] = [];
    for (const s of spec) {
      const g = parseStl(s.b64);
      if (g && zUp) g.rotateX(-Math.PI / 2);
      if (g) geometries.push(g);
    }
    if (geometries.length === 0) return;

    // --- Centratura sulla bounding box: i modelli generati hanno origine
    // arbitraria; col centro a 0 l'auto-fit e la rotazione orbitano
    // attorno al pezzo. STL singola: propria bounding box (comportamento
    // invariato). Multi-pezzo: bounding box COMBINATA di tutti i pezzi,
    // per mantenere la posizione relativa base/features.
    let sphere: THREE.Sphere;
    // spostamento applicato (dopo lo zUp): per passare da mm della STL alla
    // scena e ritorno (clic e sfere dei ritocchi)
    const shift = new THREE.Vector3();
    if (geometries.length === 1) {
      const g = geometries[0];
      g.computeBoundingBox();
      if (g.boundingBox) {
        const center = new THREE.Vector3();
        g.boundingBox.getCenter(center);
        shift.copy(center);
        g.translate(-center.x, -center.y, -center.z);
        g.computeBoundingSphere();
      }
      sphere = g.boundingSphere ?? new THREE.Sphere(new THREE.Vector3(), 10);
    } else {
      const box = new THREE.Box3();
      for (const g of geometries) {
        g.computeBoundingBox();
        if (g.boundingBox) box.union(g.boundingBox);
      }
      const center = new THREE.Vector3();
      box.getCenter(center);
      shift.copy(center);
      for (const g of geometries) g.translate(-center.x, -center.y, -center.z);
      // Bounding sphere combinata: centro a 0 (pezzi centrati sul centro
      // combinato), raggio = meta' della diagonale della box combinata.
      const size = box.getSize(new THREE.Vector3());
      sphere = new THREE.Sphere(new THREE.Vector3(), size.length() / 2);
    }

    // --- Scena: un Mesh per pezzo, ciascuno col materiale proprio + luci. ---
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(BG);

    const materials: THREE.MeshStandardMaterial[] = [];
    const meshes: THREE.Mesh[] = [];
    for (let i = 0; i < geometries.length; i++) {
      const material = new THREE.MeshStandardMaterial({
        color: spec[i].color,
        side: THREE.DoubleSide,
        roughness: 0.55,
        metalness: 0.15,
        // Pezzi dopo il primo (scritte) un filo "davanti": con le scritte
        // a filo la faccia sopra coincide con la base e sfarfallerebbe.
        ...(i > 0 ? { polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 } : {}),
      });
      materials.push(material);
      const mesh = new THREE.Mesh(geometries[i], material);
      meshes.push(mesh);
      scene.add(mesh);
    }
    const X = new THREE.Vector3(1, 0, 0);
    const toView = (p: Vec3) => {
      const v = new THREE.Vector3(p[0], p[1], p[2]);
      if (zUp) v.applyAxisAngle(X, -Math.PI / 2);
      return v.sub(shift);
    };
    const fromView = (v: THREE.Vector3): Vec3 => {
      const w = v.clone().add(shift);
      if (zUp) w.applyAxisAngle(X, Math.PI / 2);
      return [w.x, w.y, w.z];
    };
    const marksGroup = new THREE.Group();
    scene.add(marksGroup);

    const ambient = new THREE.AmbientLight(0xffffff, 0.9);
    const dir = new THREE.DirectionalLight(0xffffff, 1.6);
    dir.position.set(1, 1.4, 1);
    scene.add(ambient, dir);

    // --- Camera: auto-fit sulla bounding sphere (stessa formula di
    // ToolpathViewer: distanza = r / tan(FOV/2) * 1.3, min 30). Nel caso
    // multi-pezzo r e' quello della sfera combinata di tutti i pezzi. ---
    const width = container.clientWidth || 1;
    const viewHeight = container.clientHeight || 1;
    const dist = Math.max(
      (sphere.radius / Math.tan(THREE.MathUtils.degToRad(FOV) / 2)) * 1.3,
      30,
    );
    const camera = new THREE.PerspectiveCamera(
      FOV,
      width / viewHeight,
      Math.max(0.01, dist / 100),
      dist * 20 + sphere.radius * 4,
    );
    camera.position.copy(sphere.center).addScaledVector(VIEW_DIR, dist);
    const saved = keepView ? viewRef.current : null;
    if (saved) camera.position.copy(saved.pos);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    // dpr [1, 2]: devicePixelRatio clampato tra 1 e 2.
    renderer.setPixelRatio(Math.min(Math.max(window.devicePixelRatio || 1, 1), 2));
    renderer.setSize(width, viewHeight);
    container.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    // Damping ON: dopo il rilascio si ridisegna finche controls.update() per far
    // convergere l'inerzia.
    controls.enableDamping = true;
    controls.dampingFactor = 0.1;
    controls.target.copy(saved ? saved.target : sphere.center);
    controls.update();

    // clic sul pezzo (senza trascinare: trascinare gira la vista)
    let down: { x: number; y: number } | null = null;
    const onDown = (e: PointerEvent) => {
      down = e.button === 0 ? { x: e.clientX, y: e.clientY } : null;
    };
    const onUp = (e: PointerEvent) => {
      const d = down;
      down = null;
      if (!d || !pickRef.current || Math.hypot(e.clientX - d.x, e.clientY - d.y) > 5) return;
      const rect = renderer.domElement.getBoundingClientRect();
      const ndc = new THREE.Vector2(
        ((e.clientX - rect.left) / rect.width) * 2 - 1,
        -((e.clientY - rect.top) / rect.height) * 2 + 1,
      );
      const ray = new THREE.Raycaster();
      ray.setFromCamera(ndc, camera);
      const hit = ray.intersectObjects(meshes, false)[0];
      if (hit) pickRef.current(fromView(hit.point));
    };

    // Resize del contenitore: riproiezione camera + resize renderer.
    // L'altezza fissa in px (come .viewer-wrap) impedisce il loop di
    // feedback di crescita.
    // Disegno solo quando serve (2026-11-20): prima un loop a 60 fps anche
    // da fermo, che teneva occupato il PC (e rallentava lo slicer sui PC
    // senza scheda grafica). Si ridisegna quando la vista cambia; con
    // l'inerzia si continua finche' controls.update() dice che si muove.
    let raf = 0;
    const frame = () => {
      raf = 0;
      const moving = controls.update();
      renderer.render(scene, camera);
      if (moving) request();
    };
    const request = () => {
      if (!raf) raf = requestAnimationFrame(frame);
    };
    controls.addEventListener("change", request);

    const onResize = () => {
      const w = container.clientWidth;
      const h = container.clientHeight;
      if (!w || !h) return;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
      request();
    };
    const ro = new ResizeObserver(onResize);
    ro.observe(container);
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);
    sceneRef.current = { group: marksGroup, toView, request };
    setSceneGen((n) => n + 1);
    request();

    // Cleanup (unmount, cambio di stlB64/parts, doppio passo StrictMode):
    // si libera tutto cio' che e' stato creato qui.
    return () => {
      viewRef.current = { pos: camera.position.clone(), target: controls.target.clone() };
      sceneRef.current = null;
      renderer.domElement.removeEventListener("pointerdown", onDown);
      renderer.domElement.removeEventListener("pointerup", onUp);
      for (const o of marksGroup.children) {
        const m = o as THREE.Mesh;
        m.geometry.dispose();
        (m.material as THREE.Material).dispose();
      }
      cancelAnimationFrame(raf);
      controls.removeEventListener("change", request);
      ro.disconnect();
      controls.dispose();
      for (const g of geometries) g.dispose();
      for (const m of materials) m.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      scene.clear();
    };
    // keepView si legge solo quando la scena nasce
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stlB64, partsKey, zUp]);

  // sfere dei ritocchi: si rifanno senza toccare pezzi e vista
  const marksKey = (marks ?? []).map((m) => `${m.p.map((v) => v.toFixed(2)).join(",")}:${m.r.toFixed(2)}:${m.color}`).join("|");
  useEffect(() => {
    const s = sceneRef.current;
    if (!s) return;
    for (const o of [...s.group.children]) {
      const m = o as THREE.Mesh;
      m.geometry.dispose();
      (m.material as THREE.Material).dispose();
      s.group.remove(m);
    }
    for (const mk of marks ?? []) {
      const mesh = new THREE.Mesh(
        new THREE.SphereGeometry(mk.r, 24, 16),
        new THREE.MeshStandardMaterial({ color: mk.color, transparent: true, opacity: 0.5, depthWrite: false }),
      );
      mesh.position.copy(s.toView(mk.p));
      s.group.add(mesh);
    }
    s.request();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [marksKey, sceneGen]);

  return (
    <div
      ref={containerRef}
      className={"stl-preview" + (onPick ? " stl-preview-pick" : "")}
      style={{ height }}
    />
  );
}