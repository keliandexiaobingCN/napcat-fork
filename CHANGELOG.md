# 更新日志

## v4.18.54

> 本版本对 arm64 做小范围更新；同时开始对 Linux x86_64 进行研发，Linux x86 版本尚未实际测试，可能存在 bug。


> 基于 NapCat 最后版本 4.18.41 继续开发。

- 更新页面与版本检测指向本仓库（`keliandexiaobingCN/napcat-fork`），修复版本号重复 `v` 显示
- 恢复 WebUI 更新提示弹窗（仅提示一次）
- 修复直接访问 `/webui/config` 等子页面时因安装路径隐藏目录导致的 `unknown error`
- 修复更新页获取最新 tag 时命中旧镜像缓存导致版本显示滞后的问题，优先直连 GitHub 并修正解析
- 新增可移植 `launcher.c` 中间层与 x86_64 Linux 研发支持（尚未实际测试，可能存在 bug）
- 通用安装脚本支持直接传入 Linux QQ 下载链接（`sh install.sh <qqlinux版本下载链接>`）
- 移除 root 相关要求与说明，默认安装到用户目录

## v4.18.53

> 基于 NapCat 最后版本 4.18.41 继续开发。

- 补齐 3.2.35 与 3.2.36 的偏移表（QAe）更新
- 已完美兼容 35 及 36 版本，如有报错可能是因为手机太老或其他原因
- 通用安装脚本支持直接传入 Linux QQ 下载链接（`sh install.sh <qqlinux版本下载链接>`）
- 移除 root 相关要求与说明，默认安装到用户目录

## v4.18.52

> 基于 NapCat 最后版本 4.18.41 继续开发。

- 新增反检测中间层：隐藏 TracerPid / Seccomp 等 ptrace 痕迹
- 清理 /proc/self/maps 中的 Android 路径与注入器痕迹
- 伪装内核版本、主机名、CPU 与挂载信息为 Debian 环境
- 隐藏 /sys/fs/selinux 等 Android 特征
- Container / JS / Cmdline / Maps / Window 五组反检测生效
- 运行库改名 libqt5quick.so，路径去除 napcat 字样
