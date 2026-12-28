import i18n from "./i18n";

// «Sicuro?» prima dei comandi importanti (2026-12-28). window.confirm non si
// usa MAI: nel programma installato il componente delle finestre di Tauri lo
// sostituisce con una funzione che risponde dopo (una Promise, che in un «if»
// vale sempre sì), e sul Mac la finestra non lo mostra proprio. Questa è
// uguale su Windows, Mac, Linux e telefono. Si chiama con «await».
// Controllato da engine/tests/test_ui_confirm.py.

function show(text: string, cancel: boolean): Promise<boolean> {
  return new Promise((resolve) => {
    const d = document.createElement("dialog");
    d.className = "ask";
    const [title, ...rest] = text.split("\n\n");
    const add = (tag: string, cls: string, content: string, to: HTMLElement) => {
      const e = document.createElement(tag);
      e.className = cls;
      e.textContent = content;
      to.appendChild(e);
      return e;
    };
    add("p", rest.length ? "ask-title" : "ask-text", title, d).id = "ask-title";
    if (rest.length) add("p", "ask-text", rest.join("\n\n"), d);
    d.setAttribute("aria-labelledby", "ask-title");
    const row = add("div", "ask-row", "", d);
    let answer = false;
    const button = (label: string, cls: string, value: boolean) => {
      const b = add("button", cls, label, row) as HTMLButtonElement;
      b.type = "button";
      b.onclick = () => {
        answer = value;
        d.close();
      };
      return b;
    };
    const no = cancel ? button(i18n.t("Annulla"), "btn btn-secondary", false) : null;
    const yes = button("OK", "btn btn-primary", true);
    // Esc e il tasto indietro chiudono la finestra: vale come «Annulla»
    d.addEventListener("close", () => {
      d.remove();
      resolve(answer);
    });
    document.body.appendChild(d);
    d.showModal();
    (no ?? yes).focus();
  });
}

/** Domanda con «Annulla» e «OK»: true solo se si preme OK. */
export const ask = (text: string): Promise<boolean> => show(text, true);

/** Avviso con il solo «OK». */
export const tell = (text: string): Promise<boolean> => show(text, false);
