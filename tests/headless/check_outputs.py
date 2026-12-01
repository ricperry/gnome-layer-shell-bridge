"""Packaged REQ-003 acceptance in a private two-output GNOME session."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from PIL import Image, ImageChops
from check import BUILD, HERE, UUID, stop, wait_for
from glyphs import check_mute_glyphs
from demo_selection import controller_command, controller_title, overlay_binary


def check(work, results):
    runtime = work / 'run'
    bus = 'unix:path=' + str(runtime / 'bus')
    env = {'PATH': os.defpath + ':/usr/local/bin', 'LANG': 'C.UTF-8',
           'XDG_DATA_DIRS': '/usr/local/share:/usr/share', 'XDG_CURRENT_DESKTOP': 'GNOME',
           'XDG_SESSION_TYPE': 'wayland', 'WAYLAND_DISPLAY': 'outputs-test',
           'GSETTINGS_BACKEND': 'keyfile', 'GIO_USE_VFS': 'local', 'GTK_A11Y': 'none',
           'NO_AT_BRIDGE': '1', 'LIBGL_ALWAYS_SOFTWARE': '1', 'GALLIUM_DRIVER': 'llvmpipe',
           'BRIDGE_QA_DIR': str(work), 'BRIDGE_DEMO_REPORT_FRAMES': '1'}
    for key, name in [('HOME', 'home'), ('XDG_RUNTIME_DIR', 'run'), ('XDG_DATA_HOME', 'data'),
                      ('XDG_CONFIG_HOME', 'config'), ('XDG_CACHE_HOME', 'cache'), ('XDG_STATE_HOME', 'state')]:
        env[key] = str(work / name)
        Path(env[key]).mkdir(mode=0o700)
    env.update(DBUS_SESSION_BUS_ADDRESS=bus, DBUS_SYSTEM_BUS_ADDRESS=bus)
    extensions = Path(env['XDG_DATA_HOME']) / 'gnome-shell/extensions'
    shutil.copytree(HERE / 'test-probe@local', extensions / 'test-probe@local')
    socket = runtime / 'layer-shell-bridge-0'

    def call(*args):
        return subprocess.run(args, env=env, check=True, capture_output=True, timeout=20).stdout

    def command(name):
        (work / 'done').unlink(missing_ok=True)
        temp = work / 'command.tmp'
        temp.write_text(name); temp.replace(work / 'command')
        wait_for(lambda: (work / 'done').exists() and (work / 'done').read_text() == name,
                 'Probe did not finish ' + name)

    def capture(name):
        time.sleep(.3)
        command('monitor-shot:' + name)
        state = json.loads((work / f'{name}.json').read_text())
        for path in work.glob(name + '*'):
            if path.suffix in ('.json', '.png'):
                shutil.copyfile(path, results / path.name)
        return state

    with ExitStack() as cleanup:
        def launch(name, *args, overlay=False):
            log = cleanup.enter_context((results / (name + '.log')).open('w'))
            proc = subprocess.Popen(args, env={**env, **({'WAYLAND_DISPLAY': socket.name} if overlay else {})},
                                    stdout=log, stderr=subprocess.STDOUT)
            cleanup.callback(stop, proc)
            return proc

        launch('bus', 'dbus-daemon', '--session', '--nofork', '--address=' + bus)
        wait_for(lambda: (runtime / 'bus').is_socket(), 'Private bus failed')
        call('gnome-extensions', 'install', str(BUILD / f'{UUID}.zip'))
        call('gsettings', 'set', 'org.gnome.desktop.notifications', 'show-banners', 'false')
        call('gsettings', 'set', 'org.gnome.shell', 'enabled-extensions', "['test-probe@local', 'layer-shell-bridge@local']")
        shell = launch('shell', 'gnome-shell', '--headless', '--no-x11', '--wayland-display=outputs-test',
                       '--virtual-monitor=1920x1080', '--virtual-monitor=1920x1080')
        wait_for(lambda: (work / 'ready').exists() and socket.is_socket(), 'Shell/extension startup failed', 30)
        time.sleep(2); command('dismiss')

        def helper_pid():
            try:
                children = (Path('/proc') / str(shell.pid) / 'task' / str(shell.pid) / 'children').read_text().split()
                return next((int(pid) for pid in children if (Path('/proc') / pid / 'comm').read_text().strip() == 'bridge-helper'), None)
            except FileNotFoundError:
                return None

        def configure(left_scale, right_scale, primary='Meta-0', disable_left=False):
            previous = helper_pid()
            args = ['gdctl', 'set', '-l', 'logical']
            if not disable_left:
                args += ['-L', '-M', 'Meta-0', '--scale', str(left_scale), '--x', '0', '--y', '0']
                if primary == 'Meta-0': args += ['--primary']
            args += ['-L', '-M', 'Meta-1', '--scale', str(right_scale)]
            args += ['--x', '0', '--y', '0'] if disable_left else ['--right-of', 'Meta-0']
            if primary == 'Meta-1': args += ['--primary']
            call(*args)
            wait_for(lambda: helper_pid() is not None and helper_pid() != previous and socket.is_socket(),
                     'Topology did not restart the private helper')
            time.sleep(.4)

        def demo(name, output=None):
            proc = launch(name, overlay_binary(BUILD), '--display', socket.name, '--mute',
                          *(['--output', output] if output else []), overlay=True)
            wait_for(lambda: 'READY' in (results / (name + '.log')).read_text(), 'Demo failed: ' + name)
            return proc

        underlay = None
        glyph_results = []
        for scale in (1, 1.25, 1.5):
            if scale != 1:
                configure(scale, scale)
            if not underlay:
                underlay = launch('underlay', sys.executable, str(HERE / 'underlay.py'))
                wait_for(lambda: (work / 'events').exists(), 'Fullscreen workload failed')
            time.sleep(.3)
            name = 'scale-' + str(scale)
            proc = demo(name)
            state = capture(name)
            actor, = state['actors']
            monitor = next(m for m in state['monitors'] if m['index'] == state['focus'][1])
            assert state['focus'][2] and actor['pixels'] == [round(200 * scale), round(80 * scale)], state
            assert (actor['x'], actor['y']) == (monitor['x'] + (monitor['width'] - 200) / 2,
                                               monitor['y'] + (monitor['height'] - 80) / 2)
            with Image.open(results / f'{name}-{monitor["index"]}.png') as original:
                image = original.convert('RGB')
            assert image.size == (1920, 1080)
            glyph_results.append(check_mute_glyphs(image, actor, monitor, scale,
                results / f'{name}-native-label.png'))
            (results / 'glyphs.json').write_text(json.dumps(glyph_results, indent=2))
            # The native image's sharp solid-color edges must coincide with the
            # logical button rectangle at every tested scale, without a 2x buffer.
            diff = ImageChops.difference(image, Image.new('RGB', image.size, (31, 97, 71)))
            channels = diff.split()
            maximum = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
            mask = maximum.point(lambda value: 255 if value <= 2 else 0)
            expected = tuple(round(value * scale) for value in (
                actor['x'] - monitor['x'] + 16, actor['y'] - monitor['y'] + 16,
                actor['x'] - monitor['x'] + 184, actor['y'] - monitor['y'] + 64))
            assert mask.getbbox() == expected, (mask.getbbox(), expected)
            before = (work / 'events').read_text().count('click ')
            command(f'move:{actor["x"] + 15}:{actor["y"] + 40}'); command('click')
            wait_for(lambda: (work / 'events').read_text().count('click ') == before + 1, 'Outside edge did not pass through')
            command(f'move:{actor["x"] + 16}:{actor["y"] + 40}'); command('click')
            wait_for(lambda: 'MUTE 1' in (results / (name + '.log')).read_text(), 'Inside edge did not toggle mute')
            assert (work / 'events').read_text().count('click ') == before + 1
            stop(proc); time.sleep(.2)

        configure(1.25, 1.5)
        auto = demo('follow')
        state = capture('follow-left')
        aid = state['actors'][0]['id']

        def mixed_boundary(state, expected_toggle):
            actor = next(a for a in state['actors'] if a['id'] == aid)
            before = (work / 'events').read_text().count('click ')
            command(f'move:{actor["x"] + 15}:{actor["y"] + 40}'); command('click')
            wait_for(lambda: (work / 'events').read_text().count('click ') == before + 1,
                     'Mixed-scale outside edge did not pass through')
            command(f'move:{actor["x"] + 16}:{actor["y"] + 40}'); command('click')
            wait_for(lambda: f'MUTE {expected_toggle}' in (results / 'follow.log').read_text(),
                     'Mixed-scale inside edge did not toggle')
            assert (work / 'events').read_text().count('click ') == before + 1
            command('key')
            wait_for(lambda: 'key j' in (work / 'events').read_text(), 'Mixed-scale keyboard focus lost')

        mixed_boundary(state, 1)
        original_helper = helper_pid()
        right = next(m for m in state['monitors'] if m['x'] > 0)
        command('window-monitor:' + str(right['index']))
        time.sleep(.5)
        state = capture('follow-right')
        actor = next(a for a in state['actors'] if a['id'] == aid)
        assert actor['x'] == right['x'] + (right['width'] - 200) / 2 and actor['pixels'] == [300, 120]
        assert helper_pid() == original_helper and auto.poll() is None, 'Focus monitor move disconnected the client'
        mixed_boundary(state, 0)
        explicit = demo('explicit-left', 'Meta-0')
        state = capture('explicit-left')
        assert len(state['actors']) == 2 and min(a['x'] for a in state['actors']) < right['x']
        command('unfullscreen'); time.sleep(.5)
        state = capture('primary-fallback')
        assert len(state['actors']) == 2 and all(a['x'] < right['x'] for a in state['actors'])
        stop(auto); stop(explicit)
        command('fullscreen')
        configure(1.25, 1.5, primary='Meta-1')
        state = capture('primary-right')
        assert next(m for m in state['monitors'] if m['index'] == state['primary'])['x'] > 0
        explicit = demo('explicit-reordered', 'Meta-0')
        state = capture('explicit-reordered')
        assert state['actors'][0]['x'] < 1536
        configure(1.25, 1.5, primary='Meta-1', disable_left=True)
        wait_for(lambda: explicit.poll() is not None, 'Removed output client stayed connected')
        missing = subprocess.run([overlay_binary(BUILD), '--display', socket.name, '--mute', '--output', 'Meta-0'],
                                 env={**env, 'WAYLAND_DISPLAY': socket.name}, capture_output=True, timeout=5)
        assert missing.returncode == 1 and b'unavailable' in missing.stderr
        capture('output-removed')
        configure(1.25, 1.5, primary='Meta-1')
        returned = demo('explicit-returned', 'Meta-0')
        state = capture('explicit-returned')
        assert state['actors'][0]['pixels'] == [250, 100] and state['actors'][0]['x'] < 1536
        stop(returned)
        launch('gtk-demo', *controller_command(HERE.parents[1]))
        time.sleep(1)
        ui = capture('gtk-output-selector')
        assert ui['focus'][0] == controller_title(), ui
        assert 'Traceback' not in (results / 'gtk-demo.log').read_text()
        shutil.copyfile(work / 'events', results / 'input.log')
        (results / 'PASS').write_text('100/125/150 native buffers and image edges, logical boundary input, follow/explicit output, primary-left/right and reconnect selection\n')


if __name__ == '__main__':
    results = Path(tempfile.mkdtemp(prefix='output-verification-', dir=BUILD))
    print('Evidence:', results, flush=True)
    with tempfile.TemporaryDirectory(prefix='bridge-outputs-', dir='/tmp') as temp:
        check(Path(temp), results)
    print('PASS: packaged mixed outputs, native fractional buffers, sharp edges, input boundaries, following and reconnect')
