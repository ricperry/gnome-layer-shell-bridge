#[derive(Default)]
pub struct Text {
    pub value: String,
    pub preedit: String,
    pub cursor: i32,
    pub anchor: i32,
    pub pending_preedit: Option<(String, i32, i32)>,
    pub pending_commit: Option<String>,
    pub deletion: (u32, u32),
    pub focused: bool,
    pub active: bool,
    pub serial: u32,
    pub caret: [i32; 4],
    pub caret_dirty: bool,
    pub redraws: u32,
}
impl Text {
    pub fn insert(&mut self, value: &str) {
        if self.value.len() + value.len() < 1024 {
            self.value.push_str(value);
        }
    }
    pub fn backspace(&mut self) {
        self.value.pop();
    }
    pub fn leave(&mut self) {
        self.active = false;
        self.preedit.clear();
        self.pending_preedit = None;
        self.pending_commit = None;
        self.deletion = (0, 0);
    }
    pub fn done(&mut self) {
        if !self.active {
            return;
        }
        let (before, after) = self.deletion;
        let n = self.value.len();
        if after == 0 && before as usize <= n && self.value.is_char_boundary(n - before as usize) {
            self.value.truncate(n - before as usize);
        }
        if let Some(value) = self.pending_commit.take() {
            self.insert(&value);
        }
        if let Some((value, cursor, anchor)) = self.pending_preedit.take() {
            self.preedit = value;
            self.cursor = cursor;
            self.anchor = anchor;
        }
        self.deletion = (0, 0);
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn unicode_transaction() {
        let mut t = Text {
            active: true,
            value: "é😀".into(),
            ..Default::default()
        };
        t.deletion = (1, 0);
        t.done();
        assert_eq!(t.value, "é😀");
        t.deletion = (4, 0);
        t.pending_commit = Some("監事".into());
        t.done();
        assert_eq!(t.value, "é監事");
        t.backspace();
        assert_eq!(t.value, "é監");
    }
    #[test]
    fn canceled_callbacks() {
        let mut t = Text {
            active: true,
            pending_commit: Some("stale".into()),
            ..Default::default()
        };
        t.leave();
        t.done();
        assert!(t.value.is_empty());
    }
}
