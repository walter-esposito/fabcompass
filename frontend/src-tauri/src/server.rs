// Modalità server (Windows, 2026-12-23): FabCompass resta acceso accanto
// all'orologio anche con la finestra chiusa o lo schermo spento.
//
// La scelta la scrive il motore (engine/app/services/server_mode.py) in
// ~/.orcaforge/server.json, insieme all'avvio automatico con «--server»:
// la pagina è servita dal motore e non può chiamare i comandi di Tauri.
// Qui un thread rilegge il file ogni 2 secondi e:
// - mostra o toglie l'icona accanto all'orologio;
// - chiede a Windows di non andare in sospensione (lo schermo può spegnersi);
// - riavvia il motore se si è chiuso da solo.

use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use tauri::menu::{Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIcon, TrayIconBuilder, TrayIconEvent};
use tauri::Manager;
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind, MessageDialogResult};

use crate::{check_update, open_page, reopen, start_engine, system_is_italian, update_log, Engine};

static ENABLED: AtomicBool = AtomicBool::new(false);

/// Stesso percorso di config.SERVER_PATH nel motore (Path.home() = USERPROFILE).
fn read_enabled() -> bool {
    let Some(home) = std::env::var_os("USERPROFILE") else { return false };
    let path = std::path::Path::new(&home).join(".orcaforge").join("server.json");
    std::fs::read_to_string(path)
        .ok()
        .and_then(|s| serde_json::from_str::<serde_json::Value>(&s).ok())
        .and_then(|v| v.get("enabled").and_then(|e| e.as_bool()))
        .unwrap_or(false)
}

pub fn enabled() -> bool {
    ENABLED.load(Ordering::Relaxed)
}

/// true: finestra nascosta all'avvio (avvio automatico con Windows)
pub fn start_hidden() -> bool {
    enabled() && std::env::args().any(|a| a == "--server")
}

/// Vale per il thread che la chiama, finché vive: solo quello di `watch`.
fn keep_awake(on: bool) {
    #[link(name = "kernel32")]
    extern "system" {
        fn SetThreadExecutionState(flags: u32) -> u32;
    }
    const CONTINUOUS: u32 = 0x8000_0000;
    const SYSTEM_REQUIRED: u32 = 0x0000_0001;
    unsafe {
        SetThreadExecutionState(if on { CONTINUOUS | SYSTEM_REQUIRED } else { CONTINUOUS });
    }
}

/// La X con la modalità server accesa: prima la finestra spariva e basta, e
/// non si capiva che FabCompass era ancora acceso (richiesta del 2027-01-01).
pub fn ask_close(app: &tauri::AppHandle) {
    static ASKING: AtomicBool = AtomicBool::new(false);
    if ASKING.swap(true, Ordering::SeqCst) {
        return; // la domanda è già aperta
    }
    let app = app.clone();
    // finestra di domanda bloccante: mai nel thread principale
    std::thread::spawn(move || {
        let it = system_is_italian();
        let (text, window_only, all, cancel) = if it {
            (
                "Il server di FabCompass è acceso.\n\n\
                 «Solo la finestra»: il server resta acceso e dal telefono continui a usarlo. \
                 Riapri FabCompass dall'icona accanto all'orologio.\n\n\
                 «Anche il server»: FabCompass si chiude del tutto. Dal telefono non lo raggiungi più, \
                 le notifiche si fermano e i lavori mandati via USB (laser, CNC) si interrompono.",
                "Solo la finestra",
                "Anche il server",
                "Annulla",
            )
        } else {
            (
                "The FabCompass server is on.\n\n\
                 \"Window only\": the server stays on and you can keep using it from your phone. \
                 Reopen FabCompass from the icon next to the clock.\n\n\
                 \"Server too\": FabCompass quits completely. You can't reach it from your phone, \
                 notifications stop and jobs being sent over USB (laser, CNC) are interrupted.",
                "Window only",
                "Server too",
                "Cancel",
            )
        };
        let mut dialog = app
            .dialog()
            .message(text)
            .title(if it { "Chiudi FabCompass" } else { "Close FabCompass" })
            .kind(MessageDialogKind::Info)
            .buttons(MessageDialogButtons::YesNoCancelCustom(window_only.into(), all.into(), cancel.into()));
        if let Some(w) = app.get_webview_window("main") {
            dialog = dialog.parent(&w);
        }
        let answer = dialog.blocking_show_with_result();
        ASKING.store(false, Ordering::SeqCst);
        match answer {
            MessageDialogResult::Yes => hide_main(&app),
            MessageDialogResult::No => app.exit(0),
            MessageDialogResult::Custom(s) if s == window_only => hide_main(&app),
            MessageDialogResult::Custom(s) if s == all => app.exit(0),
            _ => {} // Annulla, Esc o la X della domanda: resta tutto com'è
        }
    });
}

fn hide_main(app: &tauri::AppHandle) {
    if let Some(w) = app.get_webview_window("main") {
        let _ = w.hide();
    }
}

fn confirm_quit(app: tauri::AppHandle) {
    let it = system_is_italian();
    let (text, yes, no) = if it {
        (
            "Se chiudi FabCompass il server si ferma: dal telefono non lo raggiungi più, e i lavori che sta \
             mandando via USB (laser, CNC) si interrompono.\n\nRiparte quando lo riapri o al prossimo avvio di Windows.",
            "Chiudi",
            "Lascia acceso",
        )
    } else {
        (
            "If you quit FabCompass the server stops: you can't reach it from your phone, and jobs being sent \
             over USB (laser, CNC) are interrupted.\n\nIt starts again when you reopen it or at the next Windows start.",
            "Quit",
            "Keep it on",
        )
    };
    let ok = app
        .dialog()
        .message(text)
        .title("FabCompass")
        .kind(MessageDialogKind::Warning)
        .buttons(MessageDialogButtons::OkCancelCustom(yes.into(), no.into()))
        .blocking_show();
    if ok {
        app.exit(0);
    }
}

fn build_tray(app: &tauri::AppHandle) -> tauri::Result<TrayIcon> {
    let it = system_is_italian();
    let tr = |a: &'static str, b: &'static str| if it { a } else { b };
    let menu = Menu::with_items(
        app,
        &[
            &MenuItem::with_id(app, "open", tr("Apri FabCompass", "Open FabCompass"), true, None::<&str>)?,
            &MenuItem::with_id(app, "phone", tr("Accesso dal telefono", "Phone access"), true, None::<&str>)?,
            &MenuItem::with_id(app, "update", tr("Cerca aggiornamenti", "Check for updates"), true, None::<&str>)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItem::with_id(app, "quit", tr("Chiudi e ferma il server", "Quit and stop the server"), true, None::<&str>)?,
        ],
    )?;
    let mut tray = TrayIconBuilder::with_id("server")
        .tooltip(tr("FabCompass: server acceso", "FabCompass: server on"))
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_menu_event(|app, e| {
            let h = app.clone();
            match e.id().as_ref() {
                "open" => reopen(&h, None),
                "phone" => reopen(&h, Some("server")),
                // finestre di domanda bloccanti: mai nel thread principale
                "update" => {
                    std::thread::spawn(move || check_update(h, true, true));
                }
                "quit" => {
                    std::thread::spawn(move || confirm_quit(h));
                }
                _ => {}
            }
        })
        .on_tray_icon_event(|tray, e| {
            if let TrayIconEvent::Click { button: MouseButton::Left, button_state: MouseButtonState::Up, .. } = e {
                reopen(tray.app_handle(), None);
            }
        });
    if let Some(icon) = app.default_window_icon() {
        tray = tray.icon(icon.clone());
    }
    tray.build(app)
}

/// Il motore avviato da noi si è chiuso da solo? (lo Stop dell'aggiornamento
/// svuota lo stato, quindi qui non conta)
fn engine_died(app: &tauri::AppHandle) -> bool {
    let state = app.state::<Engine>();
    let Ok(mut child) = state.0.lock() else { return false };
    matches!(child.as_mut().map(|c| c.try_wait()), Some(Ok(Some(_))))
}

pub fn setup(app: &tauri::AppHandle) -> tauri::Result<()> {
    let on = read_enabled();
    ENABLED.store(on, Ordering::Relaxed);
    let tray = build_tray(app)?;
    tray.set_visible(on)?;
    let app = app.clone();
    std::thread::spawn(move || {
        keep_awake(on);
        let mut was = on;
        let mut last_restart: Option<Instant> = None;
        loop {
            std::thread::sleep(Duration::from_secs(2));
            let now = read_enabled();
            if now != was {
                was = now;
                ENABLED.store(now, Ordering::Relaxed);
                keep_awake(now);
                let _ = tray.set_visible(now);
                if !now {
                    // senza icona una finestra nascosta non si potrebbe più riaprire
                    if let Some(w) = app.get_webview_window("main") {
                        if !w.is_visible().unwrap_or(true) {
                            open_page(&app, None);
                        }
                    }
                }
            }
            let rested = last_restart.map_or(true, |t| t.elapsed() > Duration::from_secs(60));
            if now && rested && engine_died(&app) {
                last_restart = Some(Instant::now());
                update_log(&app, "il motore si è chiuso da solo: lo riavvio");
                match start_engine(&app) {
                    Ok(child) => {
                        if let Ok(mut c) = app.state::<Engine>().0.lock() {
                            *c = child;
                        }
                    }
                    Err(e) => update_log(&app, &format!("motore non riavviato: {e}")),
                }
            }
        }
    });
    Ok(())
}
