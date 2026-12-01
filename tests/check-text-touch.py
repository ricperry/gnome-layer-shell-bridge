"""Direct wire acceptance: text buffering/tokens/UTF-8, touch ownership and focus cleanup."""
import importlib.util, os, struct, subprocess, tempfile, time
from pathlib import Path
from wayland_client import words, string
spec = importlib.util.spec_from_file_location('helper', Path(__file__).with_name('check-input.py'))
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
ROOT = Path(__file__).resolve().parents[1]

def check(runtime):
    flags = subprocess.check_output(['pkg-config','--cflags','--libs','wayland-server','xkbcommon'],text=True).split()
    binary = ROOT/'build/test-host-keymap'
    subprocess.run(['cc','-O2',str(ROOT/'tests/host-keymap.c'),*flags,'-o',str(binary)],check=True)
    log = tempfile.TemporaryFile(); host = subprocess.Popen([str(binary)],env={**os.environ,'XDG_RUNTIME_DIR':str(runtime)},stdout=log,stderr=log)
    deadline=time.monotonic()+5
    while not (runtime/'host-fixture').is_socket():
        if host.poll() is not None or time.monotonic()>deadline:
            host.terminate() if host.poll() is None else None
            host.wait(timeout=5);log.seek(0);raise RuntimeError('host fixture unavailable: '+log.read().decode(errors='replace'))
        time.sleep(.01)
    h = module.Helper(runtime, ('--host-display','host-fixture'))
    def command(op, sid=0, revision=0, timestamp=123, x=20, y=20, detail=0, value=0, extra=None, payload=b''):
        if extra is None:
            records=[d for f,d in h.records if f[8]==11 and f[0]==sid]
            extra=struct.unpack_from('<I',records[-1],8)[0] if 15<=op<=18 and records else 0
        h.process.stdin.write(b'LSI2'+struct.pack('<9I',op,sid,revision,timestamp,round(x*256)&0xffffffff,round(y*256)&0xffffffff,detail,value&0xffffffff,extra)+payload); h.process.stdin.flush()
    def events(c, obj, opcode): return [e for e in c.events if e[1]==obj and e[2]==opcode]
    try:
        a,b=h.client(),h.client(); surface,layer=a.surface(); other,_=b.surface();h.pump()
        h.wait(lambda:len([f for f,d in h.records if f[8]==0])>=2,'two client frames')
        sid=[f[0]for f,d in h.records if f[8]==0][0]; bid=[f[0]for f,d in h.records if f[8]==0][1]
        keyboard=a.new('wl_keyboard');a.send(a.seat,1,words(keyboard));a.send(layer,4,words(2));a.send(surface,6);a.roundtrip()
        h.wait(lambda:any(f[8]==6 and f[0]==sid and f[6]==1 for f,d in h.records),'lazy map readiness')
        generation=[f[3]for f,d in h.records if f[8]==6 and f[0]==sid][-1]; revision=h.state(sid)[0]
        command(9,sid,revision,detail=generation);h.wait(lambda:events(a,keyboard,1),'keyboard enter')
        seq=[e[2]for e in a.events if e[1]==keyboard]; assert seq[-2:]==[1,4],seq
        assert a.received_fds and os.pread(a.received_fds[0],24,0).startswith(b'xkb_keymap')
        command(10,sid,revision,detail=37,value=1);h.wait(lambda:events(a,keyboard,3),'key down')
        a.region(surface,((0,0,5,5),));a.roundtrip();h.pump(); assert h.state(sid)[0]!=revision
        command(10,sid,revision,detail=37,value=0);command(11,sid,revision,timestamp=0)
        h.wait(lambda:len(events(a,keyboard,3))==2,'same-focus stale revision key release')
        manager=a.bind('zwp_text_input_manager_v3',1);text=a.new('text');a.send(manager,1,words(text,a.seat));a.roundtrip()
        assert events(a,text,0),'late text input enter'
        a.send(text,1);a.send(text,3,string('é😀漢')+words(6,6));a.send(text,6,words(10,20,1,24));a.roundtrip();h.pump()
        assert not any(f[8]==10 and f[4]&1 for f,d in h.records),'pending text became active before commit'
        a.send(text,7);a.roundtrip();h.wait(lambda:any(f[8]==10 and f[4]&1 for f,d in h.records),'committed text state')
        f,data=[(f,d)for f,d in h.records if f[8]==10 and f[4]&1][-1]; textid,epoch,serial=f[1:4]
        assert data[28:-1].decode()=='é😀漢' and struct.unpack_from('<ii',data)==(6,6)
        inactive=a.new('text');a.send(manager,1,words(inactive,a.seat));a.roundtrip()
        a.send(inactive,1);a.send(inactive,7);a.send(inactive,2);a.send(inactive,7);a.send(inactive,0);a.roundtrip();h.pump()
        assert [(f[1],f[4]&1)for f,d in h.records if f[8]==10][-1]==(textid,1),'inactive sibling overwrote active text state'
        def result(op, value='', first=0, second=0, token=epoch):
            data=words(op,first,second)+(value.encode()+b'\0' if op<=2 else b'')
            command(14,sid,h.state(sid)[0],timestamp=serial,detail=textid,value=token,extra=len(data),payload=data)
        result(1,'漢字',3,6);result(2,'監事');result(4);h.wait(lambda:events(a,text,5),'IME done batch')
        deleted=len(events(a,text,4));result(3,first=1);h.pump();assert len(events(a,text,4))==deleted,'delete split astral codepoint'
        result(3,first=4);h.wait(lambda:len(events(a,text,4))==deleted+1,'delete complete astral codepoint')
        commits=[p for k,o,op,p in a.raw_events if o==text and op==3];assert commits[-1][4:4+len('監事'.encode())].decode()=='監事'
        a.send(text,4,words(1));a.send(text,7);a.roundtrip();h.pump()
        latest,change=[(f,d)for f,d in h.records if f[8]==10 and f[4]&1][-1]
        assert struct.unpack_from('<I',change,24)[0]==1 and latest[2]!=epoch,'external change did not invalidate composition'
        count=len(commits);result(2,'OLD-CAUSE');h.pump()
        assert len([p for k,o,op,p in a.raw_events if o==text and op==3])==count,'external edit accepted old IM callback'
        a.send(text,7);a.roundtrip();h.pump()
        latest,change=[(f,d)for f,d in h.records if f[8]==10 and f[4]&1][-1]
        assert struct.unpack_from('<I',change,24)[0]==0,'change cause did not reset on commit'
        a.send(text,2);a.send(text,7);a.roundtrip();result(2,'STALE');h.pump()
        assert len([p for k,o,op,p in a.raw_events if o==text and op==3])==count,'disabled epoch accepted stale text'
        # Touch-only subscriber keeps pointer eligibility false, and owns contacts across region changes.
        touch=b.new('wl_touch');b.send(b.seat,2,words(touch));b.roundtrip();h.pump()
        b.send(b.pointer,1);b.roundtrip();h.pump();assert h.state(bid)[1]==0
        command(15,bid,h.state(bid)[0],detail=3);h.wait(lambda:events(b,touch,0),'touch down')
        b.region(other);b.roundtrip();h.pump()
        command(16,bid,0,x=-20,y=90,detail=3);command(17,bid,0,detail=3)
        h.wait(lambda:events(b,touch,1),'touch release outside revised region')
        assert events(b,touch,2) and not [e for e in a.events if e[0]=='wl_touch']
        b.region(other,null=True);b.roundtrip();h.pump()
        command(15,bid,h.state(bid)[0],detail=1);command(15,bid,h.state(bid)[0],detail=2)
        h.wait(lambda:len(events(b,touch,0))==3,'two concurrent contacts')
        command(18,bid);h.wait(lambda:events(b,touch,4),'all-contact cancel')
        command(17,bid,detail=1);h.pump();assert len(events(b,touch,1))==1
        command(15,bid,h.state(bid)[0],detail=1);command(17,bid,detail=1)
        h.wait(lambda:len(events(b,touch,1))==2,'contact id reusable after cancellation')
        old=[struct.unpack_from('<I',d,8)[0]for f,d in h.records if f[8]==11 and f[0]==bid][-1]
        b.send(touch,0);replacement=b.new('wl_touch');b.send(b.seat,2,words(replacement));b.roundtrip();h.pump()
        command(15,bid,h.state(bid)[0],detail=4,extra=old);h.pump();assert not events(b,replacement,0),'old subscription accepted queued DOWN'
        command(15,bid,h.state(bid)[0],detail=4);h.wait(lambda:events(b,replacement,0),'replacement DOWN')
        late=b.new('wl_touch');b.send(b.seat,2,words(late));b.roundtrip();h.pump()
        assert events(b,replacement,4),'late binding did not cancel existing gesture'
        command(16,bid,h.state(bid)[0],detail=4);command(17,bid,h.state(bid)[0],detail=4);h.pump()
        assert not events(b,late,1)and not events(b,late,2),'late resource received orphan motion/up'
        command(15,bid,h.state(bid)[0],detail=5);command(17,bid,h.state(bid)[0],detail=5)
        h.wait(lambda:events(b,late,1),'late resource joins fresh gesture')
    finally:
        h.close();host.terminate();host.wait(timeout=5);log.close()

if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='bridge-text-touch-')as temp:check(Path(temp))
    print('PASS: original host map, initial modifiers, stale held-key release, UTF-8 text commits/tokens and independent touch contacts')
