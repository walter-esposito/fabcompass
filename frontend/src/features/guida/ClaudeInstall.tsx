import { useState } from "react";
import { useTranslation } from "react-i18next";

// Come installare Claude Code (2026-12-23): il sito propone l'app Claude da
// scrivania, che FabCompass non può usare, e «Controlla di nuovo» restava su
// «Manca». Qui il comando giusto, da copiare. Serve anche Git: Claude Code su
// Windows usa il suo Bash per i comandi (engine services/tool_paths.py).
export default function ClaudeInstall({ platform, claude, bash }: { platform: string; claude: boolean; bash: boolean }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);
  const win = platform === "win32";
  const cmd = win
    ? [!claude && "winget install -e --id Anthropic.ClaudeCode", !bash && "winget install -e --id Git.Git"]
        .filter(Boolean)
        .join(" & ")
    : "curl -fsSL https://claude.ai/install.sh | bash";
  if (claude && (bash || !win)) return null;
  return (
    <div className="small claude-install">
      <p>
        {claude
          ? t("Claude Code c'è, ma manca Git (gratuito): senza, Claude non riesce a preparare i pezzi.")
          : t("Attenzione: l'app Claude da scrivania non basta. Serve Claude Code, che si installa a parte così:")}
      </p>
      <ol>
        <li>
          {win
            ? t("Premi il tasto Windows, scrivi «cmd» e apri «Prompt dei comandi».")
            : t("Apri il Terminale.")}
        </li>
        <li>
          {t("Copia questo comando, incollalo lì e premi Invio:")}
          <div className="claude-install-cmd">
            <code>{cmd}</code>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => void navigator.clipboard.writeText(cmd).then(() => setCopied(true), () => undefined)}
            >
              {copied ? t("Copiato") : t("Copia")}
            </button>
          </div>
        </li>
        <li>{t("Quando ha finito, torna qui e premi «Controlla di nuovo». Non serve riavviare FabCompass.")}</li>
      </ol>
    </div>
  );
}
