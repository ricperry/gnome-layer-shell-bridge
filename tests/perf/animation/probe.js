import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import Cogl from 'gi://Cogl';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
export default class P8Probe extends Extension {
    enable() {
        this.qaDir=GLib.getenv('P8_DIR');
        if(GLib.get_user_runtime_dir()!==this.qaDir+'/run')throw Error('Private runtime required');
        this.onscreens=new Map();this.viewInfo=[];this.seenViews=new Set();
        this.signal=global.stage.connect('after-paint',(_stage,view,frame)=>{
            if(!this.seenViews.has(view)) {
                this.seenViews.add(view);
                const onscreen=view.get_onscreen();
                this.viewInfo.push({scale:view.get_scale(),refresh:view.get_refresh_rate(),onscreen:!!onscreen,framebufferType:view.get_framebuffer()?.constructor?.name});
                if(onscreen?.add_frame_callback) {
                    const closure=onscreen.add_frame_callback((_onscreen,event,info)=>{
                        if(this.recording && event===Cogl.FrameEvent.COMPLETE)
                            globalThis.p8Events.push(['complete',GLib.get_monotonic_time(),info.get_presentation_time_us(),info.get_sequence(),info.get_frame_counter(),info.get_is_symbolic()]);
                    });
                    this.onscreens.set(onscreen,closure);
                }
            }
            if(this.recording) {
                const info=frame.get_cogl_frame_info();
                globalThis.p8Events.push(['paint',GLib.get_monotonic_time(),globalThis.p8LatestUploaded??0,frame.get_count(),info?info.get_presentation_time_us():null]);
            }
        });
        this.monitor=Gio.File.new_for_path(this.qaDir).monitor_directory(Gio.FileMonitorFlags.NONE,null);
        this.monitor.connect('changed',(_monitor,file)=>{
            if(file.get_basename()!=='command'||!file.query_exists(null))return;
            const [,bytes]=GLib.file_get_contents(file.get_path());file.delete(null);
            this.run(new TextDecoder().decode(bytes)).catch(e=>GLib.file_set_contents(this.qaDir+'/error',e.stack||e.message));
        });
        GLib.file_set_contents(this.qaDir+'/ready','ready');
    }
    async run(cmd) {
        if(cmd==='dismiss')Main.overview.hide();
        else if(cmd.startsWith('start:')) {
            globalThis.p8Events=[];globalThis.p8DelayMs=Number(cmd.split(':')[1]);this.recording=true;
        } else if(cmd==='stop') {
            this.recording=false;
            GLib.file_set_contents(this.qaDir+'/events.json',JSON.stringify({events:globalThis.p8Events,views:this.viewInfo,focus:[global.display.focus_window?.get_title(),global.display.focus_window?.is_fullscreen()]}));
            globalThis.p8Events=null;
        } else if(cmd==='screenshot') {
            const stream=Gio.File.new_for_path(this.qaDir+'/screenshot.png').replace(null,false,Gio.FileCreateFlags.REPLACE_DESTINATION,null);
            try{await new Shell.Screenshot().screenshot(false,stream);}finally{stream.close(null);}
        }
        GLib.file_set_contents(this.qaDir+'/done',cmd);
    }
    disable(){this.monitor.cancel();global.stage.disconnect(this.signal);for(const [o,c]of this.onscreens)o.remove_frame_callback(c);}
}
