use std::{os::unix::net::UnixStream, path::PathBuf};

pub const HELP: &str = "rust-demo-overlay --display NAME (--counter NUMBER | --mute | --chat [--ime] | --touch | --list-outputs) [--output CONNECTOR] [--edge top-left|top-right|bottom-left|bottom-right]";
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Mode {
    Notification,
    Mute,
    Chat,
    Touch,
    List,
}
#[derive(Debug, Clone)]
pub struct Options {
    pub display: String,
    pub output: Option<String>,
    pub counter: String,
    pub mode: Mode,
    pub ime: bool,
    pub edge: Option<String>,
}
impl Options {
    pub fn parse(args: impl Iterator<Item = String>) -> Result<Option<Self>, String> {
        let mut o = Self {
            display: String::new(),
            output: None,
            counter: String::new(),
            mode: Mode::Notification,
            ime: false,
            edge: None,
        };
        let mut args = args.peekable();
        let mut modes = 0;
        while let Some(arg) = args.next() {
            match arg.as_str() {
                "--help" | "-h" => return Ok(None),
                "--display" => o.display = args.next().ok_or("Missing display name")?,
                "--output" => o.output = Some(args.next().ok_or("Missing output name")?),
                "--counter" => {
                    o.counter = args.next().ok_or("Missing counter")?;
                    modes += 1;
                }
                "--edge" => o.edge = Some(args.next().ok_or("Missing edge")?),
                "--mute" => {
                    o.mode = Mode::Mute;
                    modes += 1;
                }
                "--chat" => {
                    o.mode = Mode::Chat;
                    modes += 1;
                }
                "--touch" => {
                    o.mode = Mode::Touch;
                    modes += 1;
                }
                "--list-outputs" => {
                    o.mode = Mode::List;
                    modes += 1;
                }
                "--ime" => o.ime = true,
                _ => return Err(format!("Unknown argument: {arg}")),
            }
        }
        if o.display.is_empty() || o.display.contains('\0') || modes != 1 {
            return Err(HELP.into());
        }
        if o.mode == Mode::Notification
            && (o.counter.is_empty()
                || o.counter.len() > 20
                || !o.counter.bytes().all(|b| b.is_ascii_digit()))
        {
            return Err("Counter must contain 1–20 digits".into());
        }
        if o.ime && o.mode != Mode::Chat {
            return Err("--ime requires --chat".into());
        }
        if let Some(edge) = &o.edge {
            if o.mode != Mode::Mute
                || !["top-left", "top-right", "bottom-left", "bottom-right"]
                    .contains(&edge.as_str())
            {
                return Err("--edge requires --mute and a valid corner".into());
            }
        }
        Ok(Some(o))
    }
    pub fn connect(&self) -> Result<UnixStream, String> {
        // Select only this connection, never process-global WAYLAND_DISPLAY/SOCKET.
        let name = PathBuf::from(&self.display);
        let path = if name.is_absolute() {
            name
        } else {
            if self.display.contains('/') || self.display.chars().any(char::is_control) {
                return Err("Use a socket basename or absolute socket path".into());
            }
            PathBuf::from(std::env::var_os("XDG_RUNTIME_DIR").ok_or("XDG_RUNTIME_DIR is unset")?)
                .join(name)
        };
        UnixStream::connect(path).map_err(|e| {
            format!(
                "Cannot connect to overlay display '{}': {e}. Enable the bridge or check its name.",
                self.display
            )
        })
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn parse(s: &str) -> Result<Option<Options>, String> {
        Options::parse(s.split_whitespace().map(str::to_owned))
    }
    #[test]
    fn exclusive_modes() {
        assert!(parse("--display test --chat --ime").is_ok());
        assert!(parse("--display test --touch --mute").is_err());
        assert!(parse("--display test --counter -1").is_err());
        assert!(parse("--display test --ime --touch").is_err());
    }
    #[test]
    fn edge_validation() {
        assert!(parse("--display test --mute --edge bottom-right").is_ok());
        assert!(parse("--display test --chat --edge bottom-right").is_err());
    }
}
