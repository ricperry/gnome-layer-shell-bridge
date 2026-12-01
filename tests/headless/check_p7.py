"""Real Anthy text-input-v3 and independent touch in a private packaged GNOME."""
from contextlib import ExitStack
from pathlib import Path
import json, os, shutil, subprocess, sys, tempfile, time
from check_chat import wait, stop, HERE, ROOT, BUILD, UUID
from demo_selection import controller_command, controller_title, overlay_binary


def check(work, evidence):
    env = {'PATH': os.defpath, 'LANG':'C.UTF-8', 'WAYLAND_DISPLAY':'p7-test',
        'XDG_DATA_DIRS':'/usr/local/share:/usr/share', 'XDG_CURRENT_DESKTOP':'GNOME','XDG_SESSION_TYPE':'wayland',
        'GSETTINGS_BACKEND':'keyfile','GIO_USE_VFS':'local','GTK_A11Y':'none','NO_AT_BRIDGE':'1',
        'GSK_RENDERER':'cairo','LIBGL_ALWAYS_SOFTWARE':'1','GALLIUM_DRIVER':'llvmpipe',
        'SDL_VIDEODRIVER':'wayland','BRIDGE_QA_DIR':str(work)}
    for k,suffix in [('HOME','home'),('XDG_RUNTIME_DIR','run'),('XDG_DATA_HOME','data'),('XDG_CONFIG_HOME','config'),('XDG_CACHE_HOME','cache'),('XDG_STATE_HOME','state')]:
        p=work/suffix;p.mkdir(mode=0o700);env[k]=str(p)
    bus='unix:path='+str(work/'run/bus');env.update(DBUS_SESSION_BUS_ADDRESS=bus,DBUS_SYSTEM_BUS_ADDRESS=bus)
    shutil.copytree(HERE/'test-probe@local',Path(env['XDG_DATA_HOME'])/'gnome-shell/extensions/test-probe@local')
    with ExitStack() as cleanup:
        def launch(name,*args):
            log=cleanup.enter_context((evidence/(name+'.log')).open('w'))
            launch_env = {**env,'WAYLAND_DEBUG':'client'} if name=='underlay' else env
            p=subprocess.Popen(args,env=launch_env,stdout=log,stderr=subprocess.STDOUT);cleanup.callback(stop,p);return p
        def call(*args):return subprocess.run(args,env=env,check=True,timeout=15,capture_output=True,text=True)
        def text(name):
            p=evidence/(name+'.log');return p.read_text()if p.exists()else''
        def command(c):
            (work/'done').unlink(missing_ok=True);(work/'next').write_text(c);(work/'next').replace(work/'command')
            wait(lambda:(work/'done').exists()and(work/'done').read_text()==c,'probe '+c);time.sleep(.13)
        def query():command('ime-query');return json.loads((work/'ime-query.json').read_text())
        def shot(name):command('shot:'+name);shutil.copy2(work/(name+'.png'),evidence/(name+'.png'))
        launch('bus','dbus-daemon','--session','--nofork','--address='+bus)
        wait(lambda:(work/'run/bus').is_socket(),'private bus')
        call('gnome-extensions','install',str(BUILD/(UUID+'.zip')))
        call('gsettings','set','org.gnome.shell','enabled-extensions',"['test-probe@local', 'layer-shell-bridge@local']")
        call('gsettings','set','org.gnome.desktop.notifications','show-banners','false')
        call('gsettings','set','org.gnome.desktop.input-sources','sources',"[('ibus', 'anthy')]")
        shell=launch('shell','gnome-shell','--headless','--no-x11','--wayland-display=p7-test','--virtual-monitor=1024x768')
        socket=work/'run/layer-shell-bridge-0'
        wait(lambda:(work/'ready').exists()and socket.is_socket(),'packaged private Shell startup')
        time.sleep(2);command('dismiss')
        flags=subprocess.check_output(['pkg-config','--cflags','--libs','sdl2'],text=True).split()
        subprocess.run(['cc','-O2',str(HERE/'locked_game.c'),*flags,'-o',str(BUILD/'chat-test-game')],check=True)
        game=launch('game',str(BUILD/'chat-test-game'));time.sleep(1);command('dismiss');command('activate:Pointer lock fixture')
        command('aim');command('key-tap:q');wait(lambda:'GAME KEY + Q'in text('game'),'native SDL input')
        ime=launch('ime',overlay_binary(BUILD),'--display',socket.name,'--chat','--ime')
        wait(lambda:'CHAT_READY'in text('ime')and'CHAT_REPEAT_INFO'in text('ime'),'IME demo mapped')
        command('chat-hotkey');wait(lambda:'IME_ENTER'in text('ime'),'real v3 enter')
        engine=call('ibus','engine').stdout.strip();assert engine=='anthy',engine
        before=text('game')
        for key in ('k','a','n','j','i','space','space'):command('key-tap:'+key)
        wait(lambda:'IME_PREEDIT 監事'in text('ime'),'real Anthy conversion')
        first=query();assert first['candidates'],first
        shot('ime-conversion')
        command('move-text');time.sleep(.2);second=query()
        assert second['caret']==[first['caret'][0]+80,first['caret'][1]+50],(first,second)
        shot('ime-candidate-moved')
        command('key-tap:Return');wait(lambda:text('ime').count('IME_COMMIT 監事\n')==1,'one exact Japanese commit')
        assert 'IME_DONE' in text('ime')and'監事'in text('ime')
        for key in ('h','e'):command('key-tap:'+key)
        wait(lambda:'IME_PREEDIT へ'in text('ime'),'second preedit')
        command('key-tap:Escape');assert 'CHAT_FOCUS_OUT'not in text('ime'),'first Escape dismissed active conversion'
        assert not query()['candidates'],'conversion candidates survived cancellation'
        command('key-tap:Escape');wait(lambda:'CHAT_FOCUS_OUT'in text('ime'),'second Escape leaves chat')
        assert text('game')==before,'IME input reached native game'
        command('chat-hotkey');command('key-tap:k');command('key-tap:a')
        stop(ime);time.sleep(.2);assert not query()['candidates'],'candidate UI survived client crash'
        command('keyboard-state');state=json.loads((work/'keyboard-state.json').read_text());assert state['modal']==0,state
        stop(game)
        underlay=launch('underlay',sys.executable,str(HERE/'underlay.py'));time.sleep(.8);command('activate:Fullscreen bridge test')
        wait(lambda:(work/'events').exists(),'native touch underlay')
        command('trace-touch')
        cleanup.callback(lambda: shutil.copy2(work/'events',evidence/'native-events.log') if (work/'events').exists() else None)
        def native_clicks():return (work/'events').read_text().count('click ')
        native=native_clicks()
        touch=launch('touch',overlay_binary(BUILD),'--display',socket.name,'--touch')
        wait(lambda:'TOUCH_READY'in text('touch'),'touch-only demo')
        def tap(slot,x=512,y=384):command(f'touch-down:{slot}:{x}:{y}');command(f'touch-up:{slot}')
        # Prime virtual hotplug and wait for a native wl_touch resource before any exclusion claim.
        tap(0,300,300);time.sleep(.3);tap(0,300,300)
        wait(lambda:'.down(' in text('underlay')and'new id wl_touch' in text('underlay'),'native touch subscription ready')
        native=native_clicks()
        for count in (1,2):
            tap(0);wait(lambda:text('touch').count('MUTE ')==count,'one tap toggles once')
            assert native_clicks()==native,'owned touch reached native app after subscription'
        command('aim');command('click')
        wait(lambda:native_clicks()==native+1,'touch-only region must pass mouse through');native+=1
        assert (work/'events').read_text().splitlines()[-2:]==['click 512 384','release 512 384'],(work/'events').read_text()
        assert text('touch').count('MUTE ')==2
        tap(0,300,300);wait(lambda:native_clicks()==native+1,'outside touch reaches native app');native+=1
        command('touch-down:1:512:384');command('touch-move:1:620:440');command('touch-up:1')
        assert text('touch').count('MUTE ')==2 and native_clicks()==native,('drag outside violated contact owner',native,native_clicks(),(work/'events').read_text())
        command('touch-down:0:512:384');command('touch-down:1:530:390');command('touch-cancel')
        wait(lambda:'TOUCH_CANCEL'in text('touch'),'all-contact cancellation')
        command('touch-up:0');command('touch-up:1');tap(0)
        wait(lambda:text('touch').count('MUTE ')==3,'id reused after cancellation, no duplicate emulated click')
        command('touch-down:0:512:384');stop(touch);command('touch-up:0')
        replacement=launch('touch-replacement',overlay_binary(BUILD),'--display',socket.name,'--touch')
        wait(lambda:'TOUCH_READY'in text('touch-replacement'),'replacement touch client');tap(0)
        wait(lambda:text('touch-replacement').count('MUTE ')==1,'replacement receives only fresh contact')
        shot('touch-control');stop(replacement)
        controller=launch('controller',*controller_command(ROOT));time.sleep(.8)
        command('activate:'+controller_title());shot('controller-p7');stop(controller)
        # Each host IM adapter must leave native candidates behind on all teardown paths.
        def helper_pid():
            children=Path(f'/proc/{shell.pid}/task/{shell.pid}/children').read_text().split()
            for child in children:
                try:
                    if Path('/proc',child,'comm').read_text().strip()=='bridge-helper':return int(child)
                except FileNotFoundError:pass
            raise AssertionError('private helper absent')
        for action in ('switch','helper-exit','disable'):
            tag='ime-'+action
            p=launch(tag,overlay_binary(BUILD),'--display',socket.name,'--chat','--ime')
            wait(lambda:'CHAT_READY'in text(tag)and'CHAT_REPEAT_INFO'in text(tag),tag+' ready')
            command('chat-hotkey')
            for key in ('k','a','n','j','i','space','space'):command('key-tap:'+key)
            wait(lambda:'IME_PREEDIT'in text(tag),tag+' composition')
            assert query()['candidates'],tag+' native candidates absent'
            if action=='switch':
                other=launch('switch-game',str(BUILD/'chat-test-game'));time.sleep(.5)
                command('activate:Pointer lock fixture')
            elif action=='helper-exit':os.kill(helper_pid(),15)
            else:call('gnome-extensions','disable',UUID)
            time.sleep(.25);assert not query()['candidates'],tag+' retained native candidates'
            command('keyboard-state');state=json.loads((work/'keyboard-state.json').read_text());assert state['modal']==0,state
            stop(p)
            if action=='switch':stop(other)
            else:
                call('gnome-extensions','disable',UUID);call('gnome-extensions','enable',UUID)
                wait(socket.is_socket,'private helper restart')
            command('activate:Fullscreen bridge test')
        assert 'JS ERROR'not in text('shell')and'TypeError'not in text('shell'),text('shell')
        (evidence/'acceptance.json').write_text(json.dumps({'engine':engine,'commit':'監事','candidate_before':first,'candidate_after':second,
            'cancel_then_dismiss':True,'client_crash_cleanup':True,'touch_only':True,'mouse_pass_through':True,'multi_contact_cancel':True,'single_tap_once':True,'ime_focus_switch':True,'ime_helper_exit':True,'ime_disable':True},indent=2))


if __name__=='__main__':
    evidence=Path(tempfile.mkdtemp(prefix='p7-verification-',dir=BUILD));print('Evidence:',evidence,flush=True)
    with tempfile.TemporaryDirectory(prefix='bridge-p7-')as temp:
        try:check(Path(temp),evidence)
        finally:
            doc=str(Path(temp)/'run/doc');wait(lambda:not any(line.split()[4]==doc for line in Path('/proc/self/mountinfo').read_text().splitlines()),'private portal cleanup',timeout=15)
    print('PASS: packaged real Anthy v3 preedit/commit/cancel/candidate following and independent touch routing/cleanup')
