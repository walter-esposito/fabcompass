import { useEffect, useState } from "react";

// Telefono: schermo stretto, o basso e a tocco (telefono girato).
const QUERY = "(max-width: 720px), (max-height: 500px) and (pointer: coarse)";

export default function useIsPhone(): boolean {
  const [phone, setPhone] = useState(() => window.matchMedia(QUERY).matches);
  useEffect(() => {
    const q = window.matchMedia(QUERY);
    const on = () => setPhone(q.matches);
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);
  return phone;
}
