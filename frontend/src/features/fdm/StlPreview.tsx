import { useEffect, useRef } from "react";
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
// Contenitore ad altezza FISSA in px (prop height, default 420px): stessa
// ancora di .viewer-wrap in ToolpathViewer - three.js scrive
// canvas.style.height in px ad ogni resize (updateStyle=true); senza un
// ancoraggio in px la misura crescerebbe a ogni ciclo (loop di feedback).
//
// Auto-fit camera come ToolpathViewer: bounding sphere, distanza =
// raggio / tan(FOV/2) * 1.3 (min 30), target = centro della sfera.

const FOV = 45;
const VIEW_DIR = new THREE.Vector3(1, 1, 1).normalize();
const BG = "#0b0e13";
const MESH_COLOR = 0xcdd3da;

// base64 -> ArrayBuffer (stl_b64 e' base64 standard: atob basta).
function base64ToArrayBuffer(b64: string): ArrayBuffer {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes.buffer;
}

export default function StlPreview({
  stlB64,
  height = "420px",
}: {
  stlB64: string;
  height?: string;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    // STL assente: nessun contesto WebGL (lo stato vuoto e' gestito dal
    // genitore, che monta questo componente solo con la preview pronta).
    if (!container || !stlB64) return;

    // --- Geometria: decode + parse. STLLoader.parse restituisce una
    // BufferGeometry; nelle versioni piu' vecchie puo' restituire un Mesh,
    // in quel caso si prende .geometry. ---
    let parsed: THREE.BufferGeometry | null = null;
    try {
      const r: unknown = new STLLoader().parse(base64ToArrayBuffer(stlB64));
      parsed = r instanceof THREE.Mesh ? r.geometry : (r as THREE.BufferGeometry);
    } catch {
      parsed = null;
    }
    const geometry = parsed;
    const pos = geometry?.getAttribute("position");
    // STL non valida o vuota: niente scena (il genitore mostra comunque
    // dimensioni e download).
    if (!geometry || !pos || pos.count === 0) return;

    // Centratura sulla bounding box: i modelli generati hanno origine
    // arbitraria; col centro a 0 l'auto-fit e la rotazione orbitano
    // attorno al pezzo.
    geometry.computeBoundingBox();
    if (geometry.boundingBox) {
      const center = new THREE.Vector3();
      geometry.boundingBox.getCenter(center);
      geometry.translate(-center.x, -center.y, -center.z);
      geometry.computeBoundingSphere();
    }

    // --- Scena: mesh + luci. ---
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(BG);

    const material = new THREE.MeshStandardMaterial({
      color: MESH_COLOR,
      side: THREE.DoubleSide,
      roughness: 0.55,
      metalness: 0.15,
    });
    const mesh = new THREE.Mesh(geometry, material);
    scene.add(mesh);

    const ambient = new THREE.AmbientLight(0xffffff, 0.9);
    const dir = new THREE.DirectionalLight(0xffffff, 1.6);
    dir.position.set(1, 1.4, 1);
    scene.add(ambient, dir);

    // --- Camera: auto-fit sulla bounding sphere (stessa formula di
    // ToolpathViewer: distanza = r / tan(FOV/2) * 1.3, min 30). ---
    const width = container.clientWidth || 1;
    const viewHeight = container.clientHeight || 1;
    const sphere =
      geometry.boundingSphere ?? new THREE.Sphere(new THREE.Vector3(), 10);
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

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    // dpr [1, 2]: devicePixelRatio clampato tra 1 e 2.
    renderer.setPixelRatio(Math.min(Math.max(window.devicePixelRatio || 1, 1), 2));
    renderer.setSize(width, viewHeight);
    container.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    // Damping ON: serve il loop per-frame (controls.update()) per far
    // convergere l'inerzia.
    controls.enableDamping = true;
    controls.dampingFactor = 0.1;
    controls.target.copy(sphere.center);
    controls.update();

    // Resize del contenitore: riproiezione camera + resize renderer.
    // L'altezza fissa in px (come .viewer-wrap) impedisce il loop di
    // feedback di crescita.
    const onResize = () => {
      const w = container.clientWidth;
      const h = container.clientHeight;
      if (!w || !h) return;
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };
    const ro = new ResizeObserver(onResize);
    ro.observe(container);

    let raf = 0;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      controls.update();
      renderer.render(scene, camera);
    };
    loop();

    // Cleanup (unmount, cambio di stlB64, doppio passo StrictMode): si
    // libera tutto cio' che e' stato creato qui.
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      controls.dispose();
      geometry.dispose();
      material.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      scene.clear();
    };
  }, [stlB64]);

  return <div ref={containerRef} className="stl-preview" style={{ height }} />;
}