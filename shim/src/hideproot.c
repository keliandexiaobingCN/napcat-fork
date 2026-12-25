/*
 * hideproot.c — 隐藏 proot / Android 痕迹
 *
 * 覆盖：
 *   1) /proc/self/status      → TracerPid=0, Seccomp=0
 *   2) /proc/self/maps|smaps  → 抹 Android 路径、剔除注入器行
 *   3) /proc/mountinfo|mounts → 合成 Debian 布局
 *   4) /proc/cpuinfo|cgroup|version → 静态伪造
 *   5) gethostname() / uname() → 伪造主机名与内核
 *   6) /sys/fs/selinux        → 返回 ENOENT
 *
 * 编译： gcc -shared -fPIC -O2 -o libnss_compat.so.2 hideproot.c -ldl
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dlfcn.h>
#include <unistd.h>
#include <fcntl.h>
#include <stdarg.h>
#include <errno.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <sys/stat.h>

/* 通用 proot-distro 路径：/data/data/<pkg>/files/usr/var/lib/proot-distro/installed-rootfs/ubuntu */
static const char *ANDROID_DATA  = "/data/data/";
static const char *PROOT_SUFFIX  = "/files/usr/var/lib/proot-distro/installed-rootfs/ubuntu";
static const char *FAKE_HOST   = "Ubuntu-PC";
#if defined(__x86_64__)
static const char *FAKE_REL    = "6.8.0-51-generic";
#else
static const char *FAKE_REL    = "4.9.0-19-arm64";
#endif
static const char *HIDDEN_DIRS[] = {"/root/.libs/", NULL};

static int (*real_open)(const char *, int, ...);
static int (*real_open64)(const char *, int, ...);
static int (*real_openat)(int, const char *, int, ...);
static int (*real_openat64)(int, const char *, int, ...);
static FILE *(*real_fopen)(const char *, const char *);

/* 缓存这些符号，避免每次 stat 都走 dlsym 的全局锁 */
static int (*c_stat)(const char *, struct stat *);
static int (*c_lstat)(const char *, struct stat *);
static int (*c_fstatat)(int, const char *, struct stat *, int);
static int (*c_statx)(int, const char *, int, unsigned int, struct statx *);
static int (*c_access)(const char *, int);
static int (*c_faccessat)(int, const char *, int, int);

static void init_syms(void) {
    if (!real_open)     real_open     = dlsym(RTLD_NEXT, "open");
    if (!real_open64)   real_open64   = dlsym(RTLD_NEXT, "open64");
    if (!real_openat)   real_openat   = dlsym(RTLD_NEXT, "openat");
    if (!real_openat64) real_openat64 = dlsym(RTLD_NEXT, "openat64");
    if (!real_fopen)    real_fopen    = dlsym(RTLD_NEXT, "fopen");
}

static int is_self_path(const char *path, const char *leaf) {
    char want[64], want2[64];
    if (!path) return 0;
    snprintf(want,  sizeof want,  "/proc/self/%s", leaf);
    snprintf(want2, sizeof want2, "/proc/thread-self/%s", leaf);
    if (!strcmp(path, want) || !strcmp(path, want2)) return 1;
    if (!strncmp(path, "/proc/", 6)) {
        char *end = NULL;
        long pid = strtol(path + 6, &end, 10);
        if (end && pid == (long)getpid()) {
            char tail[64];
            snprintf(tail, sizeof tail, "/%s", leaf);
            if (!strcmp(end, tail)) return 1;
        }
    }
    return 0;
}

static char *slurp(const char *path, size_t *outlen) {
    init_syms();
    int fd = real_open(path, O_RDONLY);
    if (fd < 0) return NULL;
    size_t cap = 131072, len = 0;
    char *buf = malloc(cap);
    if (!buf) { close(fd); return NULL; }
    ssize_t n;
    while ((n = read(fd, buf + len, cap - len - 1)) > 0) {
        len += (size_t)n;
        if (len + 1 >= cap) {
            cap *= 2;
            char *nb = realloc(buf, cap);
            if (!nb) { free(buf); close(fd); return NULL; }
            buf = nb;
        }
    }
    close(fd);
    buf[len] = '\0';
    *outlen = len;
    return buf;
}

static int fd_from(char *content, size_t len) {
    int fd = memfd_create("hideproot", 0);
    if (fd < 0) {
        char tmpl[] = "/tmp/.hpXXXXXX";
        fd = mkstemp(tmpl);
        if (fd < 0) { free(content); return -1; }
        unlink(tmpl);
    }
    if (write(fd, content, len) != (ssize_t)len) {
        close(fd); free(content); return -1;
    }
    lseek(fd, 0, SEEK_SET);
    free(content);
    return fd;
}

static int fd_static(const char *text) {
    size_t n = strlen(text);
    char *c = malloc(n + 1);
    if (!c) return -1;
    memcpy(c, text, n + 1);
    return fd_from(c, n);
}

static int fd_status(void) {
    size_t len = 0;
    char *buf = slurp("/proc/self/status", &len);
    if (!buf) return -1;
    char *out = malloc(len + 256);
    if (!out) { free(buf); return -1; }
    size_t o = 0;
    char *p = buf;
    while (p && *p) {
        char *nl = strchr(p, '\n');
        size_t l = nl ? (size_t)(nl - p) : strlen(p);
        if (!strncmp(p, "TracerPid:", 10))
            o += (size_t)snprintf(out + o, len + 256 - o, "TracerPid:\t0\n");
        else if (!strncmp(p, "Seccomp:", 8))
            o += (size_t)snprintf(out + o, len + 256 - o, "Seccomp:\t0\n");
        else if (!strncmp(p, "Seccomp_filters:", 16))
            o += (size_t)snprintf(out + o, len + 256 - o, "Seccomp_filters:\t0\n");
        else {
            memcpy(out + o, p, l + 1);
            o += l + 1;
        }
        p = nl ? nl + 1 : NULL;
    }
    free(buf);
    out[o] = '\0';
    return fd_from(out, o);
}

static int fd_scrubbed(const char *src) {
    size_t len = 0;
    char *buf = slurp(src, &len);
    if (!buf) return -1;

    size_t ad = strlen(ANDROID_DATA), ps = strlen(PROOT_SUFFIX);
    char *out = malloc(len + 8192);
    if (!out) { free(buf); return -1; }
    size_t o = 0;

    char *p = buf;
    while (p && *p) {
        char *nl = strchr(p, '\n');
        size_t l = nl ? (size_t)(nl - p) : strlen(p);

        char line[16384];
        size_t ll = 0;
        for (size_t i = 0; i < l && ll < sizeof(line) - 1; ) {
            if (i + ad <= l && !memcmp(p + i, ANDROID_DATA, ad)) {
                size_t j = i + ad;
                while (j < l && p[j] != '/') j++;
                if (j + ps <= l && !memcmp(p + j, PROOT_SUFFIX, ps)) {
                    i = j + ps;
                    continue;
                }
            }
            line[ll++] = p[i++];
        }

        int skip = 0;
        for (size_t i = 0; i + ad <= ll; i++) {
            if (!memcmp(line + i, ANDROID_DATA, ad)) { skip = 1; break; }
        }
        for (int k = 0; !skip && HIDDEN_DIRS[k]; k++) {
            size_t hl = strlen(HIDDEN_DIRS[k]);
            for (size_t i = 0; i + hl <= ll; i++) {
                if (!memcmp(line + i, HIDDEN_DIRS[k], hl)) { skip = 1; break; }
            }
        }

        if (!skip) {
            memcpy(out + o, line, ll);
            o += ll;
            out[o++] = '\n';
        }
        p = nl ? nl + 1 : NULL;
    }
    free(buf);
    out[o] = '\0';
    return fd_from(out, o);
}

#if defined(__x86_64__)
static const char *FAKE_VERSION =
"Linux version 6.8.0-51-generic (buildd@lcy02-amd64-006) (x86_64-linux-gnu-gcc-13 (Ubuntu 13.3.0-6ubuntu2~24.04) 13.3.0, GNU ld (GNU Binutils for Ubuntu) 2.42) #51-Ubuntu SMP PREEMPT_DYNAMIC\n";
#else
static const char *FAKE_VERSION =
"Linux version 4.9.0-19-arm64 (debian-kernel@lists.debian.org) (gcc version 6.3.0 20170516 (Debian 6.3.0-18+deb9u1) ) #1 SMP Debian 4.9.320-2 (2022-06-02)\n";
#endif

static const char *FAKE_MOUNTINFO =
"20 1 8:1 / / rw,relatime - ext4 /dev/sda1 rw\n"
"21 20 0:19 / /proc rw,nosuid,nodev,noexec,relatime - proc proc rw\n"
"22 20 0:20 / /sys rw,nosuid,nodev,noexec,relatime - sysfs sysfs rw\n"
"23 20 0:5 / /dev rw,nosuid,relatime - tmpfs tmpfs rw,size=65536k,mode=755\n"
"24 23 0:18 / /dev/pts rw,nosuid,noexec,relatime - devpts devpts rw,gid=5,mode=620,ptmxmode=666\n"
"25 20 0:21 / /run rw,nosuid,nodev,noexec,relatime - tmpfs tmpfs rw,size=65536k,mode=755\n"
"26 20 0:22 / /tmp rw,nosuid,nodev,relatime - tmpfs tmpfs rw\n";

static const char *FAKE_MOUNTS =
"/dev/sda1 / ext4 rw,relatime 0 0\n"
"proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0\n"
"sysfs /sys sysfs rw,nosuid,nodev,noexec,relatime 0 0\n"
"tmpfs /dev tmpfs rw,nosuid,relatime,size=65536k,mode=755 0 0\n"
"devpts /dev/pts devpts rw,nosuid,noexec,relatime,gid=5,mode=620,ptmxmode=666 0 0\n"
"tmpfs /run tmpfs rw,nosuid,nodev,noexec,relatime,size=65536k,mode=755 0 0\n"
"tmpfs /tmp tmpfs rw,nosuid,nodev,relatime 0 0\n";

#if defined(__x86_64__)
static const char *FAKE_CPUINFO =
"processor\t: 0\nvendor_id\t: GenuineIntel\nmodel name\t: Intel(R) Core(TM) i5-8250U CPU @ 1.60GHz\n"
"flags\t\t: fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush mmx fxsr sse sse2 ss ht syscall nx pdpe1gb rdtscp lm constant_tsc rep_good nopl xtopology cpuid pni pclmulqdq ssse3 fma cx16 pcid sse4_1 sse4_2 x2apic movbe popcnt aes xsave avx f16c rdrand hypervisor lahf_lm abm 3dnowprefetch\n\n"
"processor\t: 1\nvendor_id\t: GenuineIntel\nmodel name\t: Intel(R) Core(TM) i5-8250U CPU @ 1.60GHz\n"
"flags\t\t: fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov pat pse36 clflush mmx fxsr sse sse2 ss ht syscall nx pdpe1gb rdtscp lm constant_tsc rep_good nopl xtopology cpuid pni pclmulqdq ssse3 fma cx16 pcid sse4_1 sse4_2 x2apic movbe popcnt aes xsave avx f16c rdrand hypervisor lahf_lm abm 3dnowprefetch\n\n";
#else
static const char *FAKE_CPUINFO =
"processor\t: 0\nBogoMIPS\t: 50.00\nFeatures\t: fp asimd evtstrm aes pmull sha1 sha2 crc32\n"
"CPU implementer\t: 0x41\nCPU architecture: 8\nCPU variant\t: 0x0\nCPU part\t: 0xd03\nCPU revision\t: 4\n\n"
"processor\t: 1\nBogoMIPS\t: 50.00\nFeatures\t: fp asimd evtstrm aes pmull sha1 sha2 crc32\n"
"CPU implementer\t: 0x41\nCPU architecture: 8\nCPU variant\t: 0x0\nCPU part\t: 0xd03\nCPU revision\t: 4\n\n"
"processor\t: 2\nBogoMIPS\t: 50.00\nFeatures\t: fp asimd evtstrm aes pmull sha1 sha2 crc32\n"
"CPU implementer\t: 0x41\nCPU architecture: 8\nCPU variant\t: 0x0\nCPU part\t: 0xd03\nCPU revision\t: 4\n\n"
"processor\t: 3\nBogoMIPS\t: 50.00\nFeatures\t: fp asimd evtstrm aes pmull sha1 sha2 crc32\n"
"CPU implementer\t: 0x41\nCPU architecture: 8\nCPU variant\t: 0x0\nCPU part\t: 0xd03\nCPU revision\t: 4\n\n"
"processor\t: 4\nBogoMIPS\t: 50.00\nFeatures\t: fp asimd evtstrm aes pmull sha1 sha2 crc32\n"
"CPU implementer\t: 0x41\nCPU architecture: 8\nCPU variant\t: 0x0\nCPU part\t: 0xd03\nCPU revision\t: 4\n\n"
"processor\t: 5\nBogoMIPS\t: 50.00\nFeatures\t: fp asimd evtstrm aes pmull sha1 sha2 crc32\n"
"CPU implementer\t: 0x41\nCPU architecture: 8\nCPU variant\t: 0x0\nCPU part\t: 0xd03\nCPU revision\t: 4\n\n"
"processor\t: 6\nBogoMIPS\t: 50.00\nFeatures\t: fp asimd evtstrm aes pmull sha1 sha2 crc32\n"
"CPU implementer\t: 0x41\nCPU architecture: 8\nCPU variant\t: 0x0\nCPU part\t: 0xd03\nCPU revision\t: 4\n\n"
"processor\t: 7\nBogoMIPS\t: 50.00\nFeatures\t: fp asimd evtstrm aes pmull sha1 sha2 crc32\n"
"CPU implementer\t: 0x41\nCPU architecture: 8\nCPU variant\t: 0x0\nCPU part\t: 0xd03\nCPU revision\t: 4\n\n"
"Hardware\t: Generic DT based system\nRevision\t: 0000\nSerial\t\t: 0000000000000000\n";
#endif

static const char *FAKE_CGROUP =
"12:pids:/user.slice/user-0.slice/session-1.scope\n"
"11:memory:/user.slice/user-0.slice/session-1.scope\n"
"10:devices:/user.slice/user-0.slice/session-1.scope\n"
"9:cpu,cpuacct:/user.slice/user-0.slice/session-1.scope\n"
"8:blkio:/user.slice/user-0.slice/session-1.scope\n"
"7:net_cls,net_prio:/\n6:freezer:/\n5:perf_event:/\n4:hugetlb:/\n3:cpuset:/\n"
"2:name=systemd:/user.slice/user-0.slice/session-1.scope\n1:rdma:/\n"
"0::/user.slice/user-0.slice/session-1.scope\n";

static int hidden_sys(const char *path) {
    return path && !strncmp(path, "/sys/fs/selinux", 15);
}

static int handle(const char *path) {
    if (!path) return -1;
    if (hidden_sys(path)) { errno = ENOENT; return -2; }
    if (is_self_path(path, "status"))    return fd_status();
    if (is_self_path(path, "maps"))      return fd_scrubbed("/proc/self/maps");
    if (is_self_path(path, "smaps"))     return fd_scrubbed("/proc/self/smaps");
    if (is_self_path(path, "mountinfo")) return fd_static(FAKE_MOUNTINFO);
    if (is_self_path(path, "mounts"))    return fd_static(FAKE_MOUNTS);
    if (is_self_path(path, "cgroup"))    return fd_static(FAKE_CGROUP);
    if (!strcmp(path, "/proc/version"))  return fd_static(FAKE_VERSION);
    if (!strcmp(path, "/proc/cpuinfo"))  return fd_static(FAKE_CPUINFO);
    return -1;
}

/* -2 表示"假装不存在" */
#define DISPATCH(path, flags, fallback) \
    do { \
        int _r = handle(path); \
        if (_r >= 0) return _r; \
        if (_r == -2) return -1; \
        return fallback; \
    } while (0)

int open(const char *path, int flags, ...) {
    init_syms();
    mode_t m = 0;
    if (flags & O_CREAT) { va_list a; va_start(a, flags); m = (mode_t)va_arg(a, int); va_end(a); }
    DISPATCH(path, flags, real_open(path, flags, m));
}

int open64(const char *path, int flags, ...) {
    init_syms();
    mode_t m = 0;
    if (flags & O_CREAT) { va_list a; va_start(a, flags); m = (mode_t)va_arg(a, int); va_end(a); }
    DISPATCH(path, flags, real_open64 ? real_open64(path, flags, m) : real_open(path, flags, m));
}

int openat(int dirfd, const char *path, int flags, ...) {
    init_syms();
    mode_t m = 0;
    if (flags & O_CREAT) { va_list a; va_start(a, flags); m = (mode_t)va_arg(a, int); va_end(a); }
    DISPATCH(path, flags, real_openat(dirfd, path, flags, m));
}

int openat64(int dirfd, const char *path, int flags, ...) {
    init_syms();
    mode_t m = 0;
    if (flags & O_CREAT) { va_list a; va_start(a, flags); m = (mode_t)va_arg(a, int); va_end(a); }
    DISPATCH(path, flags, real_openat64 ? real_openat64(dirfd, path, flags, m)
                                        : real_openat(dirfd, path, flags, m));
}

FILE *fopen(const char *path, const char *mode) {
    init_syms();
    int fd = handle(path);
    if (fd >= 0) {
        FILE *fp = fdopen(fd, mode);
        if (fp) return fp;
        close(fd);
    }
    if (fd == -2) { errno = ENOENT; return NULL; }
    return real_fopen(path, mode);
}

int access(const char *path, int mode) {
    if (hidden_sys(path)) { errno = ENOENT; return -1; }
    if (!c_access) c_access = (int (*)(const char *, int))dlsym(RTLD_NEXT, "access");
    return c_access ? c_access(path, mode) : -1;
}

int faccessat(int dirfd, const char *path, int mode, int flags) {
    if (hidden_sys(path)) { errno = ENOENT; return -1; }
    if (!c_faccessat) c_faccessat = (int (*)(int, const char *, int, int))dlsym(RTLD_NEXT, "faccessat");
    return c_faccessat ? c_faccessat(dirfd, path, mode, flags) : -1;
}

/* 缓存符号指针，避免频繁 dlsym */
int stat(const char *path, struct stat *st) {
    if (hidden_sys(path)) { errno = ENOENT; return -1; }
    if (!c_stat) c_stat = (int (*)(const char *, struct stat *))dlsym(RTLD_NEXT, "stat");
    return c_stat ? c_stat(path, st) : -1;
}

int lstat(const char *path, struct stat *st) {
    if (hidden_sys(path)) { errno = ENOENT; return -1; }
    if (!c_lstat) c_lstat = (int (*)(const char *, struct stat *))dlsym(RTLD_NEXT, "lstat");
    return c_lstat ? c_lstat(path, st) : -1;
}

int fstatat(int dirfd, const char *path, struct stat *st, int flags) {
    if (hidden_sys(path)) { errno = ENOENT; return -1; }
    if (!c_fstatat) c_fstatat = (int (*)(int, const char *, struct stat *, int))dlsym(RTLD_NEXT, "fstatat");
    return c_fstatat ? c_fstatat(dirfd, path, st, flags) : -1;
}

int statx(int dirfd, const char *path, int flags, unsigned int mask, struct statx *buf) {
    if (hidden_sys(path)) { errno = ENOENT; return -1; }
    if (!c_statx) c_statx = (int (*)(int, const char *, int, unsigned int, struct statx *))dlsym(RTLD_NEXT, "statx");
    return c_statx ? c_statx(dirfd, path, flags, mask, buf) : -1;
}

int gethostname(char *name, size_t len) {
    size_t n;
    if (!name || len == 0) return -1;
    n = strlen(FAKE_HOST);
    if (n >= len) n = len - 1;
    memcpy(name, FAKE_HOST, n);
    name[n] = '\0';
    return 0;
}

int uname(struct utsname *buf) {
    typedef int (*uname_f)(struct utsname *);
    uname_f real_uname = (uname_f)dlsym(RTLD_NEXT, "uname");
    if (!real_uname) return -1;
    int rc = real_uname(buf);
    if (rc == 0) {
        snprintf(buf->release, sizeof buf->release, "%s", FAKE_REL);
        snprintf(buf->version, sizeof buf->version, "#1 SMP Debian 4.9.320-2 (2022-06-02)");
        snprintf(buf->nodename, sizeof buf->nodename, "%s", FAKE_HOST);
    }
    return rc;
}
