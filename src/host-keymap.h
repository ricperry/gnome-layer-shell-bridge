/* No server/client Wayland headers cross this boundary. */
#include <stdint.h>
struct host_keymap;
typedef void (*host_keymap_changed)(void *, int, uint32_t, int32_t, int32_t);
struct host_keymap *host_keymap_open(const char *, host_keymap_changed, void *);
int host_keymap_fd(struct host_keymap *);
int host_keymap_dispatch(struct host_keymap *, int);
void host_keymap_close(struct host_keymap *);
