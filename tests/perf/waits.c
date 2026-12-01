#define _GNU_SOURCE
#include <sys/epoll.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static uint64_t *counts;
static pid_t pid;
static int (*native_poll)(struct pollfd *, nfds_t, int);
static int (*native_ppoll)(struct pollfd *, nfds_t, const struct timespec *, const sigset_t *);
static int (*native_epoll_wait)(int, struct epoll_event *, int, int);

__attribute__((constructor)) static void init(void) {
    native_poll = dlsym(RTLD_NEXT, "poll");
    native_ppoll = dlsym(RTLD_NEXT, "ppoll");
    native_epoll_wait = dlsym(RTLD_NEXT, "epoll_wait");
    char name[17] = {0}, path[4096];
    const char *dir = getenv("BRIDGE_QA_DIR");
    if (!dir || prctl(PR_GET_NAME, name) || (strcmp(name, "gnome-shell") && strcmp(name, "bridge-helper")))
        return;
    pid = getpid();
    if (snprintf(path, sizeof path, "%s/waits-%d", dir, pid) >= (int)sizeof path)
        return;
    int fd = open(path, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd < 0) return;
    if (ftruncate(fd, 9 * sizeof(*counts)) == 0) {
        void *m = mmap(NULL, 9 * sizeof(*counts), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (m != MAP_FAILED) counts = m;
    }
    close(fd);
}

static int completed(unsigned type, int result) {
    int e = errno;
    if (counts && syscall(SYS_gettid) == pid)
        counts[type * 3 + (result < 0 ? 2 : result == 0 ? 1 : 0)]++;
    errno = e;
    return result;
}

int poll(struct pollfd *fds, nfds_t n, int timeout) {
    int r = native_poll(fds, n, timeout);
    return timeout == 0 ? r : completed(0, r);
}
int ppoll(struct pollfd *fds, nfds_t n, const struct timespec *t, const sigset_t *signals) {
    int r = native_ppoll(fds, n, t, signals);
    return t && !t->tv_sec && !t->tv_nsec ? r : completed(1, r);
}
int epoll_wait(int fd, struct epoll_event *events, int size, int timeout) {
    int r = native_epoll_wait(fd, events, size, timeout);
    return timeout == 0 ? r : completed(2, r);
}
