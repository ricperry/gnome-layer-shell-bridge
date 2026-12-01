use layer_shell_bridge_rust_demo::{
    args::{Options, HELP},
    overlay,
};
fn main() {
    let result = match Options::parse(std::env::args().skip(1)) {
        Ok(None) => {
            println!("{HELP}");
            return;
        }
        Ok(Some(options)) => overlay::run(options),
        Err(e) => {
            eprintln!("{e}");
            std::process::exit(2);
        }
    };
    if let Err(e) = result {
        eprintln!("{e}");
        std::process::exit(1);
    }
}
