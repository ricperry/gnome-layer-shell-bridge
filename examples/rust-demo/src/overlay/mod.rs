//! A separate, fully Rust Wayland client. The GTK controller stays on Mutter.
mod dispatch;
mod popup;
use crate::{
    args::{Mode, Options},
    draw,
    keyboard::{Edit, Keyboard},
    text::Text,
};
use memmap2::MmapMut;
use std::{
    io::{self, Write},
    os::fd::{AsFd, AsRawFd},
    time::{Duration, Instant},
};
use wayland_client::{
    protocol::{
        wl_buffer::WlBuffer, wl_compositor::WlCompositor, wl_keyboard::WlKeyboard,
        wl_output::WlOutput, wl_pointer::WlPointer, wl_seat::WlSeat, wl_shm::WlShm,
        wl_surface::WlSurface, wl_touch::WlTouch,
    },
    Connection, EventQueue, QueueHandle,
};
use wayland_protocols::{
    wp::{
        fractional_scale::v1::client::{
            wp_fractional_scale_manager_v1::WpFractionalScaleManagerV1,
            wp_fractional_scale_v1::WpFractionalScaleV1,
        },
        text_input::zv3::client::{
            zwp_text_input_manager_v3::ZwpTextInputManagerV3, zwp_text_input_v3::ZwpTextInputV3,
        },
        viewporter::client::{wp_viewport::WpViewport, wp_viewporter::WpViewporter},
    },
    xdg::shell::client::{xdg_popup::XdgPopup, xdg_surface::XdgSurface, xdg_wm_base::XdgWmBase},
};
use wayland_protocols_wlr::layer_shell::v1::client::{
    zwlr_layer_shell_v1::{self, ZwlrLayerShellV1},
    zwlr_layer_surface_v1::{self, ZwlrLayerSurfaceV1},
};
pub(super) struct Frame {
    buffer: WlBuffer,
    pixels: MmapMut,
    width: i32,
    height: i32,
    busy: bool,
}
impl Frame {
    fn new(shm: &WlShm, qh: &QueueHandle<App>, w: i32, h: i32) -> Result<Self, String> {
        let file = tempfile::tempfile().map_err(|e| e.to_string())?;
        let size = (w * h * 4) as usize;
        file.set_len(size as u64).map_err(|e| e.to_string())?;
        // SAFETY: owned anonymous file has exactly size bytes; Frame outlives all accesses and busy buffers are never rewritten.
        let pixels = unsafe { MmapMut::map_mut(&file) }.map_err(|e| e.to_string())?;
        let pool = shm.create_pool(file.as_fd(), size as i32, qh, ());
        let buffer = pool.create_buffer(
            0,
            w,
            h,
            w * 4,
            wayland_client::protocol::wl_shm::Format::Argb8888,
            qh,
            (),
        );
        pool.destroy();
        Ok(Self {
            buffer,
            pixels,
            width: w,
            height: h,
            busy: false,
        })
    }
    fn upload(&mut self, image: &mut cairo::ImageSurface) -> Result<(), String> {
        let data = image.data().map_err(|e| e.to_string())?;
        self.pixels.copy_from_slice(&data);
        Ok(())
    }
}
impl Drop for Frame {
    fn drop(&mut self) {
        self.buffer.destroy();
    }
}
#[derive(Default)]
pub(super) struct Menu {
    surface: Option<WlSurface>,
    xdg: Option<XdgSurface>,
    popup: Option<XdgPopup>,
    viewport: Option<WpViewport>,
    fractional: Option<WpFractionalScaleV1>,
    frame: Option<Frame>,
    width: i32,
    height: i32,
    dirty: bool,
    configured: bool,
    opened: bool,
    pressed: bool,
    scale: u32,
}
#[derive(Default, Clone, Copy)]
pub(super) struct Contact {
    active: bool,
    inside: bool,
}
pub(super) struct App {
    options: Options,
    compositor: Option<WlCompositor>,
    shm: Option<WlShm>,
    shell: Option<ZwlrLayerShellV1>,
    seat: Option<WlSeat>,
    pointer: Option<WlPointer>,
    keyboard: Option<WlKeyboard>,
    touch: Option<WlTouch>,
    wm: Option<XdgWmBase>,
    outputs: Vec<(WlOutput, String, i32)>,
    fractional_manager: Option<WpFractionalScaleManagerV1>,
    viewporter: Option<WpViewporter>,
    text_manager: Option<ZwpTextInputManagerV3>,
    text_input: Option<ZwpTextInputV3>,
    surface: Option<WlSurface>,
    layer: Option<ZwlrLayerSurfaceV1>,
    viewport: Option<WpViewport>,
    fractional: Option<WpFractionalScaleV1>,
    cursor: Option<WlSurface>,
    cursor_frame: Option<Frame>,
    frame: Option<Frame>,
    menu: Menu,
    width: u32,
    height: u32,
    scale: u32,
    configured: bool,
    closed: bool,
    dirty: bool,
    muted: bool,
    pressed: bool,
    x: f64,
    y: f64,
    entered: Option<WlSurface>,
    contacts: [Contact; 32],
    text: Text,
    xkb: Option<Keyboard>,
    rate: i32,
    delay: i32,
    repeat: Option<(u32, Instant)>,
    error: Option<String>,
}
impl App {
    fn new(options: Options) -> Result<Self, String> {
        let xkb = if options.mode == Mode::Chat {
            Some(Keyboard::new()?)
        } else {
            None
        };
        Ok(Self {
            options,
            compositor: None,
            shm: None,
            shell: None,
            seat: None,
            pointer: None,
            keyboard: None,
            touch: None,
            wm: None,
            outputs: vec![],
            fractional_manager: None,
            viewporter: None,
            text_manager: None,
            text_input: None,
            surface: None,
            layer: None,
            viewport: None,
            fractional: None,
            cursor: None,
            cursor_frame: None,
            frame: None,
            menu: Menu::default(),
            width: 0,
            height: 0,
            scale: 120,
            configured: false,
            closed: false,
            dirty: true,
            muted: false,
            pressed: false,
            x: 0.,
            y: 0.,
            entered: None,
            contacts: [Contact::default(); 32],
            text: Text::default(),
            xkb,
            rate: 0,
            delay: 0,
            repeat: None,
            error: None,
        })
    }
    fn fail(&mut self, e: impl ToString) {
        self.error = Some(e.to_string());
        self.closed = true;
    }
    fn toggle(&mut self) {
        self.muted = !self.muted;
        self.dirty = true;
        println!("MUTE {}", u8::from(self.muted));
    }
    fn inside(x: f64, y: f64) -> bool {
        (16.0..184.0).contains(&x) && (16.0..64.0).contains(&y)
    }
    fn edit(&mut self, code: u32) {
        if !self.text.focused {
            return;
        }
        if let Some(edit) = self.xkb.as_mut().and_then(|k| k.text(code)) {
            match edit {
                Edit::Backspace => self.text.backspace(),
                Edit::Submit => {
                    println!("CHAT_SUBMIT {}", self.text.value);
                    self.text.value.clear();
                }
                Edit::Insert(s) => self.text.insert(&s),
            }
        }
        self.dirty = true;
        println!("CHAT_TEXT {}", self.text.value);
        if self.text.active {
            if let Some(t) = &self.text_input {
                t.set_text_change_cause(wayland_protocols::wp::text_input::zv3::client::zwp_text_input_v3::ChangeCause::Other);
            }
            self.ime_state();
        }
    }
    fn ime_state(&mut self) {
        if !self.text.active {
            return;
        }
        if let Some(t) = &self.text_input {
            let n = self.text.value.len() as i32;
            t.set_surrounding_text(self.text.value.clone(), n, n);
            t.set_content_type(wayland_protocols::wp::text_input::zv3::client::zwp_text_input_v3::ContentHint::empty(),wayland_protocols::wp::text_input::zv3::client::zwp_text_input_v3::ContentPurpose::Normal);
            let [x, y, w, h] = self.text.caret;
            t.set_cursor_rectangle(x, y, w.max(1), h.max(26));
            t.commit();
            self.text.serial = self.text.serial.wrapping_add(1);
            self.text.caret_dirty = false;
        }
    }
    fn setup(&mut self, qh: &QueueHandle<Self>) -> Result<(), String> {
        let compositor = self
            .compositor
            .as_ref()
            .ok_or("Display does not provide wl_compositor")?;
        let shell = self
            .shell
            .as_ref()
            .ok_or("Display lacks layer-shell; select the overlay display")?;
        self.shm
            .as_ref()
            .ok_or("Display does not provide shared memory")?;
        if matches!(self.options.mode, Mode::Mute | Mode::Touch | Mode::Chat) && self.seat.is_none()
        {
            return Err("Display does not provide an interactive seat".into());
        }
        let selected = if let Some(name) = &self.options.output {
            Some(
                &self
                    .outputs
                    .iter()
                    .find(|(_, n, _)| n == name)
                    .ok_or_else(|| {
                        format!(
                            "Output '{name}' is unavailable. Reconnect or select another output."
                        )
                    })?
                    .0,
            )
        } else {
            None
        };
        let surface = compositor.create_surface(qh, ());
        let layer = shell.get_layer_surface(
            &surface,
            selected,
            zwlr_layer_shell_v1::Layer::Overlay,
            "bridge-demo".into(),
            qh,
            (),
        );
        if let (Some(m), Some(v)) = (&self.fractional_manager, &self.viewporter) {
            self.fractional = Some(m.get_fractional_scale(&surface, qh, ()));
            self.viewport = Some(v.get_viewport(&surface, qh, ()));
        }
        let region = compositor.create_region(qh, ());
        if matches!(self.options.mode, Mode::Mute | Mode::Touch) {
            region.add(16, 16, 168, 48);
        }
        surface.set_input_region(Some(&region));
        region.destroy();
        let button = matches!(self.options.mode, Mode::Mute | Mode::Touch);
        let (w, h) = if button { (200, 80) } else { (420, 112) };
        self.width = w;
        self.height = h;
        layer.set_size(w, h);
        let anchor = if let Some(e) = &self.options.edge {
            let a = if e.starts_with("top") {
                zwlr_layer_surface_v1::Anchor::Top
            } else {
                zwlr_layer_surface_v1::Anchor::Bottom
            };
            a | if e.ends_with("left") {
                zwlr_layer_surface_v1::Anchor::Left
            } else {
                zwlr_layer_surface_v1::Anchor::Right
            }
        } else if button {
            zwlr_layer_surface_v1::Anchor::empty()
        } else {
            zwlr_layer_surface_v1::Anchor::Top
        };
        layer.set_anchor(anchor);
        layer.set_margin(if button { 0 } else { 56 }, 0, 0, 0);
        layer.set_exclusive_zone(-1);
        layer.set_keyboard_interactivity(if self.options.mode == Mode::Chat {
            zwlr_layer_surface_v1::KeyboardInteractivity::OnDemand
        } else {
            zwlr_layer_surface_v1::KeyboardInteractivity::None
        });
        if self.options.ime {
            let manager = self
                .text_manager
                .as_ref()
                .ok_or("Display does not provide text-input-v3")?;
            self.text_input = Some(manager.get_text_input(self.seat.as_ref().unwrap(), qh, ()));
        }
        self.surface = Some(surface.clone());
        self.layer = Some(layer);
        surface.commit();
        Ok(())
    }
    fn render(&mut self, qh: &QueueHandle<Self>) -> Result<(), String> {
        if self.configured && self.dirty && !self.frame.as_ref().is_some_and(|f| f.busy) {
            let mut image = draw::image(
                &self.options,
                &mut self.text,
                self.muted,
                self.width,
                self.height,
                self.scale,
            )?;
            let (w, h) = (image.width(), image.height());
            if !self
                .frame
                .as_ref()
                .is_some_and(|f| f.width == w && f.height == h)
            {
                self.frame = Some(Frame::new(self.shm.as_ref().unwrap(), qh, w, h)?);
            }
            let frame = self.frame.as_mut().unwrap();
            frame.upload(&mut image)?;
            if let Some(v) = &self.viewport {
                v.set_destination(self.width as i32, self.height as i32);
            }
            let s = self.surface.as_ref().unwrap();
            s.attach(Some(&frame.buffer), 0, 0);
            s.damage_buffer(0, 0, w, h);
            s.commit();
            frame.busy = true;
            self.dirty = false;
            if std::env::var_os("BRIDGE_DEMO_REPORT_FRAMES").is_some() {
                eprintln!(
                    "FRAME logical={}x{} native={}x{} scale120={}",
                    self.width, self.height, w, h, self.scale
                );
            }
        }
        self.render_menu(qh)?;
        if self.text.caret_dirty {
            self.ime_state();
        }
        Ok(())
    }
    fn create_cursor(&mut self, qh: &QueueHandle<Self>) -> Result<(), String> {
        let mut frame = Frame::new(self.shm.as_ref().unwrap(), qh, 16, 16)?;
        for y in 0..16usize {
            for x in 0..16usize {
                let pixel: u32 = if x >= 2 && y >= 2 && x <= y && x < 12 {
                    0xffffffff
                } else {
                    0
                };
                frame.pixels[(y * 16 + x) * 4..(y * 16 + x + 1) * 4]
                    .copy_from_slice(&pixel.to_ne_bytes());
            }
        }
        let cursor = self.compositor.as_ref().unwrap().create_surface(qh, ());
        cursor.attach(Some(&frame.buffer), 0, 0);
        cursor.commit();
        self.cursor = Some(cursor);
        self.cursor_frame = Some(frame);
        Ok(())
    }
}
// prepare_read integrates the connection with a bounded deadline, not a polling timer.
fn dispatch(
    queue: &mut EventQueue<App>,
    app: &mut App,
    connection: &Connection,
    deadline: Instant,
) -> Result<(), String> {
    if queue.dispatch_pending(app).map_err(|e| e.to_string())? > 0 {
        return Ok(());
    }
    let Some(guard) = queue.prepare_read() else {
        return Ok(());
    };
    let output = match connection.flush() {
        Ok(()) => false,
        Err(wayland_client::backend::WaylandError::Io(e))
            if e.kind() == io::ErrorKind::WouldBlock =>
        {
            true
        }
        Err(e) => return Err(e.to_string()),
    };
    let ms = deadline
        .saturating_duration_since(Instant::now())
        .as_millis()
        .min(i32::MAX as u128) as i32;
    let mut fd = libc::pollfd {
        fd: connection.as_fd().as_raw_fd(),
        events: libc::POLLIN | if output { libc::POLLOUT } else { 0 },
        revents: 0,
    };
    // SAFETY: fd points to exactly one initialized pollfd; it borrows the live connection.
    let n = unsafe { libc::poll(&mut fd, 1, ms) };
    if n < 0 {
        let e = io::Error::last_os_error();
        if e.kind() != io::ErrorKind::Interrupted {
            return Err(e.to_string());
        }
        return Ok(());
    }
    if fd.revents & libc::POLLIN != 0 {
        guard.read().map_err(|e| e.to_string())?;
    } else {
        drop(guard);
    }
    if fd.revents & (libc::POLLERR | libc::POLLHUP | libc::POLLNVAL) != 0 {
        return Err("Overlay display disconnected".into());
    }
    queue.dispatch_pending(app).map_err(|e| e.to_string())?;
    Ok(())
}
pub fn run(options: Options) -> Result<(), String> {
    let conn = Connection::from_socket(options.connect()?).map_err(|e| e.to_string())?;
    let mut queue = conn.new_event_queue();
    let qh = queue.handle();
    let mut app = App::new(options)?;
    let _registry = conn.display().get_registry(&qh, ());
    // Two sync barriers discover globals and output names without unbounded roundtrip().
    for _ in 0..2 {
        let done = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let _sync = conn.display().sync(&qh, done.clone());
        let until = Instant::now() + Duration::from_secs(5);
        while !done.load(std::sync::atomic::Ordering::Relaxed) {
            if Instant::now() >= until {
                return Err("Overlay display did not respond during discovery".into());
            }
            dispatch(&mut queue, &mut app, &conn, until)?;
        }
    }
    if app.options.mode == Mode::List {
        let mut out = io::stdout().lock();
        for (_, name, _) in &app.outputs {
            if !name.is_empty() {
                out.write_all(name.as_bytes())
                    .and_then(|()| out.write_all(&[0]))
                    .map_err(|e| e.to_string())?;
            }
        }
        return Ok(());
    }
    app.setup(&qh)?;
    let until = Instant::now() + Duration::from_secs(5);
    while !app.configured && !app.closed {
        if Instant::now() >= until {
            return Err("Overlay display did not configure a surface".into());
        }
        dispatch(&mut queue, &mut app, &conn, until)?;
    }
    if app.closed {
        return Err(app
            .error
            .unwrap_or_else(|| "Overlay closed before configuration".into()));
    }
    if app.options.mode == Mode::Mute {
        app.create_cursor(&qh)?;
    }
    app.render(&qh)?;
    conn.flush().map_err(|e| e.to_string())?;
    println!(
        "{}",
        match app.options.mode {
            Mode::Chat => "CHAT_READY",
            Mode::Touch => "TOUCH_READY",
            _ => "READY",
        }
    );
    let deadline = Instant::now()
        + Duration::from_secs(if app.options.mode == Mode::Notification {
            3
        } else {
            600
        });
    while !app.closed && Instant::now() < deadline {
        if let Some((code, next)) = app.repeat {
            if Instant::now() >= next {
                app.edit(code);
                app.repeat = Some((
                    code,
                    Instant::now() + Duration::from_millis((1000 / app.rate.max(1)) as u64),
                ));
            }
        }
        app.render(&qh)?;
        let next = app.repeat.map_or(deadline, |(_, when)| when.min(deadline));
        dispatch(&mut queue, &mut app, &conn, next)?;
    }
    app.close_menu();
    if let Some(e) = app.error {
        return Err(e);
    }
    Ok(())
}
