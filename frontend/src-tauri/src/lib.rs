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
// riapre. Mentre scarica mostra una finestrella con la barra
// (splash/aggiorna.html). Con --aggiorna-subito non chiede niente (serve alle prove).
// Diario in %LOCALAPPDATA%\com.orcaforge.app\logs\aggiornamenti.log.
//
// Modalità server (Windows, 2026-12-23): vedi server.rs. Una sola copia alla
// volta: riaprire FabCompass mostra la finestra di quella già accesa.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::process::{Child, Command};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_updater::UpdaterExt;

#[cfg(windows)]
mod server;

/// 8000; un'altra solo per provare FabCompass accanto a quello già aperto
fn port() -> u16 {
    std::env::var("ORCAFORGE_PORT").ok().and_then(|p| p.parse().ok()).unwrap_or(8000)
}

struct Engine(Mutex<Option<Child>>);

#[tauri::command]
fn ping() -> String {
    "pong".into()
}

/// true se sulla porta risponde proprio il motore di FabCompass
fn engine_alive() -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port()));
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
    let exe = dir.join(if cfg!(windows) { "orcaforge-engine.exe" } else { "orcaforge-engine" });
    if !exe.is_file() {
        return Err(format!("motore non trovato: {}", exe.display()));
    }
    #[cfg(unix)]
    {
        // Linux (2026-12-20): se il pacchetto ha perso il bit di esecuzione lo rimettiamo
        use std::os::unix::fs::PermissionsExt;
        if let Ok(meta) = std::fs::metadata(&exe) {
            let mut perm = meta.permissions();
            if perm.mode() & 0o111 == 0 {
                perm.set_mode(0o755);
                let _ = std::fs::set_permissions(&exe, perm);
            }
        }
    }
    let mut cmd = Command::new(&exe);
    cmd.current_dir(&dir).env("ORCAFORGE_PORT", port().to_string());
    if let Ok(me) = std::env::current_exe() {
        // per l'avvio con Windows della modalità server
        cmd.env("ORCAFORGE_SHELL_EXE", me);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    #[cfg(unix)]
    {
        // gruppo di processi suo: all'uscita si chiudono anche OrcaSlicer e gli altri figli
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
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
        #[cfg(unix)]
        {
            let _ = Command::new("kill")
                .args(["-TERM", &format!("-{}", child.id())])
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

/// Lingua di Windows (lingua dell'interfaccia): italiano o no. Chi ha
/// Windows in un'altra lingua vede la finestra e le novità in inglese.
#[cfg(windows)]
fn system_is_italian() -> bool {
    #[link(name = "kernel32")]
    extern "system" {
        fn GetUserDefaultUILanguage() -> u16;
    }
    // lingua principale = 10 bit bassi; 0x10 = italiano
    (unsafe { GetUserDefaultUILanguage() } & 0x3ff) == 0x10
}

/// Sul Mac un'app aperta dal Finder non ha LANG: si chiede al sistema.
#[cfg(target_os = "macos")]
fn system_is_italian() -> bool {
    Command::new("defaults")
        .args(["read", "-g", "AppleLocale"])
        .output()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().starts_with("it"))
        .unwrap_or(false)
}

#[cfg(all(unix, not(target_os = "macos")))]
fn system_is_italian() -> bool {
    std::env::var("LANG").map(|l| l.starts_with("it")).unwrap_or(true)
}

/// Novità della versione nuova, da latest.json: `notes` è un JSON
/// {"it": [...], "en": [...]} scritto dal workflow da frontend/src/novita.json.
/// Le versioni vecchie avevano solo "FabCompass x.y.z": niente elenco.
fn notes_list(body: Option<&str>, it: bool) -> String {
    let Some(body) = body else { return String::new() };
    let Ok(v) = serde_json::from_str::<serde_json::Value>(body) else {
        return String::new();
    };
    let lang = if it { "it" } else { "en" };
    let items: Vec<String> = v
        .get(lang)
        .or_else(|| v.get("en"))
        .and_then(|x| x.as_array())
        .map(|a| a.iter().filter_map(|i| i.as_str()).take(10).map(|i| format!("• {i}")).collect())
        .unwrap_or_default();
    items.join("\n")
}

fn show_error(app: &tauri::AppHandle, text: String, it: bool) {
    app.dialog()
        .message(text)
        .title(if it { "Aggiornamento di FabCompass" } else { "FabCompass update" })
        .kind(MessageDialogKind::Warning)
        .blocking_show();
}

/// Finestrella «Scarico l'aggiornamento… 45%» (splash/aggiorna.html, nel
/// pacchetto dell'app): la barra la muove check_update con eval.
fn progress_window(app: &tauri::AppHandle, it: bool) -> Option<tauri::WebviewWindow> {
    let page = if it { "aggiorna.html#it" } else { "aggiorna.html#en" };
    let built = tauri::WebviewWindowBuilder::new(app, "aggiornamento", tauri::WebviewUrl::App(page.into()))
        .title(if it { "Aggiornamento di FabCompass" } else { "FabCompass update" })
        .inner_size(460.0, 190.0)
        .resizable(false)
        .minimizable(false)
        .maximizable(false)
        .always_on_top(true)
        .center()
        .build();
    match built {
        Ok(w) => Some(w),
        Err(e) => {
            update_log(app, &format!("finestra del download non aperta: {e}"));
            None
        }
    }
}

/// Controlla e (se l'utente vuole) installa l'aggiornamento. Gira in un
/// thread suo: le finestre di domanda sono bloccanti.
/// `tell`: chiesto dall'utente, quindi risponde anche se non c'è niente di nuovo.
fn check_update(app: tauri::AppHandle, ask: bool, tell: bool) {
    static BUSY: AtomicBool = AtomicBool::new(false);
    if BUSY.swap(true, Ordering::SeqCst) {
        return; // la domanda è già aperta o sta già scaricando
    }
    run_update(app, ask, tell);
    BUSY.store(false, Ordering::SeqCst);
}

fn run_update(app: tauri::AppHandle, ask: bool, tell: bool) {
    let current = app.package_info().version.to_string();
    let it = system_is_italian();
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
            if tell {
                app.dialog()
                    .message(if it {
                        format!("Hai già l'ultima versione ({current}).")
                    } else {
                        format!("You already have the latest version ({current}).")
                    })
                    .title(if it { "Aggiornamento di FabCompass" } else { "FabCompass update" })
                    .kind(MessageDialogKind::Info)
                    .blocking_show();
            }
            return;
        }
        Err(e) => {
            // senza internet o GitHub irraggiungibile: si riprova al prossimo avvio
            update_log(&app, &format!("controllo non riuscito: {e}"));
            if tell {
                show_error(
                    &app,
                    if it {
                        format!("Non riesco a controllare gli aggiornamenti: {e}")
                    } else {
                        format!("I can't check for updates: {e}")
                    },
                    it,
                );
            }
            return;
        }
    };
    let new = update.version.clone();
    update_log(&app, &format!("trovata {new} (installata {current})"));
    if ask {
        let notes = notes_list(update.body.as_deref(), it);
        let text = if it {
            let novita = if notes.is_empty() { String::new() } else { format!("Cosa cambia:\n{notes}\n\n") };
            format!(
                "È uscita FabCompass {new} (tu hai la {current}).\n\n{novita}\
                 Vuoi aggiornare adesso? FabCompass scarica la versione nuova, \
                 si chiude, la installa e si riapre da solo (un paio di minuti).\n\n\
                 Impostazioni, calibrazioni e lavori salvati restano dove sono. \
                 Se una macchina sta lavorando, scegli «Più tardi»."
            )
        } else {
            let news = if notes.is_empty() { String::new() } else { format!("What's new:\n{notes}\n\n") };
            format!(
                "FabCompass {new} is out (you have {current}).\n\n{news}\
                 Update now? FabCompass downloads the new version, closes, \
                 installs it and reopens by itself (a couple of minutes).\n\n\
                 Settings, calibrations and saved jobs stay where they are. \
                 If a machine is running, choose \"Later\"."
            )
        };
        let (yes, no) = if it { ("Aggiorna ora", "Più tardi") } else { ("Update now", "Later") };
        let ok = app
            .dialog()
            .message(text)
            .title(if it { "Aggiornamento di FabCompass" } else { "FabCompass update" })
            .kind(MessageDialogKind::Info)
            .buttons(MessageDialogButtons::OkCancelCustom(yes.into(), no.into()))
            .blocking_show();
        if !ok {
            update_log(&app, "l'utente ha scelto «Più tardi»");
            return;
        }
    }
    // finestrella con la barra: senza, un download lento (90 s il 2026-12-16)
    // sembra un clic andato a vuoto e si chiude FabCompass a metà
    let win = progress_window(&app, it);
    let (mut got, mut last) = (0u64, Instant::now());
    let download = update.download(
        |chunk, total| {
            got += chunk as u64;
            if last.elapsed() >= Duration::from_millis(150) {
                last = Instant::now();
                if let Some(w) = &win {
                    let _ = w.eval(&format!("window.prog&&prog({got},{})", total.unwrap_or(0)));
                }
            }
        },
        || {
            if let Some(w) = &win {
                let _ = w.eval("window.installing&&installing()");
            }
        },
    );
    let bytes = match tauri::async_runtime::block_on(download) {
        Ok(b) => b,
        Err(e) => {
            if let Some(w) = &win {
                let _ = w.close();
            }
            update_log(&app, &format!("download non riuscito: {e}"));
            show_error(
                &app,
                if it {
                    format!("Non sono riuscito a scaricare FabCompass {new}: {e}\n\nRiprovo al prossimo avvio.")
                } else {
                    format!("I couldn't download FabCompass {new}: {e}\n\nI'll try again at the next start.")
                },
                it,
            );
            return;
        }
    };
    update_log(&app, &format!("scaricata {new} ({} byte, firma valida): installo", bytes.len()));
    stop_engine(&app);
    if let Err(e) = update.install(bytes) {
        if let Some(w) = &win {
            let _ = w.close();
        }
        update_log(&app, &format!("installazione non riuscita: {e}"));
        show_error(
            &app,
            if it {
                format!("Non sono riuscito a installare FabCompass {new}: {e}\n\nScaricala dalla pagina delle release su GitHub.")
            } else {
                format!("I couldn't install FabCompass {new}: {e}\n\nDownload it from the releases page on GitHub.")
            },
            it,
        );
        return;
    }
    // su Windows ci pensa l'installatore a riaprire FabCompass; su Mac e
    // Linux il programma e' gia' stato sostituito e tocca a noi
    #[cfg(not(windows))]
    app.restart();
}

/// Sul Mac la finestra ignora i pulsanti «Scarica» se nessuno se ne occupa:
/// il file va in Download e il Finder si apre con il file selezionato.
/// (tauri.macos.conf.json ha "create": false per questa finestra)
#[cfg(target_os = "macos")]
fn main_window(app: &tauri::AppHandle) -> tauri::Result<()> {
    use tauri::webview::DownloadEvent;
    let Some(conf) = app.config().app.windows.first().cloned() else { return Ok(()) };
    let last: Mutex<Option<std::path::PathBuf>> = Mutex::new(None);
    tauri::WebviewWindowBuilder::from_config(app, &conf)?
        .on_download(move |_w, ev| {
            match ev {
                DownloadEvent::Requested { destination, .. } => {
                    if let Ok(mut l) = last.lock() {
                        *l = Some(destination.clone());
                    }
                }
                DownloadEvent::Finished { success, .. } => {
                    let path = last.lock().ok().and_then(|mut l| l.take());
                    if let (true, Some(p)) = (success, path) {
                        let _ = Command::new("open").arg("-R").arg(p).spawn();
                    }
                }
                _ => {}
            }
            true
        })
        .build()?;
    Ok(())
}

/// Mostra la finestra. La pagina si carica quando il motore risponde; se c'è
/// già resta dov'era, a meno che si chieda una pagina precisa.
fn open_page(app: &tauri::AppHandle, path: Option<&'static str>) {
    let Some(w) = app.get_webview_window("main") else { return };
    let _ = w.show();
    let _ = w.unminimize();
    let _ = w.set_focus();
    let loaded = w.url().map(|u| u.port() == Some(port())).unwrap_or(false);
    if loaded && path.is_none() {
        return;
    }
    std::thread::spawn(move || {
        let t0 = Instant::now();
        while t0.elapsed() < Duration::from_secs(180) {
            if engine_alive() {
                let url = format!("http://127.0.0.1:{}/{}", port(), path.unwrap_or(""));
                if let Ok(u) = tauri::Url::parse(&url) {
                    let _ = w.navigate(u);
                }
                return;
            }
            std::thread::sleep(Duration::from_millis(300));
        }
        // la pagina di avvio mostra da sola il messaggio di errore
    });
}

/// Riapre la finestra chiesta dall'utente (icona accanto all'orologio o
/// secondo avvio). In modalità server il programma non riparte mai: se la
/// finestra era chiusa, per lui è come riavviarlo, quindi si ricontrolla se
/// c'è un aggiornamento (2027-01-01: prima non lo chiedeva più).
#[cfg(windows)]
fn reopen(app: &tauri::AppHandle, path: Option<&'static str>) {
    let was_closed = app
        .get_webview_window("main")
        .map(|w| !w.is_visible().unwrap_or(true))
        .unwrap_or(false);
    open_page(app, path);
    if was_closed && !cfg!(debug_assertions) {
        let h = app.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_secs(2)); // prima la pagina
            check_update(h, true, false);
        });
    }
}

pub fn run() {
    let builder = tauri::Builder::default();
    // per primo: la seconda copia deve chiudersi prima di fare altro
    #[cfg(windows)]
    let builder = builder.plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| reopen(app, None)));
    let app = builder
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(Engine(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![ping])
        .setup(|app| {
            let handle = app.handle().clone();
            #[cfg(target_os = "macos")]
            main_window(&handle)?;
            match start_engine(&handle) {
                Ok(child) => *app.state::<Engine>().0.lock().unwrap() = child,
                Err(e) => eprintln!("FabCompass: {e}"),
            }
            #[cfg(windows)]
            let hidden = match server::setup(&handle) {
                Ok(()) => server::start_hidden(),
                Err(e) => {
                    update_log(&handle, &format!("icona accanto all'orologio non creata: {e}"));
                    false
                }
            };
            #[cfg(not(windows))]
            let hidden = false;
            // nascosta la pagina non si carica: niente richieste a vuoto per giorni
            if !hidden {
                open_page(&handle, None);
            }
            // solo in sviluppo: mostra la barra del download con un finto download
            if cfg!(debug_assertions) && std::env::args().any(|a| a == "--prova-barra") {
                let h = app.handle().clone();
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_secs(2));
                    let Some(w) = progress_window(&h, system_is_italian()) else { return };
                    std::thread::sleep(Duration::from_secs(2));
                    let total: u64 = 134_194_656;
                    for i in 0..=50u64 {
                        let _ = w.eval(&format!("window.prog&&prog({},{total})", total * i / 50));
                        std::thread::sleep(Duration::from_millis(120));
                    }
                    let _ = w.eval("window.installing&&installing()");
                    std::thread::sleep(Duration::from_secs(3));
                    let _ = w.close();
                });
            }
            let now = std::env::args().any(|a| a == "--aggiorna-subito");
            if now || !cfg!(debug_assertions) {
                let h = app.handle().clone();
                std::thread::spawn(move || {
                    // prima lascia partire il motore e la pagina
                    std::thread::sleep(Duration::from_secs(if now { 2 } else { 8 }));
                    check_update(h, !now, false);
                });
            }
            Ok(())
        })
        .on_window_event(|window, event| {
            // modalità server: la X chiede se chiudere solo la finestra o anche il server
            #[cfg(windows)]
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                if window.label() == "main" && server::enabled() {
                    api.prevent_close();
                    server::ask_close(window.app_handle());
                }
            }
            #[cfg(not(windows))]
            let _ = (window, event);
        })
        .build(tauri::generate_context!())
        .expect("errore all'avvio di FabCompass");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            stop_engine(handle);
        }
    });
}
