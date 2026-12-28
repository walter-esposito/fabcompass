"""Prova della finestra di FabCompass (2026-12-28): motore finto che risponde
a /health, così l'app apre QUESTA pagina, che prova da sola le cose che nella
finestra si comportano in modo diverso dal browser: la conferma di ask.ts
(<dialog>) e lo scaricamento di un file. Il risultato torna qui.

    python prova_finestra.py [porta]      poi si apre l'app
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html><meta charset=utf-8><title>prova</title><h1>Prova della finestra</h1><script>
(async () => {
  const o = { agente: navigator.userAgent };
  try { const r = window.confirm("prova"); o.confirm = Object.prototype.toString.call(r); o.confirm_vale_si = !!r;
        if (r && r.catch) r.catch(() => {}); } catch (e) { o.confirm = String(e); }
  try { const d = document.createElement("dialog"); d.textContent = "?"; document.body.append(d); d.showModal();
        o.dialog = d.open && d.matches(":modal"); d.close(); } catch (e) { o.dialog = String(e); }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob(["ciao"], { type: "text/plain" })); a.download = "fabcompass-prova-blob.txt";
  document.body.append(a); a.click();
  await new Promise((r) => setTimeout(r, 1500));
  const b = document.createElement("a"); b.href = "/file"; b.download = "fabcompass-prova-link.txt";
  document.body.append(b); b.click();
  await new Promise((r) => setTimeout(r, 2500));
  await fetch("/esito", { method: "POST", body: JSON.stringify(o) });
})();
</script>"""


class H(BaseHTTPRequestHandler):
    def _send(self, body: bytes, kind: str, extra=()):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send(b'{"ok": true, "service": "orcaforge-engine"}', "application/json")
        elif self.path == "/file":
            self._send(b"ciao", "text/plain", [("Content-Disposition", 'attachment; filename="fabcompass-prova-link.txt"')])
        else:
            self._send(PAGE.encode(), "text/html; charset=utf-8")

    def do_POST(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self._send(b"{}", "application/json")
        print("ESITO", json.dumps(json.loads(data), ensure_ascii=False), flush=True)

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8000), H).serve_forever()
