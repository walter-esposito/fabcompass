// Finestra di FabCompass (beta con installatore, 2026-11-30).
//
// All'avvio mostra «FabCompass si sta avviando…» (splash/index.html), avvia il
// motore (engine/orcaforge-engine.exe, fatto con PyInstaller e messo
// nell'installatore come risorsa) senza finestra, aspetta che /health
// risponda e poi porta la finestra sulla pagina servita dal motore stesso
// (http://127.0.0.1:8000): stesso indirizzo di pagina e API, niente CORS.
// Alla chiusura ferma il motore e i programmi che ha avviato (taskkill /T).
// Se un motore risponde gia' (sviluppo: uvicorn a mano) usa quello.
//
// Aggiornamenti automatici (2026-12-12, plugin updater di Tauri): all'avvio
// legge latest.json dall'ultima release su GitHub; se c'e' una versione nuova
// chiede «Aggiorna ora / Piu' tardi», scarica l'installatore firmato, FERMA IL
// MOTORE (altrimenti i suoi file restano bloccati e l'installatore non li puo'
// sostituire) e lo avvia: l'installatore chiude FabCompass, aggiorna e lo
// riapre. Con --aggiorna-subito non chiede niente (serve alle prove).
// Diario in %LOCALAPPDATA%\com.orcaforge.app\logs\aggiornamenti.log.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_updater::UpdaterExt;

const PORT: u16 = 8000;

struct Engine(Mutex<Option<Child>>);

#[tauri::command]
fn ping() -> String {
    "pong".into()
}

/// true se sulla porta risponde proprio il motore di FabCompass
fn engine_alive() -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], PORT));
    let Ok(mut s) = TcpStream::connect_timeout(&addr, Duration::from_millis(400)) else {
        return false;
    };
    let _ = s.set_read_timeout(Some(Duration::from_secs(2)));
    if s
        .write_all(b"GET /health HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
        .is_err()
    {
        return false;
    }
    let mut buf = String::new();
    let _ = s.read_to_string(&mut buf);
    buf.contains("orcaforge-engine")
}

fn start_engine(app: &tauri::AppHandle) -> Result<Option<Child>, String> {
    if engine_alive() {
        return Ok(None);
    }
    let dir = app
        .path()
        .resource_dir()
        .map_err(|e| e.to_string())?
        .join("engine");
    let exe = dir.join("orcaforge-engine.exe");
    if !exe.is_file() {
        return Err(format!("motore non trovato: {}", exe.display()));
    }
    let mut cmd = Command::new(&exe);
    cmd.current_dir(&dir).env("ORCAFORGE_PORT", PORT.to_string());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    cmd.spawn().map(Some).map_err(|e| e.to_string())
}

fn stop_engine(app: &tauri::AppHandle) {
    let state = app.state::<Engine>();
    let child = state.0.lock().ok().and_then(|mut c| c.take());
    if let Some(mut child) = child {
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            // anche i figli: OrcaSlicer, OpenSCAD, Claude Code avviati dal motore
            let _ = Command::new("taskkill")
                .args(["/PID", &child.id().to_string(), "/T", "/F"])
                .creation_flags(0x0800_0000)
                .status();
        }
        let _ = child.kill();
        let _ = child.wait();
    }
}

fn update_log(app: &tauri::AppHandle, msg: &str) {
    if let Ok(dir) = app.path().app_log_dir() {
        let _ = std::fs::create_dir_all(&dir);
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(dir.join("aggiornamenti.log"))
        {
            let secs = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0);
            let _ = writeln!(f, "{secs} {msg}");
        }
    }
}

fn show_error(app: &tauri::AppHandle, text: String) {
    app.dialog()
        .message(text)
        .title("Aggiornamento di FabCompass")
        .kind(MessageDialogKind::Warning)
        .blocking_show();
}

/// Controlla e (se l'utente vuole) installa l'aggiornamento. Gira in un
/// thread suo: le finestre di domanda sono bloccanti.
fn check_update(app: tauri::AppHandle, ask: bool) {
    let current = app.package_info().version.to_string();
    let updater = match app.updater() {
        Ok(u) => u,
        Err(e) => {
            update_log(&app, &format!("updater non disponibile: {e}"));
            return;
        }
    };
    let update = match tauri::async_runtime::block_on(updater.check()) {
        Ok(Some(u)) => u,
        Ok(None) => {
            update_log(&app, &format!("nessun aggiornamento (installata {current})"));
            return;
        }
        Err(e) => {
            // senza internet o GitHub irraggiungibile: si riprova al prossimo avvio
            update_log(&app, &format!("controllo non riuscito: {e}"));
            return;
        }
    };
    let new = update.version.clone();
    update_log(&app, &format!("trovata {new} (installata {current})"));
    if ask {
        let ok = app
            .dialog()
            .message(format!(
                "È uscita FabCompass {new} (tu hai la {current}).\n\n\
                 Vuoi aggiornare adesso? FabCompass scarica la versione nuova, \
                 si chiude, la installa e si riapre da solo (un paio di minuti).\n\n\
                 Impostazioni, calibrazioni e lavori salvati restano dove sono. \
                 Se una macchina sta lavorando, scegli «Più tardi»."
            ))
            .title("Aggiornamento di FabCompass")
            .kind(MessageDialogKind::Info)
            .buttons(MessageDialogButtons::OkCancelCustom(
                "Aggiorna ora".into(),
                "Più tardi".into(),
            ))
            .blocking_show();
        if !ok {
            update_log(&app, "l'utente ha scelto «Più tardi»");
            return;
        }
    }
    let bytes = match tauri::async_runtime::block_on(update.download(|_, _| {}, || {})) {
        Ok(b) => b,
        Err(e) => {
            update_log(&app, &format!("download non riuscito: {e}"));
            show_error(
                &app,
                format!("Non sono riuscito a scaricare FabCompass {new}: {e}\n\nRiprovo al prossimo avvio."),
            );
            return;
        }
    };
    update_log(&app, &format!("scaricata {new} ({} byte, firma valida): installo", bytes.len()));
    stop_engine(&app);
    if let Err(e) = update.install(bytes) {
        update_log(&app, &format!("installazione non riuscita: {e}"));
        show_error(
            &app,
            format!("Non sono riuscito a installare FabCompass {new}: {e}\n\nScaricala dalla pagina delle release su GitHub."),
        );
    }
}

pub fn run() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(Engine(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![ping])
        .setup(|app| {
            let handle = app.handle().clone();
            match start_engine(&handle) {
                Ok(child) => *app.state::<Engine>().0.lock().unwrap() = child,
                Err(e) => eprintln!("FabCompass: {e}"),
            }
            std::thread::spawn(move || {
                let t0 = Instant::now();
                while t0.elapsed() < Duration::from_secs(90) {
                    if engine_alive() {
                        if let Some(w) = handle.get_webview_window("main") {
                            let url = format!("http://127.0.0.1:{PORT}/");
                            if let Ok(u) = tauri::Url::parse(&url) {
                                let _ = w.navigate(u);
                            }
                        }
                        return;
                    }
                    std::thread::sleep(Duration::from_millis(300));
                }
                // la pagina di avvio mostra da sola il messaggio di errore
            });
            let now = std::env::args().any(|a| a == "--aggiorna-subito");
            if now || !cfg!(debug_assertions) {
                let h = app.handle().clone();
                std::thread::spawn(move || {
                    // prima lascia partire il motore e la pagina
                    std::thread::sleep(Duration::from_secs(if now { 2 } else { 8 }));
                    check_update(h, !now);
                });
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("errore all'avvio di FabCompass");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            stop_engine(handle);
        }
    });
}
