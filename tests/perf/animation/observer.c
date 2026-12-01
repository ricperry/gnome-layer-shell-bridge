#define _GNU_SOURCE
#include <wayland-client.h>
#include "xdg-client.h"
#include "presentation-client.h"
#include <sys/mman.h>
#include <unistd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static struct wl_display *display;
static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct xdg_wm_base *wm;
static struct wp_presentation *presentation;
static struct wl_surface *surface;
static struct wl_buffer *buffer;
static int ready;
static unsigned sequence;
static uint64_t now_us(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return (uint64_t)t.tv_sec*1000000+t.tv_nsec/1000; }
static void present(void);
struct feedback_data {unsigned sequence; uint64_t commit_us;};
static void sync_output(void *d,struct wp_presentation_feedback *f,struct wl_output *o) {}
static void presented(void *d,struct wp_presentation_feedback *f,uint32_t hi,uint32_t lo,uint32_t ns,uint32_t refresh,uint32_t seqhi,uint32_t seqlo,uint32_t flags) {
    struct feedback_data *data=d;
    printf("{\"kind\":\"presented\",\"now_us\":%llu,\"commit_us\":%llu,\"client_sequence\":%u,\"presentation_ns\":%llu,\"refresh_ns\":%u,\"output_sequence\":%llu,\"flags\":%u}\n",(unsigned long long)now_us(),(unsigned long long)data->commit_us,data->sequence,(unsigned long long)((((uint64_t)hi<<32)|lo)*1000000000+ns),refresh,(unsigned long long)(((uint64_t)seqhi<<32)|seqlo),flags);
    wp_presentation_feedback_destroy(f);free(data);
}
static void discarded(void *d,struct wp_presentation_feedback *f) {
    struct feedback_data *data=d;
    printf("{\"kind\":\"discarded\",\"now_us\":%llu,\"client_sequence\":%u}\n",(unsigned long long)now_us(),data->sequence);
    wp_presentation_feedback_destroy(f);free(data);
}
static const struct wp_presentation_feedback_listener feedback_listener={sync_output,presented,discarded};
static void frame_done(void *d,struct wl_callback *cb,uint32_t time) {wl_callback_destroy(cb);present();}
static const struct wl_callback_listener frame_listener={frame_done};
static void present(void) {
    struct wl_callback *cb=wl_surface_frame(surface);wl_callback_add_listener(cb,&frame_listener,NULL);
    if (presentation) {
        struct feedback_data *data=calloc(1,sizeof *data);data->sequence=++sequence;data->commit_us=now_us();
        struct wp_presentation_feedback *f=wp_presentation_feedback(presentation,surface);
        wp_presentation_feedback_add_listener(f,&feedback_listener,data);
    }
    wl_surface_attach(surface,buffer,0,0);wl_surface_damage_buffer(surface,0,0,1,1);wl_surface_commit(surface);
    if(!ready) {ready=1;printf("{\"kind\":\"ready\",\"presentation_available\":%s}\n",presentation?"true":"false");}
}
static void shell_configure(void *d,struct xdg_surface *x,uint32_t serial) {xdg_surface_ack_configure(x,serial);if(!ready)present();}
static const struct xdg_surface_listener surface_listener={shell_configure};
static void configure(void *d,struct xdg_toplevel *t,int32_t w,int32_t h,struct wl_array *s) {}
static void close_window(void *d,struct xdg_toplevel *t) {exit(0);}
static void bounds(void *d,struct xdg_toplevel *t,int32_t w,int32_t h) {}
static void caps(void *d,struct xdg_toplevel *t,struct wl_array *a) {}
static const struct xdg_toplevel_listener top_listener={configure,close_window,bounds,caps};
static void ping(void *d,struct xdg_wm_base *w,uint32_t serial) {xdg_wm_base_pong(w,serial);}
static const struct xdg_wm_base_listener wm_listener={ping};
static void clock_id(void *d,struct wp_presentation *p,uint32_t clock) {printf("{\"kind\":\"clock\",\"clock_id\":%u}\n",clock);}
static const struct wp_presentation_listener presentation_listener={clock_id};
static void buffer_release(void *d,struct wl_buffer *b) {}
static const struct wl_buffer_listener buffer_listener={buffer_release};
static void global(void *d,struct wl_registry *r,uint32_t name,const char *interface,uint32_t version) {
    if(!strcmp(interface,"wl_compositor")) compositor=wl_registry_bind(r,name,&wl_compositor_interface,4);
    else if(!strcmp(interface,"wl_shm"))shm=wl_registry_bind(r,name,&wl_shm_interface,1);
    else if(!strcmp(interface,"xdg_wm_base")) {wm=wl_registry_bind(r,name,&xdg_wm_base_interface,version<3?version:3);xdg_wm_base_add_listener(wm,&wm_listener,NULL);}
    else if(!strcmp(interface,"wp_presentation")) {presentation=wl_registry_bind(r,name,&wp_presentation_interface,1);wp_presentation_add_listener(presentation,&presentation_listener,NULL);}
}
static void global_remove(void *d,struct wl_registry *r,uint32_t n) {}
static const struct wl_registry_listener registry_listener={global,global_remove};
int main(void) {
    setvbuf(stdout,NULL,_IOLBF,0);display=wl_display_connect(NULL);if(!display)return 1;
    struct wl_registry *registry=wl_display_get_registry(display);wl_registry_add_listener(registry,&registry_listener,NULL);wl_display_roundtrip(display);
    if(!compositor||!shm||!wm)return 2;
    int fd=memfd_create("p8-static",MFD_CLOEXEC);size_t length=1024*768*4;ftruncate(fd,length);
    uint32_t *pixels=mmap(NULL,length,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);for(size_t i=0;i<length/4;i++)pixels[i]=0xff204066;
    struct wl_shm_pool *pool=wl_shm_create_pool(shm,fd,length);buffer=wl_shm_pool_create_buffer(pool,0,1024,768,4096,WL_SHM_FORMAT_XRGB8888);wl_buffer_add_listener(buffer,&buffer_listener,NULL);wl_shm_pool_destroy(pool);close(fd);
    surface=wl_compositor_create_surface(compositor);struct xdg_surface *x=xdg_wm_base_get_xdg_surface(wm,surface);xdg_surface_add_listener(x,&surface_listener,NULL);
    struct xdg_toplevel *top=xdg_surface_get_toplevel(x);xdg_toplevel_add_listener(top,&top_listener,NULL);xdg_toplevel_set_title(top,"P8 static presentation observer");xdg_toplevel_set_fullscreen(top,NULL);wl_surface_commit(surface);
    while(wl_display_dispatch(display)!=-1) {}
    return 0;
}
