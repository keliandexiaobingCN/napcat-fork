# NapCat 4.18.52（个人改版 · 非官方）

[![Version](https://img.shields.io/badge/version-4.18.52-blue)](https://github.com/keliandexiaobingCN/napcat-fork/releases)
[![License](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-orange)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-arm64%20Linux-green)](#)
[![Release](https://img.shields.io/github/v/release/keliandexiaobingCN/napcat-fork?color=orange)](https://github.com/keliandexiaobingCN/napcat-fork/releases)

> ⚠️ **非官方版本，请注意辨别**
> 原版 NapCat 已停更并清空仓库。本仓库是个人基于 NapCat 最后开源版本 **4.18.41** 继续修改的版本，与 NapCat 官方、腾讯均无任何关系。
> 禁止任何商业交易、买卖、付费分发等行为；仅供学习研究，账号风险自负。

## 简介

在 NapCat 4.18.41 基础上继续维护的个人改版，面向 arm64 Linux（含 Android proot）环境，做了反检测加固与 QQ 版本适配。

## 特性

| | 特性 | 说明 |
|---|---|---|
| 🛡️ | 反检测中间层 | LD_PRELOAD 注入，隐藏 TracerPid / Seccomp / Android 路径 / 挂载信息，伪装内核、主机名、CPU |
| 🧩 | QQ 版本适配 | 补齐 `3.2.35-54395-arm64` 与 `3.2.36-55173-arm64` 的 QAe（MoeHoo）偏移表与 appid / QUA |
| 🧹 | 日志修复 | 修复日志清理竞态导致的 `File already deleted` 警告 |
| 🔄 | 兼容性 | 兼容 35 及 36 版本；推荐 root 机且内核高于 4.9 |
| 📦 | 通用安装包 | 自带依赖与反检测中间层，一条命令安装 |

## 环境要求

- arm64 Linux（Android proot / Termux / 容器 均可），已 root（或具备 `/root` 写权限）
- 设备内核版本高于 4.9（推荐）
- 自备 Linux QQ 3.2.35-54395 arm64 `.deb`（本仓库不包含 QQ 客户端）

## 安装

### 方式一：通用安装包（推荐）

1. 到 [Releases](https://github.com/keliandexiaobingCN/napcat-fork/releases) 下载 `napcat-4.18.52-arm64-generic.tar.gz`
2. 解压并安装（把自备的 Linux QQ `.deb` 路径传进去）：

```sh
tar xzf napcat-4.18.52-arm64-generic.tar.gz
cd napcat-4.18.52-arm64-generic
sh install.sh /path/to/linuxqq_3.2.35-54395_arm64.deb
```

3. 启动：

```sh
sh run.sh
```

4. 启动后 NapCat WebUI 默认监听 `http://127.0.0.1:6099`（token 见启动日志），数据与配置在 `/root/napcat/`。

### 方式二：从源码重新打包

```bash
python build/repack.py <base_payload.tar.gz> [outdir]
```

脚本把仓库里的 `napcat/` 覆盖进底包，输出新的 payload `.tar.gz`。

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

### v4.18.52

- 新增反检测中间层：隐藏 TracerPid / Seccomp 等 ptrace 痕迹
- 清理 /proc/self/maps 中的 Android 路径与注入器痕迹
- 伪装内核版本、主机名、CPU 与挂载信息为 Debian 环境
- 隐藏 /sys/fs/selinux 等 Android 特征
- Container / JS / Cmdline / Maps / Window 五组反检测生效
- 运行库改名 libqt5quick.so，路径去除 napcat 字样
- 补齐 3.2.35 与 3.2.36 的偏移表（QAe）更新
- 已完美兼容 35 及 36 版本，如有报错可能是因为手机太老或其他原因
- 推荐 root 机用，且内核高于 4.9 版本

## 免责声明

- 本项目为非官方个人改版，与 NapCat 官方、腾讯无关。
- 仅供学习研究，禁止商业用途；使用本项目产生的任何账号风险（风控、封号等）由使用者自行承担。
- 不得用于违法违规用途。

## 许可

- 本仓库修改部分：[PolyForm Noncommercial License 1.0.0](LICENSE)
- 上游 NapCat 部分：NapCat Limited Redistribution License（版权归原作者所有），见 [NOTICE.md](NOTICE.md)

## 致谢

- NapCatQQ 原作者及社区
