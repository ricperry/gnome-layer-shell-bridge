"""Packaged on-demand keyboard over a real locked SDL Wayland client.

Uses its own D-Bus, XDG profile and headless compositor; never the live desktop.
"""
from contextlib import ExitStack
import json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from demo_selection import controller_command, controller_title, overlay_binary

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD = ROOT / 'build'
UUID = 'layer-shell-bridge@local'


def wait(test, message, timeout=15):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test(): return
        time.sleep(.03)
    raise AssertionError(message)


def stop(p):
    if p.poll() is None:
        p.terminate()
        try: p.wait(timeout=5)
        except subprocess.TimeoutExpired: p.kill(); p.wait()


def check(work, results):
    env = {'PATH': os.defpath, 'LANG': 'C.UTF-8', 'WAYLAND_DISPLAY': 'chat-test',
           'XDG_DATA_DIRS': '/usr/local/share:/usr/share', 'XDG_SESSION_TYPE': 'wayland',
           'XDG_CURRENT_DESKTOP': 'GNOME', 'GSETTINGS_BACKEND': 'keyfile',
           'GTK_A11Y': 'none', 'NO_AT_BRIDGE': '1', 'GIO_USE_VFS': 'local',
           'GALLIUM_DRIVER': 'llvmpipe', 'LIBGL_ALWAYS_SOFTWARE': '1',
           'GSK_RENDERER': 'cairo', 'SDL_VIDEODRIVER': 'wayland', 'BRIDGE_QA_DIR': str(work)}
    for k, suffix in [('HOME','home'),('XDG_RUNTIME_DIR','run'),('XDG_DATA_HOME','data'),
                      ('XDG_CONFIG_HOME','config'),('XDG_STATE_HOME','state'),('XDG_CACHE_HOME','cache')]:
        path = work / suffix; path.mkdir(mode=0o700); env[k] = str(path)
    bus = 'unix:path=' + str(work / 'run/bus')
    env.update(DBUS_SESSION_BUS_ADDRESS=bus, DBUS_SYSTEM_BUS_ADDRESS=bus)
    probe = Path(env['XDG_DATA_HOME']) / 'gnome-shell/extensions/test-probe@local'
    shutil.copytree(HERE / 'test-probe@local', probe)
    with ExitStack() as cleanup:
        def launch(name, *args, environment=None):
            log = cleanup.enter_context((results / (name + '.log')).open('w'))
            proc = subprocess.Popen(args, env=environment or env, stdout=log, stderr=subprocess.STDOUT)
            cleanup.callback(stop, proc); return proc
        def call(*args): return subprocess.run(args, env=env, check=True, timeout=15, capture_output=True)
        def command(c):
            (work / 'done').unlink(missing_ok=True)
            (work / 'next').write_text(c); (work / 'next').replace(work / 'command')
            wait(lambda: (work / 'done').exists() and (work / 'done').read_text() == c, 'probe ' + c)
            time.sleep(.12)
        def read(name):
            path = results / (name + '.log'); return path.read_text() if path.exists() else ''
        def clean_focus(title='Pointer lock fixture'):
            command('keyboard-state')
            state = json.loads((work / 'keyboard-state.json').read_text())
            assert state['modal'] == 0 and state['stage'] == 0 and state['focus'] == title, state
        def presentation(visible):
            def ready():
                nonlocal state
                command('bridge-presentation-state')
                state = json.loads((work / 'bridge-presentation-state.json').read_text())
                return state['images'] > 0 if visible else state['actors'] == 0
            state = None
            # Client readiness logs can precede the asynchronous image upload.
            wait(ready, 'bridge image arrival/removal')
            assert state['held'] == visible, state
            assert state['focus'] == 'Pointer lock fixture' and state['fullscreen'], state
            assert state['modal'] == 0 and state['stage'] == 0, state
        launch('bus','dbus-daemon','--session','--nofork','--address=' + bus)
        wait(lambda: (work / 'run/bus').is_socket(), 'private bus')
        call('gnome-extensions','install',str(BUILD / (UUID + '.zip')))
        call('gsettings','set','org.gnome.shell','enabled-extensions',"['test-probe@local', 'layer-shell-bridge@local']")
        call('gsettings','set','org.gnome.desktop.notifications','show-banners','false')
        call('gsettings','set','org.gnome.desktop.input-sources','sources',"[('xkb', 'us'), ('xkb', 'de')]")
        call('gsettings','set','org.gnome.desktop.peripherals.keyboard','delay','200')
        call('gsettings','set','org.gnome.desktop.peripherals.keyboard','repeat-interval','33')
        shell = launch('shell','gnome-shell','--headless','--no-x11','--wayland-display=chat-test','--virtual-monitor=1024x768')
        socket = work / 'run/layer-shell-bridge-0'
        wait(lambda: (work / 'ready').exists() and socket.is_socket(), 'private packaged Shell startup')
        time.sleep(2); command('dismiss')
        game = launch('game', str(BUILD / 'chat-test-game'), environment={**env, 'WAYLAND_DEBUG':'client'})
        wait(lambda: 'set_fullscreen' in read('game'), 'SDL fullscreen startup')
        time.sleep(.8); command('dismiss'); command('activate:Pointer lock fixture')
        command('aim'); command('key-tap:q')
        wait(lambda: 'GAME KEY + Q' in read('game') and '.locked()' in read('game'), 'locked SDL target')
        presentation(False)
        def helper_pid():
            for child in (Path('/proc') / str(shell.pid) / 'task' / str(shell.pid) / 'children').read_text().split():
                try:
                    if (Path('/proc') / child / 'comm').read_text().strip() == 'bridge-helper': return int(child)
                except FileNotFoundError: pass
            raise AssertionError('private helper absent')
        def start_chat(tag):
            proc = launch(tag, overlay_binary(BUILD), '--display', socket.name, '--chat', environment=env)
            wait(lambda: 'CHAT_READY' in read(tag) and 'CHAT_KEYMAP' in read(tag) and 'CHAT_REPEAT_INFO' in read(tag), 'chat keymap/repeat ready: ' + tag)
            # Check real production ownership before any screenshot or shortcut
            # can change Shell's compositing/modal state or take game focus.
            presentation(True)
            command('chat-hotkey')
            wait(lambda: 'CHAT_FOCUS_IN' in read(tag), 'shortcut chat focus: ' + tag)
            return proc
        chat = start_chat('chat')
        assert 'CHAT_REPEAT_INFO 30 200' in read('chat'), read('chat')
        command('key-tap:j')
        wait(lambda: 'CHAT_TEXT j' in read('chat'), 'private text delivery')
        assert 'GAME KEY + J' not in read('game')
        command('key-down:Shift_L'); command('key-tap:a'); command('key-up:Shift_L')
        wait(lambda: 'CHAT_TEXT jA' in read('chat'), 'host shift modifiers')
        wait(lambda: 'CHAT_KEY_UP 42' in read('chat') and 'CHAT_MODIFIERS 0 ' in read('chat').split('CHAT_KEY_UP 42', 1)[1], 'modifier snapshot after Shift up')
        trace = read('chat')
        assert trace.index('CHAT_MODIFIERS 1 ') > trace.index('CHAT_KEY_DOWN 42'), 'modifier ordering after Shift down'
        command('key-down:k'); time.sleep(.35)
        command('key-tap:Escape'); command('key-up:k')
        wait(lambda: 'CHAT_FOCUS_OUT' in read('chat') and 'CHAT_KEY_UP 37' in read('chat'), 'held-key cleanup')
        assert read('chat').count('CHAT_KEY_DOWN 37') == 1, 'physical repeat must not duplicate key downs'
        clean_focus(); command('key-tap:b')
        wait(lambda: 'GAME KEY + B' in read('game') and read('game').count('.locked()') >= 2, 'relock and return input')
        command('shot:chat-dismissed'); shutil.copy2(work / 'chat-dismissed.png', results / 'chat-dismissed.png')
        command('layout:1'); time.sleep(.3); command('chat-hotkey'); command('key-code:21')
        wait(lambda: re.search(r'CHAT_TEXT .*z', read('chat')), 'German active group physical Y becomes z')
        command('key-code:39')
        wait(lambda: re.search(r'CHAT_TEXT .*zö', read('chat')), 'German UTF-8 umlaut')
        command('shot:chat-active'); shutil.copy2(work / 'chat-active.png', results / 'chat-active.png')
        command('key-down:k'); command('layout:0'); command('key-up:k'); time.sleep(.3)
        wait(lambda: read('chat').count('CHAT_FOCUS_OUT') >= 2 and read('chat').count('CHAT_KEY_UP 37') >= 2,
             'layout change releases held keys and dismisses chat')
        # A genuine user/native-window switch must win over modal restoration.
        command('chat-hotkey')
        underlay = launch('other-window', sys.executable, str(HERE / 'underlay.py'))
        time.sleep(.8); command('activate:Fullscreen bridge test')
        wait(lambda: (work / 'events').exists(), 'second native window')
        wait(lambda: read('chat').count('CHAT_FOCUS_OUT') >= 3, 'window switch dismisses chat')
        clean_focus('Fullscreen bridge test'); stop(underlay)
        command('activate:Pointer lock fixture'); time.sleep(.2)
        # Repeated last-keyboard disconnects must release the native keymap reader.
        stop(chat); time.sleep(.25); presentation(False)
        base_fds = len(list((Path('/proc') / str(helper_pid()) / 'fd').iterdir()))
        for n in range(3):
            proc = start_chat('cycle-' + str(n)); command('key-down:k'); stop(proc)
            command('key-up:k'); time.sleep(.25); clean_focus(); presentation(False)
            assert len(list((Path('/proc') / str(helper_pid()) / 'fd').iterdir())) <= base_fds, 'native reader fd leak'
        before = read('game').count('GAME KEY + F10')
        command('chat-hotkey')
        wait(lambda: read('game').count('GAME KEY + F10') > before, 'unused chat shortcut passes to game')
        # Helper death and extension disable both dismiss an active held key.
        proc = start_chat('helper-exit'); command('key-down:k')
        os.kill(helper_pid(), 15); command('key-up:k'); time.sleep(.3); clean_focus(); presentation(False)
        call('gnome-extensions','disable',UUID); call('gnome-extensions','enable',UUID)
        wait(socket.is_socket, 'helper restart')
        proc = start_chat('disable'); command('key-down:k')
        call('gnome-extensions','disable',UUID); command('key-up:k'); time.sleep(.3); clean_focus(); presentation(False)
        command('key-tap:c'); wait(lambda: 'GAME KEY + C' in read('game'), 'game input after disable')
        controller = launch('controller', *controller_command(ROOT))
        time.sleep(.8); command('activate:' + controller_title()); command('shot:chat-controller')
        shutil.copy2(work / 'chat-controller.png', results / 'chat-controller.png')
        stop(controller)
        assert 'JS ERROR' not in read('shell') and 'TypeError' not in read('shell'), read('shell')
        (results / 'acceptance.json').write_text(json.dumps({'pointer_lock':True,'keymap_repeat':True,'modifiers_layout':True,
            'presentation_before_capture_or_shortcut':True,'presentation_removal_cleanup':True,
            'held_key':True,'utf8':True,'layout_change_held_key':True,'client_crash_cycles':3,'focus_switch':True,'helper_exit':True,'disable':True},indent=2))


if __name__ == '__main__':
    results = Path(tempfile.mkdtemp(prefix='chat-verification-',dir=BUILD))
    print('Evidence:', results, flush=True)
    flags = subprocess.check_output(['pkg-config','--cflags','--libs','sdl2'],text=True).split()
    subprocess.run(['cc','-O2',str(HERE / 'locked_game.c'),*flags,'-o',str(BUILD / 'chat-test-game')],check=True)
    with tempfile.TemporaryDirectory(prefix='bridge-chat-',dir='/tmp') as temp:
        try:
            check(Path(temp),results)
        finally:
            # Private D-Bus-activated document portal may unmount just after bus exit.
            doc = str(Path(temp) / 'run/doc')
            wait(lambda: not any(line.split()[4] == doc for line in Path('/proc/self/mountinfo').read_text().splitlines()),
                 'private document portal mount cleanup', timeout=15)
    print('PASS: packaged on-demand chat, locked SDL game, host map/modifiers/layout/repeat, held-key and lifecycle cleanup')
