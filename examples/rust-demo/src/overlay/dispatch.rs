use super::*;
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc,
};
use wayland_client::{
    delegate_noop,
    protocol::{
        wl_buffer, wl_callback, wl_compositor, wl_keyboard, wl_output, wl_pointer, wl_region,
        wl_registry, wl_seat, wl_shm, wl_shm_pool, wl_surface, wl_touch,
    },
    Dispatch, WEnum,
};
use wayland_protocols::{
    wp::{
        fractional_scale::v1::client::{wp_fractional_scale_manager_v1, wp_fractional_scale_v1},
        text_input::zv3::client::{zwp_text_input_manager_v3, zwp_text_input_v3},
        viewporter::client::{wp_viewport, wp_viewporter},
    },
    xdg::shell::client::{xdg_popup, xdg_positioner, xdg_surface, xdg_wm_base},
};
impl Dispatch<wl_registry::WlRegistry, ()> for App {
    fn event(
        s: &mut Self,
        r: &wl_registry::WlRegistry,
        e: wl_registry::Event,
        _: &(),
        _: &Connection,
        q: &QueueHandle<Self>,
    ) {
        if let wl_registry::Event::Global {
            name,
            interface,
            version,
        } = e
        {
            match interface.as_str() {
                "wl_compositor" => s.compositor = Some(r.bind(name, version.min(4), q, ())),
                "wl_shm" => s.shm = Some(r.bind(name, 1, q, ())),
                "zwlr_layer_shell_v1" => s.shell = Some(r.bind(name, version.min(4), q, ())),
                "wl_output" if s.outputs.len() < 16 => {
                    s.outputs
                        .push((r.bind(name, version.min(4), q, ()), String::new(), 1))
                }
                "wl_seat" if matches!(s.options.mode, Mode::Mute | Mode::Touch | Mode::Chat) => {
                    s.seat = Some(r.bind(name, version.min(5), q, ()))
                }
                "wp_fractional_scale_manager_v1" => {
                    s.fractional_manager = Some(r.bind(name, 1, q, ()))
                }
                "wp_viewporter" => s.viewporter = Some(r.bind(name, 1, q, ())),
                "xdg_wm_base" if s.options.mode == Mode::Mute => {
                    s.wm = Some(r.bind(name, version.min(3), q, ()))
                }
                "zwp_text_input_manager_v3" if s.options.ime => {
                    s.text_manager = Some(r.bind(name, 1, q, ()))
                }
                _ => {}
            }
        }
    }
}
impl Dispatch<wl_callback::WlCallback, Arc<AtomicBool>> for App {
    fn event(
        _: &mut Self,
        _: &wl_callback::WlCallback,
        _: wl_callback::Event,
        done: &Arc<AtomicBool>,
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        done.store(true, Ordering::Relaxed);
    }
}
impl Dispatch<wl_output::WlOutput, ()> for App {
    fn event(
        s: &mut Self,
        o: &WlOutput,
        e: wl_output::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let Some((_, name, scale)) = s.outputs.iter_mut().find(|(out, _, _)| out == o) {
            match e {
                wl_output::Event::Name { name: n } => *name = n,
                wl_output::Event::Scale { factor } => *scale = factor.clamp(1, 8),
                _ => {}
            }
        }
    }
}
impl Dispatch<ZwlrLayerSurfaceV1, ()> for App {
    fn event(
        s: &mut Self,
        l: &ZwlrLayerSurfaceV1,
        e: zwlr_layer_surface_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match e {
            zwlr_layer_surface_v1::Event::Configure {
                serial,
                width,
                height,
            } => {
                l.ack_configure(serial);
                if width > 0 {
                    s.width = width;
                }
                if height > 0 {
                    s.height = height;
                }
                s.configured = true;
                s.dirty = true;
            }
            zwlr_layer_surface_v1::Event::Closed => s.closed = true,
            _ => {}
        }
    }
}
impl Dispatch<wp_fractional_scale_v1::WpFractionalScaleV1, ()> for App {
    fn event(
        s: &mut Self,
        f: &WpFractionalScaleV1,
        e: wp_fractional_scale_v1::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let wp_fractional_scale_v1::Event::PreferredScale { scale } = e {
            if !(120..=960).contains(&scale) {
                s.fail("Invalid fractional scale");
                return;
            }
            if s.menu.fractional.as_ref() == Some(f) {
                s.menu.scale = scale;
                s.menu.dirty = true;
            } else if s.scale != scale {
                s.scale = scale;
                s.dirty = true;
            }
        }
    }
}
impl Dispatch<wl_surface::WlSurface, ()> for App {
    fn event(
        s: &mut Self,
        surface: &WlSurface,
        e: wl_surface::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if s.fractional.is_none() && s.surface.as_ref() == Some(surface) {
            if let wl_surface::Event::Enter { output } = e {
                if let Some((_, _, factor)) = s.outputs.iter().find(|(o, _, _)| o == &output) {
                    s.scale = (*factor as u32) * 120;
                    surface.set_buffer_scale(*factor);
                    s.dirty = true;
                }
            }
        }
    }
}
impl Dispatch<wl_buffer::WlBuffer, ()> for App {
    fn event(
        s: &mut Self,
        b: &WlBuffer,
        _: wl_buffer::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        for frame in [&mut s.frame, &mut s.menu.frame, &mut s.cursor_frame]
            .into_iter()
            .flatten()
        {
            if &frame.buffer == b {
                frame.busy = false;
            }
        }
    }
}
impl Dispatch<wl_seat::WlSeat, ()> for App {
    fn event(
        s: &mut Self,
        seat: &WlSeat,
        e: wl_seat::Event,
        _: &(),
        _: &Connection,
        q: &QueueHandle<Self>,
    ) {
        if let wl_seat::Event::Capabilities {
            capabilities: WEnum::Value(caps),
        } = e
        {
            if s.options.mode == Mode::Mute {
                if caps.contains(wl_seat::Capability::Pointer) {
                    if s.pointer.is_none() {
                        s.pointer = Some(seat.get_pointer(q, ()));
                    }
                } else if let Some(p) = s.pointer.take() {
                    p.release();
                    s.pressed = false;
                    s.close_menu();
                }
            }
            if s.options.mode == Mode::Chat {
                if caps.contains(wl_seat::Capability::Keyboard) {
                    if s.keyboard.is_none() {
                        s.keyboard = Some(seat.get_keyboard(q, ()));
                    }
                } else if let Some(k) = s.keyboard.take() {
                    k.release();
                    s.text.focused = false;
                    s.text.leave();
                    s.repeat = None;
                    s.dirty = true;
                }
            }
            if s.options.mode == Mode::Touch {
                if caps.contains(wl_seat::Capability::Touch) {
                    if s.touch.is_none() {
                        s.touch = Some(seat.get_touch(q, ()));
                    }
                } else if let Some(t) = s.touch.take() {
                    t.release();
                    s.contacts.fill(Contact::default());
                }
            }
        }
    }
}
impl Dispatch<wl_pointer::WlPointer, ()> for App {
    fn event(
        s: &mut Self,
        p: &WlPointer,
        e: wl_pointer::Event,
        _: &(),
        _: &Connection,
        q: &QueueHandle<Self>,
    ) {
        match e {
            wl_pointer::Event::Enter {
                serial,
                surface,
                surface_x,
                surface_y,
            } => {
                s.entered = Some(surface);
                s.x = surface_x;
                s.y = surface_y;
                p.set_cursor(serial, s.cursor.as_ref(), 2, 2);
                println!("ENTER {serial} {:.2} {:.2}", s.x, s.y);
            }
            wl_pointer::Event::Leave { .. } => {
                s.entered = None;
                s.pressed = false;
                println!("LEAVE");
            }
            wl_pointer::Event::Motion {
                surface_x,
                surface_y,
                ..
            } => {
                s.x = surface_x;
                s.y = surface_y;
            }
            wl_pointer::Event::Button {
                serial,
                button,
                state: WEnum::Value(state),
                ..
            } => {
                let down = state == wl_pointer::ButtonState::Pressed;
                println!("BUTTON {serial} {button} {}", u8::from(down));
                if button == 0x111 && down && s.entered == s.surface {
                    s.open_menu(serial, q);
                    return;
                }
                if s.entered == s.menu.surface && s.menu.popup.is_some() {
                    if button == 0x110 {
                        if down {
                            s.menu.pressed = true;
                        } else if s.menu.pressed {
                            if s.x >= 0.
                                && s.x < f64::from(s.menu.width)
                                && s.y >= 0.
                                && s.y < f64::from(s.menu.height) / 2.
                            {
                                s.toggle();
                            }
                            s.close_menu();
                        }
                    }
                    return;
                }
                if s.menu.popup.is_some() {
                    return;
                }
                if button == 0x110 {
                    let inside = Self::inside(s.x, s.y);
                    if down {
                        s.pressed = inside;
                    } else {
                        if s.pressed && inside {
                            s.toggle();
                        }
                        s.pressed = false;
                    }
                }
            }
            wl_pointer::Event::Axis { axis, value, .. } => {
                let n = match axis {
                    WEnum::Value(wl_pointer::Axis::VerticalScroll) => 0,
                    _ => 1,
                };
                println!("SCROLL {n} {value:.2}");
            }
            _ => {}
        }
    }
}
impl Dispatch<wl_keyboard::WlKeyboard, ()> for App {
    fn event(
        s: &mut Self,
        _: &WlKeyboard,
        e: wl_keyboard::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match e {
            wl_keyboard::Event::Keymap {
                format: WEnum::Value(wl_keyboard::KeymapFormat::XkbV1),
                fd,
                size,
            } => match s.xkb.as_mut().unwrap().load_fd(fd, size) {
                Ok(layouts) => println!("CHAT_KEYMAP {size} {layouts}"),
                Err(e) => s.fail(e),
            },
            wl_keyboard::Event::RepeatInfo { rate, delay } => {
                s.rate = rate.clamp(0, 1000);
                s.delay = delay.max(0);
                println!("CHAT_REPEAT_INFO {rate} {delay}");
            }
            wl_keyboard::Event::Enter { .. } => {
                s.text.focused = true;
                s.dirty = true;
                println!("CHAT_FOCUS_IN");
            }
            wl_keyboard::Event::Leave { .. } => {
                s.text.focused = false;
                s.repeat = None;
                s.xkb.as_mut().unwrap().reset();
                s.dirty = true;
                println!("CHAT_FOCUS_OUT");
            }
            wl_keyboard::Event::Modifiers {
                mods_depressed,
                mods_latched,
                mods_locked,
                group,
                ..
            } => {
                s.xkb
                    .as_mut()
                    .unwrap()
                    .modifiers(mods_depressed, mods_latched, mods_locked, group);
                println!("CHAT_MODIFIERS {mods_depressed} {mods_latched} {mods_locked} {group}");
            }
            wl_keyboard::Event::Key {
                key,
                state: WEnum::Value(state),
                ..
            } => {
                let down = state == wl_keyboard::KeyState::Pressed;
                println!("CHAT_KEY_{} {key}", if down { "DOWN" } else { "UP" });
                if down {
                    s.edit(key);
                    if s.rate > 0 && s.xkb.as_ref().unwrap().repeats(key) {
                        s.repeat =
                            Some((key, Instant::now() + Duration::from_millis(s.delay as u64)));
                    }
                } else if s.repeat.is_some_and(|(code, _)| code == key) {
                    s.repeat = None;
                }
            }
            _ => {}
        }
    }
}
impl Dispatch<zwp_text_input_v3::ZwpTextInputV3, ()> for App {
    fn event(
        s: &mut Self,
        t: &ZwpTextInputV3,
        e: zwp_text_input_v3::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match e {
            zwp_text_input_v3::Event::Enter { .. } => {
                s.text.active = true;
                t.enable();
                s.ime_state();
                println!("IME_ENTER");
            }
            zwp_text_input_v3::Event::Leave { .. } => {
                s.text.leave();
                s.dirty = true;
                println!("IME_LEAVE");
            }
            zwp_text_input_v3::Event::PreeditString {
                text,
                cursor_begin,
                cursor_end,
            } => {
                let value = text.unwrap_or_default();
                if value.len() <= 4000 {
                    s.text.pending_preedit = Some((value.clone(), cursor_begin, cursor_end));
                    println!("IME_PREEDIT {value}");
                }
            }
            zwp_text_input_v3::Event::CommitString { text } => {
                let value = text.unwrap_or_default();
                if value.len() <= 4000 {
                    s.text.pending_commit = Some(value.clone());
                    println!("IME_COMMIT {value}");
                }
            }
            zwp_text_input_v3::Event::DeleteSurroundingText {
                before_length,
                after_length,
            } => s.text.deletion = (before_length, after_length),
            zwp_text_input_v3::Event::Done { serial } => {
                s.text.done();
                s.dirty = true;
                println!("IME_DONE {serial} TEXT {}", s.text.value);
                if serial == s.text.serial {
                    s.ime_state();
                }
            }
            _ => {}
        }
    }
}
impl Dispatch<wl_touch::WlTouch, ()> for App {
    fn event(
        s: &mut Self,
        _: &WlTouch,
        e: wl_touch::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match e {
            wl_touch::Event::Down { id, x, y, .. } => {
                if let Some(c) = usize::try_from(id).ok().and_then(|i| s.contacts.get_mut(i)) {
                    *c = Contact {
                        active: true,
                        inside: Self::inside(x, y),
                    };
                    println!("TOUCH_DOWN {id} {x:.2} {y:.2}");
                }
            }
            wl_touch::Event::Motion { id, x, y, .. } => {
                if let Some(c) = usize::try_from(id).ok().and_then(|i| s.contacts.get_mut(i)) {
                    c.inside &= Self::inside(x, y);
                    println!("TOUCH_MOTION {id} {x:.2} {y:.2}");
                }
            }
            wl_touch::Event::Up { id, .. } => {
                if let Some(c) = usize::try_from(id).ok().and_then(|i| s.contacts.get_mut(i)) {
                    let toggle = c.active && c.inside;
                    c.active = false;
                    if toggle {
                        s.toggle();
                    }
                    println!("TOUCH_UP {id}");
                }
            }
            wl_touch::Event::Cancel => {
                s.contacts.fill(Contact::default());
                println!("TOUCH_CANCEL");
            }
            _ => {}
        }
    }
}
impl Dispatch<xdg_wm_base::XdgWmBase, ()> for App {
    fn event(
        _: &mut Self,
        w: &XdgWmBase,
        e: xdg_wm_base::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_wm_base::Event::Ping { serial } = e {
            w.pong(serial);
        }
    }
}
impl Dispatch<xdg_surface::XdgSurface, ()> for App {
    fn event(
        s: &mut Self,
        x: &XdgSurface,
        e: xdg_surface::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        if let xdg_surface::Event::Configure { serial } = e {
            x.ack_configure(serial);
            s.menu.configured = true;
            s.menu.dirty = true;
        }
    }
}
impl Dispatch<xdg_popup::XdgPopup, ()> for App {
    fn event(
        s: &mut Self,
        _: &XdgPopup,
        e: xdg_popup::Event,
        _: &(),
        _: &Connection,
        _: &QueueHandle<Self>,
    ) {
        match e {
            xdg_popup::Event::Configure {
                x,
                y,
                width,
                height,
            } => {
                s.menu.width = width;
                s.menu.height = height;
                s.menu.dirty = true;
                println!("POPUP_CONFIGURE {x} {y} {width} {height}");
            }
            xdg_popup::Event::PopupDone => s.close_menu(),
            _ => {}
        }
    }
}
delegate_noop!(App: ignore wl_compositor::WlCompositor);
delegate_noop!(App: ignore wl_shm::WlShm);
delegate_noop!(App: ignore wl_shm_pool::WlShmPool);
delegate_noop!(App: ignore wl_region::WlRegion);
delegate_noop!(App: ignore ZwlrLayerShellV1);
delegate_noop!(App: ignore wp_fractional_scale_manager_v1::WpFractionalScaleManagerV1);
delegate_noop!(App: ignore wp_viewporter::WpViewporter);
delegate_noop!(App: ignore wp_viewport::WpViewport);
delegate_noop!(App: ignore zwp_text_input_manager_v3::ZwpTextInputManagerV3);
delegate_noop!(App: ignore xdg_positioner::XdgPositioner);
