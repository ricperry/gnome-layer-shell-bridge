//! Original host XKB map and locale compose state, using owned safe bindings.
use xkbcommon::xkb::{self, compose};
pub struct Keyboard {
    context: xkb::Context,
    map: Option<xkb::Keymap>,
    state: Option<xkb::State>,
    compose: Option<compose::State>,
}
impl Keyboard {
    pub fn new() -> Result<Self, String> {
        let context = xkb::Context::new(xkb::CONTEXT_NO_FLAGS);
        let locale = std::env::var_os("LC_ALL")
            .filter(|s| !s.is_empty())
            .or_else(|| std::env::var_os("LC_CTYPE").filter(|s| !s.is_empty()))
            .or_else(|| std::env::var_os("LANG"))
            .unwrap_or_else(|| "C.UTF-8".into());
        let compose = compose::Table::new_from_locale(&context, &locale, compose::COMPILE_NO_FLAGS)
            .ok()
            .map(|table| compose::State::new(&table, compose::STATE_NO_FLAGS));
        Ok(Self {
            context,
            map: None,
            state: None,
            compose,
        })
    }
    /// The received descriptor's shared file offset is unspecified. Positional
    /// reads preserve it for other clients that receive the same keymap file.
    pub fn load_fd(&mut self, fd: std::os::fd::OwnedFd, size: u32) -> Result<u32, String> {
        use std::os::unix::fs::FileExt;
        if size == 0 || size > 4 * 1024 * 1024 {
            return Err("Invalid host keymap size".into());
        }
        let mut bytes = vec![0; size as usize];
        std::fs::File::from(fd)
            .read_exact_at(&mut bytes, 0)
            .map_err(|e| e.to_string())?;
        self.keymap(&bytes)
    }
    pub fn keymap(&mut self, bytes: &[u8]) -> Result<u32, String> {
        if bytes.is_empty() || bytes.len() > 4 * 1024 * 1024 || bytes.last() != Some(&0) {
            return Err("Invalid host XKB map size/termination".into());
        }
        let string = std::str::from_utf8(&bytes[..bytes.len() - 1])
            .map_err(|_| "Host XKB map is not UTF-8")?;
        if string.contains('\0') {
            return Err("Host XKB map contains an embedded NUL".into());
        }
        let map = xkb::Keymap::new_from_string(
            &self.context,
            string.into(),
            xkb::KEYMAP_FORMAT_TEXT_V1,
            xkb::KEYMAP_COMPILE_NO_FLAGS,
        )
        .ok_or("Invalid host XKB map")?;
        let layouts = map.num_layouts();
        self.state = Some(xkb::State::new(&map));
        self.map = Some(map);
        Ok(layouts)
    }
    pub fn modifiers(&mut self, depressed: u32, latched: u32, locked: u32, group: u32) {
        if let Some(state) = self.state.as_mut() {
            state.update_mask(depressed, latched, locked, 0, 0, group);
        }
    }
    pub fn reset(&mut self) {
        self.modifiers(0, 0, 0, 0);
        if let Some(compose) = self.compose.as_mut() {
            compose.reset();
        }
    }
    pub fn repeats(&self, code: u32) -> bool {
        self.map
            .as_ref()
            .is_some_and(|map| map.key_repeats(xkb::Keycode::new(code + 8)))
    }
    pub fn text(&mut self, code: u32) -> Option<Edit> {
        let state = self.state.as_ref()?;
        let key = xkb::Keycode::new(code + 8);
        let sym = state.key_get_one_sym(key);
        if sym.raw() == 0xff08 {
            return Some(Edit::Backspace);
        }
        if sym.raw() == 0xff0d {
            return Some(Edit::Submit);
        }
        if [xkb::MOD_NAME_CTRL, xkb::MOD_NAME_ALT, xkb::MOD_NAME_LOGO]
            .iter()
            .any(|name| state.mod_name_is_active(*name, xkb::STATE_MODS_EFFECTIVE))
        {
            return None;
        }
        let value = if let Some(compose) = self.compose.as_mut() {
            compose.feed(sym);
            match compose.status() {
                compose::Status::Composed => {
                    let value = compose.utf8();
                    compose.reset();
                    value?
                }
                compose::Status::Cancelled => {
                    compose.reset();
                    return None;
                }
                compose::Status::Composing => return None,
                compose::Status::Nothing => state.key_get_utf8(key),
            }
        } else {
            state.key_get_utf8(key)
        };
        if !value.is_empty() && value.chars().all(|c| !c.is_control()) {
            Some(Edit::Insert(value))
        } else {
            None
        }
    }
}
pub enum Edit {
    Backspace,
    Submit,
    Insert(String),
}

#[cfg(test)]
mod tests {
    use super::*;
    fn host_map(layout: &str, variant: &str) -> Vec<u8> {
        let context = xkb::Context::new(xkb::CONTEXT_NO_FLAGS);
        let map = xkb::Keymap::new_from_names(
            &context,
            "",
            "",
            layout,
            variant,
            None,
            xkb::KEYMAP_COMPILE_NO_FLAGS,
        )
        .expect("system XKB rules");
        let mut bytes = map.get_as_string(xkb::KEYMAP_FORMAT_TEXT_V1).into_bytes();
        bytes.push(0);
        bytes
    }
    #[test]
    fn host_groups_and_modifiers() {
        let mut k = Keyboard::new().unwrap();
        assert_eq!(k.keymap(&host_map("us,de", ",")).unwrap(), 2);
        k.modifiers(0, 0, 0, 1);
        assert!(matches!(k.text(21),Some(Edit::Insert(s))if s=="z"));
        k.modifiers(1, 0, 0, 1);
        assert!(matches!(k.text(21),Some(Edit::Insert(s))if s=="Z"));
        k.reset();
        assert!(matches!(k.text(21),Some(Edit::Insert(s))if s=="y"));
    }
    #[test]
    fn received_fd_offset_is_not_consumed() {
        use std::{
            io::{Seek, SeekFrom, Write},
            os::fd::OwnedFd,
        };
        let mut file = tempfile::tempfile().unwrap();
        let bytes = host_map("us", "");
        file.write_all(&bytes).unwrap();
        file.seek(SeekFrom::Start(13)).unwrap();
        let fd: OwnedFd = file.try_clone().unwrap().into();
        let mut k = Keyboard::new().unwrap();
        assert_eq!(k.load_fd(fd, bytes.len() as u32).unwrap(), 1);
        assert_eq!(file.stream_position().unwrap(), 13);
    }
    #[test]
    fn invalid_map_is_rejected() {
        let mut k = Keyboard::new().unwrap();
        assert!(k.keymap(b"unterminated").is_err());
        assert!(k.keymap(b"bad\0inside\0").is_err());
    }
    #[test]
    fn locale_compose() {
        let mut k = Keyboard::new().unwrap();
        k.keymap(&host_map("us", "intl")).unwrap();
        assert!(k.text(40).is_none());
        assert!(matches!(k.text(18),Some(Edit::Insert(s))if s=="é"));
    }
}
