#!/bin/sh
# NapCat 4.18.54 通用安装脚本（arm64 Linux / Android proot / Termux）
# 用法: sh install.sh <qqlinux版本下载链接|linuxqq-3.2.35-54395-arm64.deb>
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
PREFIX=${PREFIX:-${HOME:-/root}}

mkdir -p "$PREFIX/napcat" "$PREFIX/.libs"
cp -a "$HERE/napcat/." "$PREFIX/napcat/"
cp -a "$HERE/loadNapCat.js" "$PREFIX/loadNapCat.js"
cp -a "$HERE/shim/lib/." "$PREFIX/.libs/"
chmod 755 "$PREFIX/.libs/libnss_compat.so.2" "$PREFIX/.libs/libqt5quick.so" 2>/dev/null || true

QQ_SPEC="${1:-}"
if command -v dpkg >/dev/null 2>&1; then
  if [ -d "$HERE/deps" ]; then
    TMP_DIR="${TMPDIR:-/tmp}/napcat-deps-$$"
    mkdir -p "$TMP_DIR"
    trap 'rm -rf "$TMP_DIR"' 0
    : > "$TMP_DIR/selected"
    : > "$TMP_DIR/upgrade"
    : > "$TMP_DIR/online"
    for d in "$HERE"/deps/*.deb; do
      [ -f "$d" ] || continue
      pkg=$(dpkg-deb -f "$d" Package 2>/dev/null || true)
      ver=$(dpkg-deb -f "$d" Version 2>/dev/null || true)
      if [ -z "$pkg" ] || [ -z "$ver" ]; then
        printf '%s\t%s\t%s\n' "-" "-" "$d" >> "$TMP_DIR/selected"
        continue
      fi
      status=$(dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null || true)
      case "$status" in
        *"install ok installed"*)
          cur=$(dpkg-query -W -f='${Version}' "$pkg" 2>/dev/null || true)
          if [ -n "$cur" ] && dpkg --compare-versions "$cur" ge "$ver" 2>/dev/null; then
            echo "[deps] 跳过旧版本依赖：$pkg $ver（已安装 $cur）"
            continue
          fi
          printf '%s\t%s\t%s\n' "$pkg" "$ver" "$d" >> "$TMP_DIR/upgrade"
          ;;
        *)
          printf '%s\t%s\t%s\n' "$pkg" "$ver" "$d" >> "$TMP_DIR/selected"
          ;;
      esac
    done
    if [ -s "$TMP_DIR/upgrade" ]; then
      if command -v apt-get >/dev/null 2>&1 && command -v apt-cache >/dev/null 2>&1; then
        count=$(wc -l < "$TMP_DIR/upgrade" | tr -d ' ')
        echo "[deps] 检测到 $count 个低于离线包的依赖，检查在线新版本…"
        if apt-get update -o Acquire::http::Timeout=10 -o Acquire::https::Timeout=10 -o Acquire::Retries=1 >/dev/null 2>&1; then
          online_pkgs=""
          while IFS="$(printf '\t')" read -r pkg ver d; do
            cand=$(apt-cache policy "$pkg" 2>/dev/null | sed -n 's/^[[:space:]]*Candidate:[[:space:]]*//p' | head -n 1)
            if [ -n "$cand" ] && [ "$cand" != "(none)" ] && dpkg --compare-versions "$cand" gt "$ver" 2>/dev/null; then
              echo "[deps] 发现在线新版本：$pkg $cand（离线 $ver）"
              printf '%s\t%s\t%s\n' "$pkg" "$ver" "$d" >> "$TMP_DIR/online"
              online_pkgs="$online_pkgs $pkg"
            else
              printf '%s\t%s\t%s\n' "$pkg" "$ver" "$d" >> "$TMP_DIR/selected"
            fi
          done < "$TMP_DIR/upgrade"
          if [ -n "$online_pkgs" ]; then
            echo "[deps] 在线安装新版本：$online_pkgs"
            if ! DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends -o DPkg::Lock::Timeout=30 $online_pkgs; then
              echo "[deps] 在线安装失败，回退离线依赖"
              cat "$TMP_DIR/online" >> "$TMP_DIR/selected"
            fi
          fi
        else
          echo "[deps] 在线检查失败，使用离线依赖"
          cat "$TMP_DIR/upgrade" >> "$TMP_DIR/selected"
        fi
      else
        cat "$TMP_DIR/upgrade" >> "$TMP_DIR/selected"
      fi
    fi
    while IFS="$(printf '\t')" read -r pkg ver d; do
      [ -n "$d" ] || continue
      if [ "$pkg" != "-" ]; then
        echo "[deps] 安装离线依赖：$pkg $ver"
      else
        echo "[deps] 安装离线依赖：$d"
      fi
      dpkg -i --force-depends "$d" >/dev/null 2>&1 || true
    done < "$TMP_DIR/selected"
    dpkg --configure -a >/dev/null 2>&1 || true
  fi
  case "$QQ_SPEC" in
    http://*|https://*)
      QQ_DEB="${TMPDIR:-/tmp}/linuxqq-$$.deb"
      if command -v curl >/dev/null 2>&1; then
        curl -fL --retry 3 -o "$QQ_DEB" "$QQ_SPEC" || { echo "Linux QQ 下载失败: $QQ_SPEC"; exit 1; }
      elif command -v wget >/dev/null 2>&1; then
        wget -O "$QQ_DEB" "$QQ_SPEC" || { echo "Linux QQ 下载失败: $QQ_SPEC"; exit 1; }
      else
        echo "未找到 curl/wget：无法下载 Linux QQ，请手动安装 $QQ_SPEC"; exit 1
      fi
      ;;
    *) QQ_DEB="$QQ_SPEC" ;;
  esac
  if [ -n "$QQ_DEB" ]; then
    if [ -f "$QQ_DEB" ]; then
      dpkg -i "$QQ_DEB" || echo "Linux QQ 安装失败，请手动安装 $QQ_DEB"
    else
      echo "未找到 Linux QQ 安装包: $QQ_DEB"
    fi
  fi
else
  echo "未检测到 dpkg：请手动安装 deps/ 下的依赖包，以及 Linux QQ arm64 .deb"
fi

echo "安装完成。启动: PREFIX=$PREFIX sh $HERE/run.sh"
echo "注意：非官方版本，禁止商业用途。"
