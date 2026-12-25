import { useEffect, useState } from "react";

// Telefono: schermo stretto, o basso e a tocco (telefono girato).
const QUERY = "(max-width: 720px), (max-height: 500px) and (pointer: coarse)";

// Con «Richiedi sito desktop» Safari finge una pagina larga 980 px: lo schermo
// vero però resta quello di un telefono.
const smallTouchScreen = () => navigator.maxTouchPoints > 0 && Math.min(window.screen.width, window.screen.height) <= 500;

export default function useIsPhone(): boolean {
  const [phone, setPhone] = useState(() => window.matchMedia(QUERY).matches || smallTouchScreen());
  useEffect(() => {
    const q = window.matchMedia(QUERY);
    const on = () => setPhone(q.matches || smallTouchScreen());
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);
  return phone;
}
