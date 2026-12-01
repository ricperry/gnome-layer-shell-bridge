import Adw from 'gi://Adw';
import Gtk from 'gi://Gtk';
import {ExtensionPreferences} from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';
import {getDisplayName, validateDisplayName} from './displayName.js';

export default class LayerShellBridgePreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        window.set_default_size(540, 260);
        const settings = this.getSettings();
        const page = new Adw.PreferencesPage({title: 'Overlay display', icon_name: 'video-display-symbolic'});
        const group = new Adw.PreferencesGroup({
            title: 'Private Wayland display',
            description: 'After saving, turn the extension off and back on, then reconnect your overlay apps using the new name.',
        });
        window.add(page);
        page.add(group);
        const entry = new Adw.EntryRow({title: 'Overlay Wayland display', text: getDisplayName(settings)});
        const apply = new Gtk.Button({label: 'Save', valign: Gtk.Align.CENTER, css_classes: ['suggested-action']});
        entry.add_suffix(apply);
        group.add(entry);
        const status = new Adw.ActionRow({title: 'Display name', use_markup: false});
        group.add(status);

        const refresh = () => {
            const error = validateDisplayName(entry.text, false);
            // An occupied name may be this extension's current, latched display.
            // Allow saving it again; the helper always checks safely at startup.
            const occupied = !error && entry.text !== getDisplayName(settings) &&
                validateDisplayName(entry.text);
            entry[error ? 'add_css_class' : 'remove_css_class']('error');
            apply.sensitive = !error;
            status.visible = Boolean(error || occupied);
            status.subtitle = error ?? (occupied
                ? 'This name is already in use. Startup will leave existing files untouched.'
                : '');
        };
        entry.connect('notify::text', refresh);
        const save = () => {
            refresh();
            if (apply.sensitive) {
                settings.set_string('display-name', entry.text);
                refresh();
                window.add_toast(new Adw.Toast({title: 'Display name saved'}));
            }
        };
        apply.connect('clicked', save);
        entry.connect('entry-activated', save);
        refresh();
    }
}
