// Finestra di FabCompass (beta con installatore, 2026-11-30).
//
// All'avvio mostra «FabCompass si sta avviando…» (splash/index.html), avvia il
// motore (engine/orcaforge-engine.exe, fatto con PyInstaller e messo
// nell'installatore come risorsa) senza finestra, aspetta che /health
// risponda e poi porta la finestra sulla pagina servita dal motore stesso
// (http://127.0.0.1:8000): stesso indirizzo di pagina e API, niente CORS.
// Alla chiusura ferma il motore e i programmi che ha avviato (taskkill /T).
// Se un motore risponde gia' (sviluppo: uvicorn a mano) usa quello.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{Manager, RunEvent};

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

pub fn run() {
    let app = tauri::Builder::default()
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
