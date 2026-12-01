//! Native desktop GTK UI. Only the sibling Rust renderer connects to the bridge.
use gio::prelude::*;
use gtk::prelude::*;
use serde::{Deserialize, Serialize};
use std::{
    cell::{Cell, RefCell},
    ffi::OsStr,
    path::PathBuf,
    rc::{Rc, Weak},
    time::Duration,
};

#[derive(Default, Serialize, Deserialize)]
struct Settings {
    overlay_display: String,
    #[serde(default)]
    overlay_output: String,
}
struct Controller {
    entry: gtk::Entry,
    outputs: gtk::DropDown,
    model: gtk::StringList,
    names: RefCell<Vec<String>>,
    output: RefCell<String>,
    status: gtk::Label,
    settings_status: gtk::Label,
    process: RefCell<Option<gio::Subprocess>>,
    refresh_process: RefCell<Option<gio::Subprocess>>,
    timeout: RefCell<Option<glib::SourceId>>,
    save_timeout: RefCell<Option<glib::SourceId>>,
    generation: Cell<u64>,
    refresh_generation: Cell<u64>,
    counter: Cell<u32>,
    closed: Cell<bool>,
    renderer: PathBuf,
    config: PathBuf,
}
#[derive(Clone, Copy)]
enum Mode {
    Message,
    Mute,
    Chat,
    Ime,
    Touch,
}
impl Controller {
    fn stop(&self) {
        if let Some(id) = self.timeout.borrow_mut().take() {
            id.remove();
        }
        if let Some(p) = self.process.borrow_mut().take() {
            p.force_exit();
        }
        self.generation.set(self.generation.get().wrapping_add(1));
    }
    fn save(&self) {
        if let Some(id) = self.save_timeout.borrow_mut().take() {
            id.remove();
        }
        let result = (|| -> Result<(), Box<dyn std::error::Error>> {
            let parent = self.config.parent().ok_or("No settings directory")?;
            std::fs::create_dir_all(parent)?;
            let file = tempfile::NamedTempFile::new_in(parent)?;
            let settings = Settings {
                overlay_display: self.entry.text().trim().into(),
                overlay_output: self.output.borrow().clone(),
            };
            serde_json::to_writer_pretty(&file, &settings)?;
            file.persist(&self.config)?;
            Ok(())
        })();
        match result {
            Ok(()) => self.settings_status.set_visible(false),
            Err(e) => {
                self.settings_status
                    .set_label(&format!("Could not save display setting: {e}"));
                self.settings_status.set_visible(true);
            }
        }
    }
    fn schedule_save(self: &Rc<Self>) {
        if let Some(id) = self.save_timeout.borrow_mut().take() {
            id.remove();
        }
        let weak = Rc::downgrade(self);
        let id = glib::timeout_add_local_once(Duration::from_millis(300), move || {
            if let Some(s) = weak.upgrade() {
                s.save_timeout.borrow_mut().take();
                s.save();
            }
        });
        self.save_timeout.replace(Some(id));
    }
    fn launcher() -> gio::SubprocessLauncher {
        let launcher = gio::SubprocessLauncher::new(
            gio::SubprocessFlags::STDOUT_PIPE | gio::SubprocessFlags::STDERR_MERGE,
        );
        launcher.unsetenv("WAYLAND_SOCKET");
        launcher
    }
    fn refresh(self: &Rc<Self>) {
        if let Some(previous) = self.refresh_process.borrow_mut().take() {
            previous.force_exit();
        }
        let generation = self.refresh_generation.get().wrapping_add(1);
        self.refresh_generation.set(generation);
        let display = self.entry.text().trim().to_owned();
        let args = [
            self.renderer.as_os_str(),
            OsStr::new("--display"),
            OsStr::new(&display),
            OsStr::new("--list-outputs"),
        ];
        let p = match Self::launcher().spawn(&args) {
            Ok(p) => p,
            Err(e) => {
                self.settings_status
                    .set_label(&format!("Cannot refresh outputs: {e}"));
                self.settings_status.set_visible(true);
                return;
            }
        };
        self.refresh_process.replace(Some(p.clone()));
        let timeout = Rc::new(RefCell::new(None::<glib::SourceId>));
        let t = timeout.clone();
        let child = p.clone();
        timeout.replace(Some(glib::timeout_add_local_once(
            Duration::from_secs(6),
            move || {
                t.borrow_mut().take();
                child.force_exit();
            },
        )));
        let weak = Rc::downgrade(self);
        let process = p.clone();
        p.communicate_async(
            None::<&glib::Bytes>,
            None::<&gio::Cancellable>,
            move |result| {
                if let Some(id) = timeout.borrow_mut().take() {
                    id.remove();
                }
                let Some(s) = weak.upgrade() else {
                    return;
                };
                if s.closed.get() || s.refresh_generation.get() != generation {
                    return;
                }
                s.refresh_process.borrow_mut().take();
                match result {
                    Ok((Some(bytes), _)) if process.is_successful() => {
                        let chosen = s.output.borrow().clone();
                        let mut names = vec![String::new()];
                        let mut labels = vec!["Follow fullscreen application".to_owned()];
                        for n in bytes
                            .as_ref()
                            .split(|b| *b == 0)
                            .filter(|b| !b.is_empty())
                            .take(16)
                        {
                            if let Ok(name) = std::str::from_utf8(n) {
                                names.push(name.into());
                                labels.push(name.into());
                            }
                        }
                        if !chosen.is_empty() && !names.contains(&chosen) {
                            names.push(chosen.clone());
                            labels.push(format!("{chosen} (unavailable)"));
                        }
                        let selected = names.iter().position(|n| n == &chosen).unwrap_or(0) as u32;
                        s.names.replace(names);
                        let refs = labels.iter().map(String::as_str).collect::<Vec<_>>();
                        s.model.splice(0, s.model.n_items(), &refs);
                        s.outputs.set_selected(selected);
                        s.output.replace(chosen);
                    }
                    Ok(_) => {
                        s.settings_status.set_label(
                            "Cannot list outputs. Check the overlay display and extension.",
                        );
                        s.settings_status.set_visible(true);
                    }
                    Err(e) => {
                        s.settings_status
                            .set_label(&format!("Cannot list outputs: {e}"));
                        s.settings_status.set_visible(true);
                    }
                }
            },
        );
    }
    fn start(self: &Rc<Self>, mode: Mode) {
        self.stop();
        self.save();
        let generation = self.generation.get();
        let display = self.entry.text().trim().to_owned();
        if display.is_empty() || display.contains('\0') {
            self.status
                .set_label("Enter an overlay Wayland display, then try again.");
            self.entry.grab_focus();
            return;
        }
        if matches!(mode, Mode::Message) {
            self.counter.set(self.counter.get().saturating_add(1));
        }
        let number = self.counter.get();
        let mut argv = vec![
            self.renderer.to_string_lossy().into_owned(),
            "--display".into(),
            display.clone(),
        ];
        match mode {
            Mode::Message => argv.extend(["--counter".into(), number.to_string()]),
            Mode::Mute => argv.push("--mute".into()),
            Mode::Chat => argv.push("--chat".into()),
            Mode::Ime => argv.extend(["--chat".into(), "--ime".into()]),
            Mode::Touch => argv.push("--touch".into()),
        }
        if !self.output.borrow().is_empty() {
            argv.extend(["--output".into(), self.output.borrow().clone()]);
        }
        let refs = argv.iter().map(OsStr::new).collect::<Vec<_>>();
        let p = match Self::launcher().spawn(&refs) {
            Ok(p) => p,
            Err(e) => {
                self.status.set_label(&format!(
                    "Could not start Rust renderer: {e}. Build both example binaries first."
                ));
                return;
            }
        };
        self.status.set_label(&format!("Connecting to {display}…"));
        self.process.replace(Some(p.clone()));
        let weak = Rc::downgrade(self);
        let child = p.clone();
        let timeout = glib::timeout_add_local_once(Duration::from_secs(6), move || {
            if let Some(s) = weak.upgrade() {
                s.timeout.borrow_mut().take();
                if s.generation.get() == generation {
                    child.force_exit();
                    s.status.set_label("Overlay display did not respond. Check the display and extension, then try again.");
                }
            }
        });
        self.timeout.replace(Some(timeout));
        let Some(pipe) = p.stdout_pipe() else {
            return;
        };
        let stream = gio::DataInputStream::new(&pipe);
        let run = Rc::new(Run {
            owner: Rc::downgrade(self),
            generation,
            mode,
            display,
            number,
            eof: Cell::new(false),
            ended: Cell::new(false),
            success: Cell::new(false),
            last: RefCell::new(String::new()),
        });
        read_line(stream, run.clone());
        let child = p.clone();
        p.wait_async(None::<&gio::Cancellable>, move |result| {
            run.success
                .set(result.is_ok() && child.has_exited() && child.is_successful());
            run.ended.set(true);
            run.finish();
        });
    }
}
struct Run {
    owner: Weak<Controller>,
    generation: u64,
    mode: Mode,
    display: String,
    number: u32,
    eof: Cell<bool>,
    ended: Cell<bool>,
    success: Cell<bool>,
    last: RefCell<String>,
}
impl Run {
    fn finish(&self) {
        if !self.eof.get() || !self.ended.get() {
            return;
        }
        let Some(s) = self.owner.upgrade() else {
            return;
        };
        if s.closed.get() || s.generation.get() != self.generation {
            return;
        }
        if let Some(id) = s.timeout.borrow_mut().take() {
            id.remove();
        }
        s.process.borrow_mut().take();
        if self.success.get() {
            s.status
                .set_label("Overlay dismissed. You can show another.");
        } else if !self.last.borrow().is_empty() {
            s.status.set_label(&self.last.borrow());
        } else {
            s.status.set_label(
                "Could not show overlay. Check the display and extension, then try again.",
            );
        }
    }
    fn line(&self, line: &str) {
        let Some(s) = self.owner.upgrade() else {
            return;
        };
        if s.closed.get() || s.generation.get() != self.generation {
            return;
        }
        if ["READY", "CHAT_READY", "TOUCH_READY"].contains(&line) {
            if let Some(id) = s.timeout.borrow_mut().take() {
                id.remove();
            }
            s.status.set_label(&match self.mode{Mode::Message=>format!("Showing test message #{} on {}.",self.number,self.display),Mode::Mute=>"Click Mute for local demo state. Right-click for its menu; keyboard stays in your app.".into(),Mode::Chat=>"Switch to your app, press Super+F10 to type, then Escape to return.".into(),Mode::Ime=>"Switch to your app, press Super+F10. Escape first cancels conversion, then returns.".into(),Mode::Touch=>"Tap the touch control once to toggle its local demo mute state.".into()});
        } else if line.starts_with("MUTE ") {
            s.status.set_label(if line == "MUTE 1" {
                "Demo muted."
            } else {
                "Demo unmuted."
            });
        } else if line == "POPUP_OPEN" {
            s.status
                .set_label("Choose Mute/Unmute, or click outside to close the menu.");
        } else if line == "POPUP_DONE" {
            s.status
                .set_label("Menu closed. Right-click the mute button to reopen it.");
        } else if ![
            "ENTER ",
            "LEAVE",
            "BUTTON ",
            "SCROLL ",
            "POPUP_CONFIGURE ",
            "CHAT_",
            "IME_",
            "TOUCH_",
            "FRAME ",
        ]
        .iter()
        .any(|prefix| line.starts_with(prefix))
        {
            let text = line.chars().take(2000).collect::<String>();
            s.status.set_label(&text);
            self.last.replace(text);
        }
    }
}
fn read_line(stream: gio::DataInputStream, run: Rc<Run>) {
    let next = stream.clone();
    stream.read_line_async(
        glib::Priority::DEFAULT,
        None::<&gio::Cancellable>,
        move |result| match result {
            Ok(Some(bytes)) => {
                run.line(&String::from_utf8_lossy(&bytes));
                if run
                    .owner
                    .upgrade()
                    .is_some_and(|s| !s.closed.get() && s.generation.get() == run.generation)
                {
                    read_line(next, run);
                }
            }
            _ => {
                run.eof.set(true);
                run.finish();
            }
        },
    );
}
fn config_path() -> PathBuf {
    std::env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .unwrap_or_else(|| {
            std::env::var_os("HOME")
                .map(PathBuf::from)
                .unwrap_or_default()
                .join(".config")
        })
        .join("gnome-layer-shell-bridge/rust-demo.json")
}
fn build(app: &gtk::Application) {
    let config = config_path();
    let mut load_error = None;
    let settings = match std::fs::read(&config) {
        Ok(bytes) => match serde_json::from_slice::<Settings>(&bytes) {
            Ok(s) => s,
            Err(e) => {
                load_error = Some(format!("Could not read saved settings: {e}"));
                Settings::default()
            }
        },
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Settings::default(),
        Err(e) => {
            load_error = Some(format!("Could not read saved settings: {e}"));
            Settings::default()
        }
    };
    let window = gtk::ApplicationWindow::builder()
        .application(app)
        .title("Layer-shell bridge Rust demo")
        .default_width(480)
        .build();
    let outer = gtk::Box::new(gtk::Orientation::Vertical, 16);
    for side in [
        gtk::PositionType::Top,
        gtk::PositionType::Bottom,
        gtk::PositionType::Left,
        gtk::PositionType::Right,
    ] {
        match side {
            gtk::PositionType::Top => outer.set_margin_top(24),
            gtk::PositionType::Bottom => outer.set_margin_bottom(24),
            gtk::PositionType::Left => outer.set_margin_start(24),
            _ => outer.set_margin_end(24),
        }
    }
    window.set_child(Some(&outer));
    let title = gtk::Label::builder()
        .label("Overlay settings")
        .xalign(0.)
        .css_classes(["title-2"])
        .build();
    outer.append(&title);
    let desktop = gtk::Label::builder()
        .label(format!(
            "Desktop display: {}",
            gtk::prelude::WidgetExt::display(&window).name()
        ))
        .xalign(0.)
        .selectable(true)
        .build();
    outer.append(&desktop);
    let group = gtk::Box::new(gtk::Orientation::Vertical, 6);
    group.add_css_class("card");
    outer.append(&group);
    let entry = gtk::Entry::builder()
        .text(if settings.overlay_display.is_empty() {
            "layer-shell-bridge-0"
        } else {
            &settings.overlay_display
        })
        .hexpand(true)
        .placeholder_text("layer-shell-bridge-0")
        .build();
    let label = gtk::Label::builder()
        .label("_Overlay Wayland display")
        .use_underline(true)
        .xalign(0.)
        .mnemonic_widget(&entry)
        .build();
    group.append(&label);
    group.append(&entry);
    entry.set_tooltip_text(Some(
        "Separate Wayland socket for overlays; the main window stays on the desktop",
    ));
    let model = gtk::StringList::new(&["Follow fullscreen application"]);
    let outputs = gtk::DropDown::new(Some(model.clone()), None::<gtk::Expression>);
    let label = gtk::Label::builder()
        .label("_Output")
        .use_underline(true)
        .xalign(0.)
        .mnemonic_widget(&outputs)
        .build();
    group.append(&label);
    group.append(&outputs);
    let refresh = gtk::Button::with_label("Refresh outputs");
    refresh.set_halign(gtk::Align::Start);
    group.append(&refresh);
    let hint = gtk::Label::builder()
        .label("Saved automatically. This window stays on the desktop display.")
        .xalign(0.)
        .wrap(true)
        .css_classes(["dim-label"])
        .build();
    group.append(&hint);
    let settings_status = gtk::Label::builder()
        .xalign(0.)
        .wrap(true)
        .css_classes(["dim-label"])
        .visible(false)
        .build();
    if let Some(e) = load_error {
        settings_status.set_label(&e);
        settings_status.set_visible(true);
    }
    group.append(&settings_status);
    let message = gtk::Button::with_label("Show test message");
    message.add_css_class("suggested-action");
    message.set_halign(gtk::Align::Start);
    outer.append(&message);
    let controls = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    let chat = gtk::Button::with_label("Show chat");
    let mute = gtk::Button::with_label("Show mute button");
    let dismiss = gtk::Button::with_label("Dismiss overlay");
    for b in [&chat, &mute, &dismiss] {
        controls.append(b);
    }
    outer.append(&controls);
    let inputs = gtk::Box::new(gtk::Orientation::Horizontal, 8);
    let ime = gtk::Button::with_label("Chat with input method");
    let touch = gtk::Button::with_label("Show touch control");
    inputs.append(&ime);
    inputs.append(&touch);
    outer.append(&inputs);
    let status = gtk::Label::builder()
        .label("Send a message to test the overlay. It disappears after three seconds.")
        .xalign(0.)
        .wrap(true)
        .selectable(true)
        .build();
    outer.append(&status);
    let renderer = std::env::current_exe()
        .unwrap_or_else(|_| PathBuf::from("rust-demo"))
        .with_file_name("rust-demo-overlay");
    let s = Rc::new(Controller {
        entry,
        outputs,
        model,
        names: RefCell::new(vec![String::new()]),
        output: RefCell::new(settings.overlay_output),
        status,
        settings_status,
        process: RefCell::new(None),
        refresh_process: RefCell::new(None),
        timeout: RefCell::new(None),
        save_timeout: RefCell::new(None),
        generation: Cell::new(0),
        refresh_generation: Cell::new(0),
        counter: Cell::new(0),
        closed: Cell::new(false),
        renderer,
        config,
    });
    for (b, mode) in [
        (message, Mode::Message),
        (mute, Mode::Mute),
        (chat, Mode::Chat),
        (ime, Mode::Ime),
        (touch, Mode::Touch),
    ] {
        let weak = Rc::downgrade(&s);
        b.connect_clicked(move |_| {
            if let Some(s) = weak.upgrade() {
                s.start(mode);
            }
        });
    }
    let weak = Rc::downgrade(&s);
    dismiss.connect_clicked(move |_| {
        if let Some(s) = weak.upgrade() {
            s.stop();
            s.status.set_label("Overlay dismissed.");
        }
    });
    let weak = Rc::downgrade(&s);
    refresh.connect_clicked(move |_| {
        if let Some(s) = weak.upgrade() {
            s.refresh();
        }
    });
    let weak = Rc::downgrade(&s);
    s.entry.connect_changed(move |_| {
        if let Some(s) = weak.upgrade() {
            s.schedule_save();
        }
    });
    let weak = Rc::downgrade(&s);
    s.entry.connect_activate(move |_| {
        if let Some(s) = weak.upgrade() {
            s.start(Mode::Message);
        }
    });
    let weak = Rc::downgrade(&s);
    s.outputs.connect_selected_notify(move |selector| {
        if let Some(s) = weak.upgrade() {
            let selected = selector.selected() as usize;
            let name = s.names.borrow().get(selected).cloned();
            if let Some(name) = name {
                s.output.replace(name);
                s.schedule_save();
            }
        }
    });
    s.refresh();
    window.connect_close_request(move |_| {
        s.closed.set(true);
        s.stop();
        if let Some(p) = s.refresh_process.borrow_mut().take() {
            p.force_exit();
        }
        s.save();
        glib::Propagation::Proceed
    });
    window.present();
}
pub fn run() {
    let app = gtk::Application::builder()
        .application_id("org.example.LayerShellBridgeRustDemo")
        .flags(gio::ApplicationFlags::NON_UNIQUE)
        .build();
    app.connect_activate(build);
    app.run();
}
