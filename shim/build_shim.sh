#!/system/bin/sh
# 编译反检测中间层 libnss_compat.so.2 与 launcher 注入层 libqt5quick.so
# 用法（root）:
#   B=/data/data/<你的app>/files sh shim/build_shim.sh
B=${B:?请设置 B=/data/data/<你的app>/files}
HERE=$(cd "$(dirname "$0")" && pwd)
BR=$B/usr/var/lib/proot-distro/installed-rootfs/ubuntu
export LD_LIBRARY_PATH=$B/usr/bin
export PROOT_LOADER=$B/usr/bin/loader
export PROOT_TMP_DIR=$B/usr/tmp
cp "$HERE/src/hideproot.c" "$B/usr/tmp/hideproot.c"
if [ -f "$HERE/src/launcher.c" ]; then cp "$HERE/src/launcher.c" "$B/usr/tmp/launcher.c"; fi
$B/usr/bin/proot -0 -r $BR --link2symlink -b /dev -b /proc -b /sys -b /dev/pts -b $B/usr/tmp:$B/usr/tmp -w /root /usr/bin/env -i HOME=/root PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin /bin/bash -c "mkdir -p /root/.libs && cd /root && gcc -shared -fPIC -O2 -o /root/.libs/libnss_compat.so.2 $B/usr/tmp/hideproot.c -ldl && { [ -f $B/usr/tmp/launcher.c ] && gcc -shared -fPIC -O2 -o /root/.libs/libqt5quick.so $B/usr/tmp/launcher.c -ldl; } && chmod 755 /root/.libs/libnss_compat.so.2 /root/.libs/libqt5quick.so 2>/dev/null || true; ls -l /root/.libs/"
