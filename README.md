# NapCat 4.18.54（个人改版 · 非官方）

[![Version](https://img.shields.io/badge/version-4.18.54-blue)](https://github.com/keliandexiaobingCN/napcat-fork/releases)
[![License](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-arm64%20%2F%20x86_64%20Linux-green)](#)
[![Release](https://img.shields.io/github/v/release/keliandexiaobingCN/napcat-fork?color=orange)](https://github.com/keliandexiaobingCN/napcat-fork/releases)

> ⚠️ **非官方版本，请注意辨别**
> 原版 NapCat 已停更并清空仓库。本仓库是个人基于 NapCat 最后开源版本 **4.18.41** 继续修改的版本，与 NapCat 官方、腾讯均无任何关系。
> 禁止任何商业交易、买卖、付费分发等行为；仅供学习研究，账号风险自负。

## 简介

在 NapCat 4.18.41 基础上继续维护的个人改版，面向 arm64 Linux（含 Android proot）与 x86_64 Linux 环境，做了反检测加固与 QQ 版本适配。

> 注意：v4.18.54 开始对 Linux x86_64 进行研发，Linux x86 版本尚未实际测试，可能存在 bug；本版本对 arm64 做了小范围更新。

## 特性

| | 特性 | 说明 |
|---|---|---|
| 🛡️ | 反检测中间层 | LD_PRELOAD 注入，隐藏 TracerPid / Seccomp / Android 路径 / 挂载信息，伪装内核、主机名、CPU |
| 🧩 | QQ 版本适配 | 补齐 `3.2.35-54395-arm64` 与 `3.2.36-55173-arm64` 的 QAe（MoeHoo）偏移表与 appid / QUA |
| 🧹 | 日志修复 | 修复日志清理竞态导致的 `File already deleted` 警告 |
| 🔄 | 兼容性 | 兼容 35 及 36 版本 |
| 📦 | 通用安装包 | 自带依赖与反检测中间层，一条命令安装 |
| 🖥️ | x86_64 支持 | 可移植 `launcher.c` 中间层与交叉编译支持（研发中，尚未实际测试，可能存在 bug） |

## 环境要求

- arm64 Linux（Android proot / Termux / 容器 均可）
- 设备内核版本高于 4.9（推荐）
- Linux QQ 3.2.35-54395 arm64 `.deb`（本仓库不包含 QQ 客户端，支持直接传下载链接安装）

## 安装

### 方式一：通用安装包（推荐）

1. 到 [Releases](https://github.com/keliandexiaobingCN/napcat-fork/releases) 下载 `napcat-4.18.54-arm64-generic.tar.gz`
2. 解压并安装 Linux QQ（把 `<qqlinux版本下载链接>` 换成 Linux QQ arm64 `.deb` 的下载链接；也支持直接传本地 `.deb` 路径）：

```sh
tar xzf napcat-4.18.54-arm64-generic.tar.gz
cd napcat-4.18.54-arm64-generic
sh install.sh <qqlinux版本下载链接>
```

> 只想安装 Linux QQ 也可以单独执行：`sh install.sh <qqlinux版本下载链接>`。
> 默认安装到当前用户目录（`~/napcat`），也可用 `PREFIX=/自定义目录 sh install.sh ...` 指定。
> 安装脚本会自动检测 `deps/` 中的离线依赖版本：宿主机已装版本不低于离线包时跳过旧依赖；若宿主机版本较低，会先检查在线新版本，有则自动下载安装新版本，没有或在线检查失败则回退安装离线包。

3. 启动：

```sh
sh run.sh
```

4. 启动后 NapCat WebUI 默认监听 `http://127.0.0.1:6099`（token 见启动日志），数据与配置在 `~/napcat/`（即 `$PREFIX/napcat/`）。

### 方式一（x86_64，研发中，尚未测试）

1. 下载 `napcat-4.18.54-x86_64-generic.tar.gz`
2. 解压并安装 Linux QQ（支持下载链接或本地 `.deb`）：

```sh
tar xzf napcat-4.18.54-x86_64-generic.tar.gz
cd napcat-4.18.54-x86_64-generic
sh install.sh <qqlinux版本下载链接>
```

3. 启动：`sh run.sh`

> ⚠️ Linux x86_64 版本尚未实际测试，可能存在 bug。x86_64 包已内置 153 个 Ubuntu 22.04（jammy）离线依赖（含 Xvfb、GTK3、libasound2 等），安装脚本同样会检测版本、跳过旧包并优先使用在线新版本。仓库内的安装脚本位于 `installer/install-arm64.sh` 与 `installer/install-x86_64.sh`。

### 方式二：从源码重新打包

```bash
python build/repack.py <base_payload.tar.gz> [outdir]
```

脚本把仓库里的 `napcat/` 覆盖进底包，输出新的 payload `.tar.gz`。

## 从 git 更新

### 1. 获取最新代码

```bash
git clone https://github.com/keliandexiaobingCN/napcat-fork.git
cd napcat-fork
# 之后更新：
git pull origin main
```

### 2. 更新失败怎么办

| 现象 / 报错 | 原因 | 处理 |
|---|---|---|
| `fatal: refusing to merge unrelated histories` / `have diverged` / `non-fast-forward` | 仓库历史被重写过（压缩为单条提交），本地旧克隆与远端分叉 | `git fetch origin` 后 `git reset --hard origin/main`（本地有改动就先 `git stash`） |
| `Could not resolve host` / 连接超时 / TLS 错误 | 网络问题（代理/墙） | 重试；或配置代理 `git config --global http.proxy http://127.0.0.1:7890` 后再 `git pull` |
| `Authentication failed` / 403 | GitHub 凭据过期或无权限 | 重新登录（Git Credential Manager）或改用 HTTPS + PAT |
| 拉下来了但设备还是旧版本 | 只更新了仓库，没同步到设备 | 按下面「同步到设备」执行；或直接用 `build/repack.py` 重新打包后覆盖 |
| 更新后启动异常 | 覆盖不完整 / 残留旧文件 | 恢复备份（安装时旧文件有 `.bak*`），或 `git reset --hard v4.18.54` 回到本次发布版本 |

### 3. 同步到设备（Android proot 场景）

```bash
# 以实际路径为准：B=/data/data/com.astrbot.astrbot_bubble/files
# BR=$B/usr/var/lib/proot-distro/installed-rootfs/ubuntu
adb push napcat/napcat.mjs /sdcard/Download/napcat.mjs
adb shell "su -c 'cp <BR>/root/napcat/napcat.mjs <BR>/root/napcat/napcat.mjs.bak && cp /sdcard/Download/napcat.mjs <BR>/root/napcat/napcat.mjs'"
# 重启 NapCat 后验证：
# 启动日志应显示 NapCat.Core Version: 4.18.54，WebUI 版本接口返回 4.18.54
```

### 4. 回滚

```bash
git fetch --tags
git checkout v4.18.54      # 回到本次发布
# 或
git reset --hard origin/main
```

## 目录结构

```
napcat/      NapCat 运行时（napcat.mjs 补丁版 + static/ + node_modules/）
shim/        反检测中间层 C 源码与编译脚本（build_shim.sh）
tools/       逆向 / 补丁工具（符号、偏移、反汇编辅助脚本）
docs/        部署与排查文档
build/       重新打包脚本（repack.py）
```

## 更新日志

见 [CHANGELOG.md](CHANGELOG.md)。

### v4.18.54

- 新增反检测中间层：隐藏 TracerPid / Seccomp 等 ptrace 痕迹
- 清理 /proc/self/maps 中的 Android 路径与注入器痕迹
- 伪装内核版本、主机名、CPU 与挂载信息为 Debian 环境
- 隐藏 /sys/fs/selinux 等 Android 特征
- Container / JS / Cmdline / Maps / Window 五组反检测生效
- 运行库改名 libqt5quick.so，路径去除 napcat 字样
- 补齐 3.2.35 与 3.2.36 的偏移表（QAe）更新
- 已完美兼容 35 及 36 版本，如有报错可能是因为手机太老或其他原因

## 免责声明

- 本项目为非官方个人改版，与 NapCat 官方、腾讯无关。
- 仅供学习研究，禁止商业用途；使用本项目产生的任何账号风险（风控、封号等）由使用者自行承担。
- 不得用于违法违规用途。

## 许可

- 本仓库修改部分：[PolyForm Noncommercial License 1.0.0](LICENSE)
- 上游 NapCat 部分：NapCat Limited Redistribution License（版权归原作者所有），见 [NOTICE.md](NOTICE.md)

## 致谢

- NapCatQQ 原作者及社区
