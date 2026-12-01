use super::*;
use wayland_protocols::xdg::shell::client::xdg_positioner;
impl App {
    pub(super) fn close_menu(&mut self) {
        if self.menu.popup.is_none() {
            return;
        }
        self.menu.frame = None;
        if let Some(v) = self.menu.fractional.take() {
            v.destroy();
        }
        if let Some(v) = self.menu.viewport.take() {
            v.destroy();
        }
        if let Some(p) = self.menu.popup.take() {
            p.destroy();
        }
        if let Some(x) = self.menu.xdg.take() {
            x.destroy();
        }
        if let Some(s) = self.menu.surface.take() {
            if self.entered.as_ref() == Some(&s) {
                self.entered = None;
            }
            s.destroy();
        }
        self.menu = Menu::default();
        println!("POPUP_DONE");
    }
    pub(super) fn open_menu(&mut self, serial: u32, qh: &QueueHandle<Self>) {
        if self.menu.popup.is_some() {
            self.close_menu();
            return;
        }
        let Some(wm) = &self.wm else {
            return;
        };
        let surface = self.compositor.as_ref().unwrap().create_surface(qh, ());
        let xdg = wm.get_xdg_surface(&surface, qh, ());
        let positioner = wm.create_positioner(qh, ());
        positioner.set_size(180, 96);
        positioner.set_anchor_rect(self.x as i32, self.y as i32, 1, 1);
        positioner.set_anchor(xdg_positioner::Anchor::BottomRight);
        positioner.set_gravity(xdg_positioner::Gravity::BottomRight);
        positioner.set_constraint_adjustment(
            xdg_positioner::ConstraintAdjustment::FlipX
                | xdg_positioner::ConstraintAdjustment::FlipY
                | xdg_positioner::ConstraintAdjustment::SlideX
                | xdg_positioner::ConstraintAdjustment::SlideY,
        );
        positioner.set_reactive();
        let popup = xdg.get_popup(None, &positioner, qh, ());
        self.layer.as_ref().unwrap().get_popup(&popup);
        popup.grab(self.seat.as_ref().unwrap(), serial);
        positioner.destroy();
        let viewport = self
            .viewporter
            .as_ref()
            .map(|v| v.get_viewport(&surface, qh, ()));
        let fractional = if viewport.is_some() {
            self.fractional_manager
                .as_ref()
                .map(|m| m.get_fractional_scale(&surface, qh, ()))
        } else {
            None
        };
        self.menu = Menu {
            surface: Some(surface.clone()),
            xdg: Some(xdg),
            popup: Some(popup),
            viewport,
            fractional,
            width: 180,
            height: 96,
            scale: if self.viewporter.is_some() {
                self.scale
            } else {
                120
            },
            ..Default::default()
        };
        surface.commit();
    }
    pub(super) fn render_menu(&mut self, qh: &QueueHandle<Self>) -> Result<(), String> {
        if !self.menu.configured
            || !self.menu.dirty
            || self.menu.frame.as_ref().is_some_and(|f| f.busy)
        {
            return Ok(());
        }
        let mut image = draw::menu(
            self.muted,
            self.menu.width,
            self.menu.height,
            self.menu.scale.max(120),
        )?;
        let (w, h) = (image.width(), image.height());
        if !self
            .menu
            .frame
            .as_ref()
            .is_some_and(|f| f.width == w && f.height == h)
        {
            self.menu.frame = Some(Frame::new(self.shm.as_ref().unwrap(), qh, w, h)?);
        }
        let f = self.menu.frame.as_mut().unwrap();
        f.upload(&mut image)?;
        if let Some(v) = &self.menu.viewport {
            v.set_destination(self.menu.width, self.menu.height);
        }
        let s = self.menu.surface.as_ref().unwrap();
        s.attach(Some(&f.buffer), 0, 0);
        s.damage_buffer(0, 0, w, h);
        s.commit();
        f.busy = true;
        self.menu.dirty = false;
        if !self.menu.opened {
            println!("POPUP_OPEN");
            self.menu.opened = true;
        }
        Ok(())
    }
}
