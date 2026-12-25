/*
 * launcher.c — Linux QQ LD_PRELOAD 注入层（x86_64 / arm64 通用源码）
 *
 * 作用：拦截 QQ Electron 读取 resources/app/package.json 与
 * resources/app/loadNapCat.js 的读取操作，把 package.json 的 main
 * 指向当前工作目录下的 loadNapCat.js，并虚拟提供 loadNapCat.js 内容。
 * 工作目录（PREFIX）下同时会真实写出一份 loadNapCat.js 作为兜底。
 *
 * 编译： gcc -shared -fPIC -O2 -o libqt5quick.so launcher.c -ldl
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <errno.h>
#include <limits.h>

static const char *PKG_SUFFIX = "resources/app/package.json";
static const char *JS_SUFFIX  = "resources/app/loadNapCat.js";
static const char *ORIG_MAIN_ASAR  = "\"main\": \"./application.asar/app_launcher/index.js\"";
static const char *ORIG_MAIN_PLAIN = "\"main\": \"./application/app_launcher/index.js\"";

static const char *JS_CONTENT =
    "const path = require('path');"
    "const { pathToFileURL } = require('url');"
    "const CurrentPath = process.env.NAPCAT_BOOTMAIN || path.dirname(__filename);"
    "(async () => {"
    "    await import(pathToFileURL(path.join(CurrentPath, './napcat/napcat.mjs')).href);"
    "})();\n";

static int ends_with(const char *s, const char *suf) {
    if (!s || !suf) return 0;
    size_t a = strlen(s), b = strlen(suf);
    return a >= b && strcmp(s + a - b, suf) == 0;
}

static int debug_on(void) {
    const char *v = getenv("NAPCAT_LAUNCHER_DEBUG");
    return v && *v && strcmp(v, "0") != 0;
}

static void dlog(const char *fmt, ...) {
    if (!debug_on()) return;
    va_list ap;
    va_start(ap, fmt);
    fprintf(stderr, "[launcher] ");
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
}

static int raw_open_read(const char *path) {
    return (int)syscall(SYS_openat, AT_FDCWD, path, O_RDONLY | O_CLOEXEC, 0);
}

/* 读取真实文件，返回 malloc 缓冲区，失败返回 NULL */
static char *read_real_file(const char *path, size_t *out_len) {
    int fd = raw_open_read(path);
    if (fd < 0) return NULL;
    struct stat st;
    if (fstat(fd, &st) != 0 || st.st_size < 0) { close(fd); return NULL; }
    size_t cap = (size_t)st.st_size + 1;
    char *buf = (char *)malloc(cap);
    if (!buf) { close(fd); return NULL; }
    size_t n = 0;
    while (n < (size_t)st.st_size) {
        ssize_t r = read(fd, buf + n, (size_t)st.st_size - n);
        if (r <= 0) break;
        n += (size_t)r;
    }
    close(fd);
    buf[n] = '\0';
    if (out_len) *out_len = n;
    return buf;
}

static int make_memfd(const char *content) {
    if (!content) return -1;
    int fd = (int)syscall(SYS_memfd_create, "napcat_memfd", 0);
    if (fd < 0) return -1;
    size_t len = strlen(content);
    size_t off = 0;
    while (off < len) {
        ssize_t w = write(fd, content + off, len - off);
        if (w <= 0) { close(fd); return -1; }
        off += (size_t)w;
    }
    if (lseek(fd, 0, SEEK_SET) < 0) { close(fd); return -1; }
    return fd;
}

/* package.json 目录 -> 当前工作目录的 POSIX 相对路径 */
static int relative_path(const char *from_dir, const char *to_dir, char *out, size_t outsz) {
    char from[PATH_MAX], to[PATH_MAX];
    if (!realpath(from_dir, from) || !realpath(to_dir, to)) return -1;
    size_t fl = strlen(from), tl = strlen(to);
    if (fl + 2 >= PATH_MAX || tl + 2 >= PATH_MAX) return -1;
    if (from[fl - 1] != '/') { from[fl++] = '/'; from[fl] = '\0'; }
    if (to[tl - 1] != '/')   { to[tl++] = '/';   to[tl] = '\0'; }
    size_t common = 0;
    while (common < fl && common < tl && from[common] == to[common]) common++;
    while (common > 0 && from[common - 1] != '/') common--;
    size_t ups = 0;
    for (size_t i = common; i < fl; i++) if (from[i] == '/') ups++;
    char res[PATH_MAX]; res[0] = '\0';
    for (size_t i = 0; i < ups; i++) {
        if (strlen(res) + 3 >= sizeof res) return -1;
        strcat(res, "../");
    }
    if (common < tl) {
        if (strlen(res) + (tl - common) >= sizeof res) return -1;
        strncat(res, to + common, tl - common);
    }
    size_t rl = strlen(res);
    if (rl > 1 && res[rl - 1] == '/') res[rl - 1] = '\0';
    if (rl == 0) strcpy(res, ".");
    snprintf(out, outsz, "%s", res);
    return 0;
}

static char *build_modified_pkg(const char *path) {
    char resolved[PATH_MAX];
    const char *p = path;
    if (!realpath(path, resolved)) {
        if (path[0] != '/') {
            char alt[PATH_MAX];
            snprintf(alt, sizeof alt, "/opt/QQ/%s", path);
            if (realpath(alt, resolved)) p = resolved;
        }
    } else {
        p = resolved;
    }
    size_t len = 0;
    char *buf = read_real_file(p, &len);
    if (!buf) { dlog("could not read %s: %s", p, strerror(errno)); return NULL; }

    const char *match = ORIG_MAIN_ASAR;
    char *pos = strstr(buf, ORIG_MAIN_ASAR);
    if (!pos) { pos = strstr(buf, ORIG_MAIN_PLAIN); match = ORIG_MAIN_PLAIN; }
    if (!pos) {
        dlog("no known main entry in %s; pass through", p);
        return buf;
    }

    char pkg_dir[PATH_MAX], cwd[PATH_MAX], rel[PATH_MAX], new_main[PATH_MAX + 64];
    snprintf(pkg_dir, sizeof pkg_dir, "%s", p);
    char *slash = strrchr(pkg_dir, '/');
    if (slash) *slash = '\0';
    if (!getcwd(cwd, sizeof cwd)) { free(buf); return NULL; }
    if (relative_path(pkg_dir, cwd, rel, sizeof rel) != 0) { free(buf); return NULL; }
    if (strcmp(rel, ".") == 0)
        snprintf(new_main, sizeof new_main, "\"main\": \"./loadNapCat.js\"");
    else
        snprintf(new_main, sizeof new_main, "\"main\": \"%s/loadNapCat.js\"", rel);

    size_t prefix = (size_t)(pos - buf);
    size_t suffix = strlen(pos + strlen(match));
    size_t nl = strlen(new_main);
    char *out = (char *)malloc(prefix + nl + suffix + 1);
    if (!out) { free(buf); return NULL; }
    memcpy(out, buf, prefix);
    memcpy(out + prefix, new_main, nl);
    memcpy(out + prefix + nl, pos + strlen(match), suffix);
    out[prefix + nl + suffix] = '\0';
    free(buf);
    dlog("intercepted package.json: %s -> %s", p, new_main);
    return out;
}

static char *g_modified_pkg = NULL;
static const char *g_js_content = NULL;

static int handle_target_file(const char *path) {
    if (!path) return -1;
    if (ends_with(path, PKG_SUFFIX)) {
        if (!g_modified_pkg) g_modified_pkg = build_modified_pkg(path);
        if (!g_modified_pkg) return -1;
        return make_memfd(g_modified_pkg);
    }
    if (ends_with(path, JS_SUFFIX)) {
        if (!g_js_content) g_js_content = JS_CONTENT;
        dlog("intercepted loadNapCat.js: %s", path);
        return make_memfd(g_js_content);
    }
    return -1;
}

__attribute__((constructor))
static void launcher_init(void) {
    int fd = (int)syscall(SYS_openat, AT_FDCWD, "loadNapCat.js",
                          O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd >= 0) {
        size_t len = strlen(JS_CONTENT), off = 0;
        while (off < len) {
            ssize_t w = write(fd, JS_CONTENT + off, len - off);
            if (w <= 0) break;
            off += (size_t)w;
        }
        close(fd);
        dlog("loadNapCat.js generated in current directory");
    } else {
        dlog("failed to generate loadNapCat.js in current directory: %s", strerror(errno));
    }
}

/* ---------------- read hooks ---------------- */

extern int open(const char *path, int flags, ...) {
    static int (*real)(const char *, int, ...) = NULL;
    if (!real) real = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open");
    if (!real) { errno = ENOSYS; return -1; }
    if ((flags & O_ACCMODE) == O_RDONLY) {
        int tfd = handle_target_file(path);
        if (tfd >= 0) return tfd;
    }
    if ((flags & O_CREAT) || ((flags & O_TMPFILE) == O_TMPFILE)) {
        va_list ap; va_start(ap, flags);
        mode_t mode = (mode_t)va_arg(ap, int);
        va_end(ap);
        return real(path, flags, mode);
    }
    return real(path, flags);
}

extern int open64(const char *path, int flags, ...) {
    static int (*real)(const char *, int, ...) = NULL;
    if (!real) real = (int (*)(const char *, int, ...))dlsym(RTLD_NEXT, "open64");
    if (!real) return open(path, flags);
    if ((flags & O_ACCMODE) == O_RDONLY) {
        int tfd = handle_target_file(path);
        if (tfd >= 0) return tfd;
    }
    if ((flags & O_CREAT) || ((flags & O_TMPFILE) == O_TMPFILE)) {
        va_list ap; va_start(ap, flags);
        mode_t mode = (mode_t)va_arg(ap, int);
        va_end(ap);
        return real(path, flags, mode);
    }
    return real(path, flags);
}

extern int openat(int dirfd, const char *path, int flags, ...) {
    static int (*real)(int, const char *, int, ...) = NULL;
    if (!real) real = (int (*)(int, const char *, int, ...))dlsym(RTLD_NEXT, "openat");
    if (!real) { errno = ENOSYS; return -1; }
    if ((flags & O_ACCMODE) == O_RDONLY && path) {
        int tfd = handle_target_file(path);
        if (tfd >= 0) return tfd;
    }
    if ((flags & O_CREAT) || ((flags & O_TMPFILE) == O_TMPFILE)) {
        va_list ap; va_start(ap, flags);
        mode_t mode = (mode_t)va_arg(ap, int);
        va_end(ap);
        return real(dirfd, path, flags, mode);
    }
    return real(dirfd, path, flags);
}

extern int openat64(int dirfd, const char *path, int flags, ...) {
    static int (*real)(int, const char *, int, ...) = NULL;
    if (!real) real = (int (*)(int, const char *, int, ...))dlsym(RTLD_NEXT, "openat64");
    if (!real) return openat(dirfd, path, flags);
    if ((flags & O_ACCMODE) == O_RDONLY && path) {
        int tfd = handle_target_file(path);
        if (tfd >= 0) return tfd;
    }
    if ((flags & O_CREAT) || ((flags & O_TMPFILE) == O_TMPFILE)) {
        va_list ap; va_start(ap, flags);
        mode_t mode = (mode_t)va_arg(ap, int);
        va_end(ap);
        return real(dirfd, path, flags, mode);
    }
    return real(dirfd, path, flags);
}

extern FILE *fopen(const char *path, const char *mode) {
    static FILE *(*real)(const char *, const char *) = NULL;
    if (!real) real = (FILE *(*)(const char *, const char *))dlsym(RTLD_NEXT, "fopen");
    if (!real) { errno = ENOSYS; return NULL; }
    if (mode && mode[0] == 'r' && !strchr(mode, '+')) {
        int tfd = handle_target_file(path);
        if (tfd >= 0) {
            FILE *f = fdopen(tfd, mode);
            if (f) return f;
            close(tfd);
        }
    }
    return real(path, mode);
}

extern FILE *fopen64(const char *path, const char *mode) {
    static FILE *(*real)(const char *, const char *) = NULL;
    if (!real) real = (FILE *(*)(const char *, const char *))dlsym(RTLD_NEXT, "fopen64");
    if (!real) return fopen(path, mode);
    if (mode && mode[0] == 'r' && !strchr(mode, '+')) {
        int tfd = handle_target_file(path);
        if (tfd >= 0) {
            FILE *f = fdopen(tfd, mode);
            if (f) return f;
            close(tfd);
        }
    }
    return real(path, mode);
}
