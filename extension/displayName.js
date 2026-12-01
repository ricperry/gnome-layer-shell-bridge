import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

export function getDisplayName(settings) {
    // An explicit preference always wins, even when it equals the default.
    if (settings.get_user_value('display-name') === null)
        return GLib.getenv('LAYER_SHELL_BRIDGE_SOCKET') ?? settings.get_string('display-name');
    return settings.get_string('display-name');
}

export function validateDisplayName(name, checkOccupied = true) {
    if (!name || name === '.' || name === '..' || /[/\x00-\x1f\x7f]/.test(name))
        return 'Use a nonempty socket basename without slashes or control characters.';
    const runtime = GLib.getenv('XDG_RUNTIME_DIR');
    if (!runtime || !GLib.path_is_absolute(runtime))
        return 'XDG_RUNTIME_DIR must be an absolute runtime directory.';
    const path = GLib.build_filenamev([runtime, name]);
    // Linux sockaddr_un.sun_path has 108 bytes, including the terminating NUL.
    if (new TextEncoder().encode(path).length >= 108)
        return 'The display name is too long for this runtime directory (107 path bytes maximum).';
    const desktop = GLib.getenv('WAYLAND_DISPLAY');
    if (desktop === name || desktop === path)
        return 'Choose a name different from the desktop Wayland display.';
    if (checkOccupied) {
        for (const candidate of [path, `${path}.lock`]) {
            try {
                Gio.File.new_for_path(candidate).query_info('standard::type',
                    Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, null);
                return 'That display name or its lock file already exists. Choose an unused name.';
            } catch (error) {
                if (!error.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.NOT_FOUND))
                    return `Cannot check the runtime directory: ${error.message}`;
            }
        }
    }
    return null;
}
