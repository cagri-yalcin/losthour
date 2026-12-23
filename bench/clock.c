/* A clock that a cron daemon believes in. Loaded with LD_PRELOAD into the unchanged
 * program: asking for the time answers from a shared file, and sleeping moves that time
 * forward at once instead of waiting. A night takes milliseconds.
 *
 * Before time moves, every job that was started has to be finished, so a job always
 * reads the minute it was started in.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/select.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

enum { MOST_JOBS = 4096 };

struct shared { volatile long now, end; volatile int owner; };
static struct shared *s;

__attribute__((constructor)) static void start(void) {
    const char *path = getenv("LOSTHOUR_CLOCK");
    int file = path ? open(path, O_RDWR) : -1;
    if (file < 0) return;
    s = mmap(NULL, sizeof *s, PROT_READ | PROT_WRITE, MAP_SHARED, file, 0);
    if (s == MAP_FAILED) { s = NULL; return; }
    close(file);
    if (!s->owner) s->owner = getpid();
}

/* Waits for one job without collecting it: that is the business of the daemon. */
static void wait_for(int pid) {
    siginfo_t info;
    while (waitid(P_PID, pid, &info, WEXITED | WNOWAIT) < 0 && errno == EINTR) {}
}

/* cron and cronie start every job with fork(), so each one is known. */
static int jobs[MOST_JOBS], count;

pid_t fork(void) {
    static pid_t (*real)(void);
    if (!real) real = (pid_t (*)(void))dlsym(RTLD_NEXT, "fork");
    pid_t pid = real();
    if (s && pid > 0 && getpid() == s->owner) {
        if (count == MOST_JOBS) abort();
        jobs[count++] = pid;
    }
    return pid;
}

/* busybox uses vfork(), which cannot be watched from here, so the kernel is asked. Its list can
 * miss a child while another one ends; only three empty lists in a row are believed. */
static void wait_for_others(void) {
    char path[64];
    snprintf(path, sizeof path, "/proc/self/task/%d/children", getpid());
    for (int empty = 0; empty < 3;) {
        int pid, running = 0;
        FILE *f = fopen(path, "r");
        if (!f) abort(); /* a kernel without this file would give wrong times */
        while (fscanf(f, "%d", &pid) == 1) {
            siginfo_t info = {0};
            if (!waitid(P_PID, pid, &info, WEXITED | WNOWAIT | WNOHANG) && !info.si_pid) {
                running = 1;
                wait_for(pid);
            }
        }
        fclose(f);
        empty = running ? 0 : empty + 1;
    }
}

static void pass(long seconds) {
    if (getpid() != s->owner) return; /* only the daemon moves time */
    while (count) wait_for(jobs[--count]);
    wait_for_others();
    s->now += seconds; /* 0 is a real wish: cronie asks for it when it is late */
    if (s->now >= s->end) _exit(0);
}

time_t time(time_t *t) {
    time_t now = s ? s->now : syscall(SYS_time, NULL);
    if (t) *t = now;
    return now;
}

int gettimeofday(struct timeval *restrict tv, void *restrict tz) {
    (void)tz;
    if (!s) return syscall(SYS_gettimeofday, tv, NULL);
    tv->tv_sec = s->now;
    tv->tv_usec = 0;
    return 0;
}

int clock_gettime(clockid_t id, struct timespec *ts) {
    if (!s || id != CLOCK_REALTIME) return syscall(SYS_clock_gettime, id, ts);
    ts->tv_sec = s->now;
    ts->tv_nsec = 0;
    return 0;
}

unsigned sleep(unsigned seconds) {
    if (s) pass(seconds);
    return 0;
}

int nanosleep(const struct timespec *want, struct timespec *left) {
    if (!s) return syscall(SYS_nanosleep, want, left);
    pass(want->tv_sec);
    return 0;
}

/* cronie waits here for changes of the crontabs; in the experiment there are none. */
int select(int n, fd_set *r, fd_set *w, fd_set *e, struct timeval *timeout) {
    if (!s || getpid() != s->owner || !timeout)
        return syscall(SYS_select, n, r, w, e, timeout);
    pass(timeout->tv_sec);
    if (r) FD_ZERO(r);
    if (w) FD_ZERO(w);
    if (e) FD_ZERO(e);
    return 0;
}
