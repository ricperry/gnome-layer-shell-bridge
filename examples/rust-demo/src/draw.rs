//! CPU-rendered ARGB8888, with Pango font fallback and byte-indexed preedit.
use crate::{
    args::{Mode, Options},
    text::Text,
};
use cairo::{Context, Format, ImageSurface};
use pango::{FontDescription, Layout};
fn layout(cr: &Context, text: &str, size: f64) -> Layout {
    let l = pangocairo::functions::create_layout(cr);
    let mut font = FontDescription::from_string("Sans");
    font.set_absolute_size(size * f64::from(pango::SCALE));
    l.set_font_description(Some(&font));
    l.set_text(text);
    l
}
fn show(cr: &Context, l: &Layout, x: f64, y: f64) {
    cr.move_to(x, y);
    pangocairo::functions::show_layout(cr, l);
}
fn centered(cr: &Context, text: &str, size: f64, x: f64, y: f64) {
    cr.select_font_face(
        "sans-serif",
        cairo::FontSlant::Normal,
        cairo::FontWeight::Bold,
    );
    cr.set_font_size(size);
    if let Ok(ext) = cr.text_extents(text) {
        cr.move_to(
            x - ext.width() / 2. - ext.x_bearing(),
            y - ext.height() / 2. - ext.y_bearing(),
        );
        let _ = cr.show_text(text);
    }
}
pub fn dimensions(w: u32, h: u32, scale: u32) -> Result<(i32, i32), String> {
    let pw = (u64::from(w) * u64::from(scale) + 60) / 120;
    let ph = (u64::from(h) * u64::from(scale) + 60) / 120;
    if pw == 0 || ph == 0 || pw > 4096 || ph > 4096 || pw * ph * 4 > 16 * 1024 * 1024 {
        return Err("Overlay buffer exceeds bridge limits".into());
    }
    Ok((pw as i32, ph as i32))
}
pub fn image(
    options: &Options,
    text: &mut Text,
    muted: bool,
    w: u32,
    h: u32,
    scale: u32,
) -> Result<ImageSurface, String> {
    let (pw, ph) = dimensions(w, h, scale)?;
    let image = ImageSurface::create(Format::ARgb32, pw, ph).map_err(|e| e.to_string())?;
    image.set_device_scale(f64::from(pw) / f64::from(w), f64::from(ph) / f64::from(h));
    let cr = Context::new(&image).map_err(|e| e.to_string())?;
    match options.mode {
        Mode::Mute | Mode::Touch => {
            cr.set_source_rgba(0., 0., 0., 0.);
            cr.set_operator(cairo::Operator::Source);
            cr.paint().map_err(|e| e.to_string())?;
            cr.set_source_rgb(
                if muted { 0.65 } else { 0.12 },
                if muted { 0.22 } else { 0.38 },
                0.28,
            );
            cr.rectangle(16., 16., 168., 48.);
            cr.fill().map_err(|e| e.to_string())?;
            cr.set_source_rgb(1., 1., 1.);
            centered(&cr, if muted { "Unmute" } else { "Mute" }, 20., 100., 40.);
        }
        Mode::Chat => {
            cr.set_source_rgba(0.06, 0.08, 0.12, 0.97);
            cr.paint().map_err(|e| e.to_string())?;
            cr.set_source_rgb(
                if text.focused { 0.25 } else { 0.45 },
                if text.focused { 0.9 } else { 0.55 },
                0.8,
            );
            cr.rectangle(0., 0., f64::from(w), 4.);
            cr.fill().map_err(|e| e.to_string())?;
            cr.select_font_face(
                "sans-serif",
                cairo::FontSlant::Normal,
                cairo::FontWeight::Normal,
            );
            cr.set_font_size(16.);
            cr.move_to(18., 30.);
            cr.show_text(if text.focused {
                "Chat - Escape returns to your app"
            } else {
                "Chat - Super+F10 to type"
            })
            .map_err(|e| e.to_string())?;
            cr.rectangle(14., 40., f64::from(w) - 28., f64::from(h) - 52.);
            cr.clip();
            cr.set_source_rgb(1., 1., 1.);
            if !options.ime {
                cr.set_font_size(22.);
                cr.move_to(18., 74.);
                cr.show_text(if text.value.is_empty() {
                    "Type a message..."
                } else {
                    &text.value
                })
                .map_err(|e| e.to_string())?;
            } else {
                let display = format!("{}{}", text.value, text.preedit);
                let l = layout(&cr, &display, 22.);
                let attrs = pango::AttrList::new();
                if !text.preedit.is_empty() {
                    let mut underline = pango::AttrInt::new_underline(pango::Underline::Single);
                    underline.set_start_index(text.value.len() as u32);
                    underline.set_end_index(display.len() as u32);
                    attrs.insert(underline);
                }
                l.set_attributes(Some(&attrs));
                let offset = usize::try_from(text.cursor)
                    .ok()
                    .filter(|i| text.preedit.is_char_boundary(*i))
                    .unwrap_or(0);
                let (pos, _) = l.cursor_pos((text.value.len() + offset) as i32);
                let x = pos.x() / pango::SCALE;
                let scroll = (x - (w as i32 - 40)).max(0);
                show(&cr, &l, f64::from(18 - scroll), 48.);
                let caret = [
                    18 + x - scroll,
                    48 + pos.y() / pango::SCALE,
                    1,
                    (pos.height() / pango::SCALE).max(1),
                ];
                if text.caret != caret {
                    text.caret = caret;
                    text.caret_dirty = true;
                }
                if text.focused && text.cursor >= 0 {
                    cr.set_source_rgb(0.3, 1., 0.8);
                    cr.rectangle(
                        f64::from(caret[0]),
                        f64::from(caret[1]),
                        1.,
                        f64::from(caret[3]),
                    );
                    cr.fill().map_err(|e| e.to_string())?;
                }
            }
            text.redraws += 1;
            println!("CHAT_REDRAW {}", text.redraws);
        }
        _ => {
            cr.set_source_rgba(0.08, 0.10, 0.15, 0.96);
            cr.paint().map_err(|e| e.to_string())?;
            cr.set_source_rgb(0.45, 0.72, 1.);
            cr.rectangle(0., 0., 5., f64::from(h));
            cr.fill().map_err(|e| e.to_string())?;
            cr.set_source_rgb(1., 1., 1.);
            let label = format!("Test message #{}", options.counter);
            cr.select_font_face(
                "sans-serif",
                cairo::FontSlant::Normal,
                cairo::FontWeight::Bold,
            );
            cr.set_font_size(25.);
            let tw = cr.text_extents(&label).map_err(|e| e.to_string())?.width();
            let size = 25. * (f64::from(w) - 48.).min(tw) / tw.max(1.);
            centered(&cr, &label, size, f64::from(w) / 2., f64::from(h) / 2.);
        }
    }
    drop(cr);
    image.flush();
    Ok(image)
}
pub fn menu(muted: bool, w: i32, h: i32, scale: u32) -> Result<ImageSurface, String> {
    let (pw, ph) = dimensions(w as u32, h as u32, scale)?;
    let image = ImageSurface::create(Format::ARgb32, pw, ph).map_err(|e| e.to_string())?;
    image.set_device_scale(f64::from(pw) / f64::from(w), f64::from(ph) / f64::from(h));
    let cr = Context::new(&image).map_err(|e| e.to_string())?;
    cr.set_source_rgb(0.075, 0.10, 0.15);
    cr.paint().map_err(|e| e.to_string())?;
    cr.set_source_rgb(0.30, 0.37, 0.48);
    cr.rectangle(0.5, 0.5, f64::from(w) - 1., f64::from(h) - 1.);
    cr.move_to(1., f64::from(h) / 2.);
    cr.line_to(f64::from(w) - 1., f64::from(h) / 2.);
    cr.stroke().map_err(|e| e.to_string())?;
    cr.set_source_rgb(1., 1., 1.);
    cr.select_font_face(
        "sans-serif",
        cairo::FontSlant::Normal,
        cairo::FontWeight::Normal,
    );
    cr.set_font_size(18.);
    cr.move_to(16., f64::from(h) / 4. + 6.);
    cr.show_text(if muted { "Unmute" } else { "Mute" })
        .map_err(|e| e.to_string())?;
    cr.move_to(16., f64::from(h) * 3. / 4. + 6.);
    cr.show_text("Close menu").map_err(|e| e.to_string())?;
    drop(cr);
    Ok(image)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fractional_bounds() {
        assert_eq!(dimensions(420, 112, 150).unwrap(), (525, 140));
        assert!(dimensions(4096, 4096, 120).is_err());
    }
}
