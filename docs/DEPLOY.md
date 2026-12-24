# NapCat 加固部署清单

面向 Ubuntu arm64、NapCat v4.18.42 + QQ 3.2.35-54395。
每一步都写了**怎么验证它真的生效**，没验证的步骤等于没做。

---

## 0. 前置检查

```bash
# 架构必须是 aarch64，本包只适用于 arm64
uname -m                      # 期望 aarch64

# QQ 版本必须精确匹配 3.2.35-54395，差一个 build 号偏移就全错
grep -E '"version"|"buildVersion"' /opt/QQ/resources/app/package.json
# 期望 "version": "3.2.35-54395"  "buildVersion": 54395
```

版本不匹配就**不要装**。偏移表只对 3.2.35-54395 有效，别的版本要么补新偏移，要么回退。

---

## 1. 专用账号（不要用 root）

原版 `launcher.sh` 是 `cd /root` + root 身份跑，等于整个 QQ 进程组拿到 root。改成专用普通用户。

```bash
sudo useradd -r -m -d /home/napcat -s /usr/sbin/nologin napcat
sudo mkdir -p /home/napcat/napcat
sudo chown -R napcat:napcat /home/napcat
```

QQ 本体仍在 `/opt/QQ`（只读即可），NapCat 数据放 `/home/napcat/napcat`。

**验证**：
```bash
sudo -u napcat id          # 应为 uid=... (napcat) 且无 sudo 组
```

---

## 2. 安装 QQ 与依赖

```bash
# 离线包装的是 debs 目录，先确认
tar -tzf napcat-v4.18.42-offline3-qq3.2.35-54395-arm64.tar.gz | grep debs | head

# 依赖（Xvfb 是无头必需的）
sudo apt install -y xvfb libgbm1 libasound2t64 libnss3 libxss1 libxtst6 \
                    libgtk-3-0t64 fonts-noto-cjk

# 装 QQ
sudo dpkg -i QQ_3.2.35_261103_arm64_01.deb || sudo apt -f install -y
```

**验证**：
```bash
/opt/QQ/qq --version 2>/dev/null | head -1
ls -l /opt/QQ/resources/app/wrapper.node     # 必须是 147,183,032 字节
```
`wrapper.node` 大小不对说明装的不是这个 build，偏移会失效。

---

## 3. 放入 NapCat

```bash
sudo tar -xzf napcat-v4.18.42-offline3-qq3.2.35-54395-arm64.tar.gz -C /tmp
sudo cp -r /tmp/package/files/napcat/* /home/napcat/napcat/
sudo cp /tmp/package/files/libnapcat_launcher.so /home/napcat/
sudo chown -R napcat:napcat /home/napcat
```

> `launcher.sh` 在包根 `package/files/`，不在 `napcat/` 子目录里，别漏抄。

**验证偏移表已就位**：
```bash
# 验证偏移表已就位
grep -o '3.2.35-54395-arm64' /home/napcat/napcat/napcat.mjs | wc -l    # 必须是 2
node --check /home/napcat/napcat/napcat.mjs && echo OK
```

### 关于 libnapcat_launcher.so 的真实行为

反编译字符串确认它**不需要 root**，只做三件事：

1. hook `fopen` / `fopen64` / `open64`
2. 命中 `/opt/QQ/resources/app/package.json` 时，把 `"main"` 改写为指向生成的 `loadNapCat.js`
3. 用 `memfd` 把 JS 内容喂给 QQ 的 main 加载

符号表里**没有** `getuid`/`setuid`/`setgid`/`chmod`/`chown`，所以原版 `launcher.sh` 里的 `cd /root` + root 身份是**多余的**，换成普通用户可以正常工作。

但它对工作目录有硬要求：

```js
// loadNapCat.js
const mainPath = process.env.NAPCAT_MAIN_PATH || path.join(__dirname, 'napcat.mjs');
```

`__dirname` 就是 `.so` 写出 `loadNapCat.js` 的那个目录（即 **cwd**）。所以：

- `WorkingDirectory` **必须**是放着 `napcat.mjs` 的目录，否则 import 找不到入口
- 该目录对 `napcat` 用户**必须可读**（`.so` 要能写/跳过 `loadNapCat.js`）
- QQ 用的是自己内嵌的 Node，**不需要系统装 node**（验证用的 `node --check` 在你自己的机器上跑即可）

---

## 4. 配置文件

```bash
sudo cp deploy/napcat.json /home/napcat/napcat/napcat.json
sudo cp deploy/webui.json  /home/napcat/napcat/webui.json
sudo chown napcat:napcat /home/napcat/napcat/*.json
```

两份文件的要点：

| 项 | 默认值（危险） | 本基线 | 理由 |
|---|---|---|---|
| `webui.host` | `::`（所有网卡） | `127.0.0.1` | 默认对公网开 WebUI，任何人可试 token |
| `webui.accessControlMode` | `none` | `whitelist` | 只留本机 |
| `webui.enable2FA` | `false` | 建议开 | 多一层 |
| `bypass.process/container/js` | `true` | `false` | 机器人用不到，少改一处环境就少一个特征 |
| `fileLog` | `false` | `true` | **出问题必须能回看**，否则又是盲猜 |

> `bypass.hook/window/module` 保持 `true`：这三个是 QQ 自身启动必需的，关了 QQ 起不来。

**验证 WebUI 只在本机**：
```bash
ss -tlnp | grep 6099          # 应显示 127.0.0.1:6099，不是 0.0.0.0:6099 或 *:6099
```
远程访问走 SSH 隧道：
```bash
ssh -L 6099:127.0.0.1:6099 user@server
```

---

## 5. systemd 单元

```bash
sudo cp deploy/napcat.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now napcat
```

单元里几个关键项（`deploy/napcat.service`）：

- `User=napcat` / `Group=napcat` — 非 root
- `Restart=always` + `RestartSec=20` — 崩了自动起
- `StartLimitIntervalSec=300` / `StartLimitBurst=5` — **5 分钟内起 5 次还失败就停手**，避免疯狂重连把账号往死里送
- `MemoryMax=2G` — 防内存泄漏拖垮机器
- `NoNewPrivileges=true` / `PrivateTmp=true` — 减少权限面

**验证**：
```bash
systemctl status napcat
journalctl -u napcat -f
```

---

## 5.5 一键体检（`verify-online.sh`）

前四节装完之后，跑一次体检取代逐条手敲：

```bash
bash verify-online.sh                 # 默认 /home/napcat
bash verify-online.sh /root/napcat    # 老路径
```

它只读不写，8 个检查组全部覆盖，每项给 `OK` / `WARN` / `FAIL`：

| 组 | 查什么 |
|---|---|
| 1 | `uname -m` 是否 aarch64、QQ 版本是否 3.2.35-54395、`wrapper.node` 是否 147,183,032 字节 |
| 2 | `napcat.mjs` 里两个偏移表项、四个偏移值、版本号、两处退避补丁是否都在 |
| 3 | systemd `User` 是否 `napcat`（非 root）、专用账号是否存在 |
| 4 | 两个 JSON 是否合法、`webui.host`/`accessControlMode`/`fileLog` 是否已收紧 |
| 5 | `ss -tlnp` 里 6099 是否只绑 127.0.0.1（**暴露在公网就是 FAIL**） |
| 6 | 服务是否 active、重启次数是否偏多 |
| 7 | 日志里 `NativePacketClient Hook 初始化成功` 出现没、表1 是否命中、`error install`/`prepare` 具体失败步 |
| 8 | QQ 数据目录是否落在持久位置 |

退出码 = FAIL 数量，可以直接接 CI 或 `&&` 链。

> 脚本对目标机环境做了降级：没有 `python3`/`python` 就跳过 JSON 内容检查（只查存在性），不会误报。
> 已知的 `PacketHandler 初始化失败: error hook` 会被标成 **WARN 并注明"预期内"**，不算失败——详见 `FINDINGS-error-hook.md`。

---

## 6. 启动后的健康检查

启动约 30 秒后看日志，按顺序应出现：

```
[QQ版本兼容性检测] 当前版本Appid未内置 通过Major获取     ← 正常兜底，不是错误
[Core] NapCat.Core Version: 4.18.42                     ← 版本号已改
[Packet] [PacketClient] NativePacketClient Hook 初始化成功 platform=linux.arm64
正在快速登录  <你的QQ号>
```

一条命令抓关键行：
```bash
journalctl -u napcat --since "5 min ago" | grep -E "Version:|Hook 初始化|快速登录|PacketHandler"
```

判定：

| 现象 | 含义 | 处理 |
|---|---|---|
| `Hook 初始化成功` + 能发消息 | 表1 偏移正确，主体可用 | ✅ |
| `PacketHandler 初始化失败: error hook` | 表2 指向数据区，MoeHoo 起不来 | ⚠️ 已知，见下 |
| `NapCat.Core Version: 4.18.42` | 版本改动生效 | ✅ |
| `error install` / `error prepare send` / `error prepare recv` | 只走 `puts`（stdout → journal），**不进日志文件** | 用 `journalctl` 才能看到 |
| `未找到对应版本的偏移数据` | 表2 没命中 | 检查版本号是否 54395 |
| `PacketBackend 不支持当前QQ版本架构` | 表1 没命中 | 同上，且此时完全不能收发 |

`error hook` **不影响收消息**（如果出现，说明 MoeHoo 挂了但 napi2native 那条路还活着）。详见 `FINDINGS-error-hook.md`。

---

## 7. 踢下线时抓证据

被踢的那一刻，NapCat 会打这几行，**必须抓到 `tipsDesc` 原文**才能定性：

```bash
bash captkick.sh
```

或手动：
```bash
journalctl -u napcat | grep -E "KickedOffLine|SelfOffline|账号状态变更|正在重启 Worker"
```

拿到 `tipsTitle`/`tipsDesc` 后对着这张表看：

| tipsDesc 含 | 大概率原因 | 方向 |
|---|---|---|
| 「异常」「外挂」「第三方」 | 环境/行为判定 | 见 README 判定树 |
| 「异地」「安全」「设备」 | 登录态/设备指纹漂移 | 固化 machine-id，别频繁换出口 IP |
| 「版本过低」 | QQ 太老 | 升级 |
| 什么都没有，静默掉线 | 网络或服务端限流 | 看是否有大量重连 |

**这一步不做，后面所有加固都是盲打。**

---

## 7.5 被踢后的重连退避（本包已内置）

原版逻辑：被踢 → 等 `kickedDelayMs`（默认 3500ms）→ 立刻重启登录服务。等于**被踢后 3.5 秒就用同一台机器、同一个 IP 再登一次**，连踢几轮就是非常明显的自动化特征。

本包改了两级退避（`napcat.mjs` 的 `qAe` 函数，`0x82783` 附近）：

| 场景 | 原版 | 本包 |
|---|---|---|
| 被踢（`KickedOffLine`） | 固定 3500ms | 指数退避：3.5s → 7s → 14s → 28s → 56s → 112s → 224s → 448s → 600s 封顶 |
| 静默掉线（`SelfOffline`） | 固定 60s | 不变（60s，这类通常是网络抖动，快速恢复是对的） |

两个附加行为：

1. **±20% 随机抖动**：避免多个实例在同一毫秒集体重连。
2. **1 小时静默自动清零**：如果距上次被踢超过 36e5 ms，连踢计数归零，重新从 3.5s 开始。这样偶发一次被踢不会让正常重连等 10 分钟。

实际效果（`tools/verify-kickbackoff.mjs` 实测）：

```
第  1 次   3723 ms        第  7 次 249692 ms
第  2 次   8168 ms        第  8 次 515270 ms
第  3 次  15167 ms        第  9 次 646664 ms  ← 封顶
第  4 次  23010 ms        第 10 次 595571 ms
第  5 次  64077 ms        第 11 次 665560 ms
第  6 次 121067 ms        第 12 次 550341 ms

前 12 次累计等待 57.6 分钟（原版 0.70 分钟）
稳态约 6 次/小时（原版 1029 次/小时）
```

**验证补丁在包里**：
```bash
grep -c 'Math.min(i \* Math.pow(2, k - 1), 6e5)' /home/napcat/napcat/napcat.mjs   # 1
grep -c 'let s = !1, a, k = 0, m = 0;'          /home/napcat/napcat/napcat.mjs   # 1
```

**验证它真的在工作**：被踢一次后看 journal，`正在重启 Worker` 之间应至少隔 3.5 秒且逐次拉长：
```bash
journalctl -u napcat | grep -E "KickedOffLine|正在重启 Worker" | tail -20
```

> 同时 `deploy/napcat.service` 里的 `StartLimitIntervalSec=300` / `StartLimitBurst=5` 是第二道闸：5 分钟内起 5 次仍失败，systemd 直接停手，不再把账号往死里送。

---

## 8. 登录态持久化（最容易被忽略、也最常导致反复踢）

QQ 的登录态绑在设备上。容器重建、换机器、换 IP 都会让它认为"这是新设备"。

```bash
# 裸机：记录当前 machine-id
cat /etc/machine-id
# 容器：必须固定，否则每次重建都是新设备
docker run -v /宿主/machine-id:/etc/machine-id:ro ...
```

QQ 数据目录（`~/.config/QQ` 或 `~/文档/QQ`）必须挂持久卷，不能放在容器可写层。丢了就要重新扫码，而频繁重新登录本身就是风控信号。

**验证**：
```bash
ls -la /home/napcat/.config/QQ/     # 应有登录后的数据
# 重启服务后再看，数据应还在
sudo systemctl restart napcat && sleep 30
ls -la /home/napcat/.config/QQ/
```

---

## 9. 收尾核对

```bash
# 一条命令全过（退出码 = FAIL 数，0 表示全过）
bash verify-online.sh
```

手工核对版：

```bash
# 全部通过才算部署完成
grep -o '3.2.35-54395-arm64' /home/napcat/napcat/napcat.mjs | wc -l   # 2
grep -o 'let s = !1, a, k = 0, m = 0;' /home/napcat/napcat/napcat.mjs | wc -l   # 1（被踢退避）
grep -o '_ncRetry' /home/napcat/napcat/napcat.mjs | wc -l             # 7（断线退避）
node --check /home/napcat/napcat/napcat.mjs                            # OK
ss -tlnp | grep 6099                                                   # 127.0.0.1，不是 0.0.0.0
systemctl is-active napcat                                             # active
journalctl -u napcat | grep -c "Hook 初始化成功"                        # ≥1
```

> `grep -c` 数的是**匹配行数**，不是出现次数——`napcat.mjs` 里 `_ncRetry` 一行出现多次，要用 `grep -o | wc -l`。

---

## 已知遗留

| 问题 | 影响 | 状态 |
|---|---|---|
| `error hook` | MoeHoo 的 `onSend/onRecv/onCmd` 包级监听不可用；收发消息不受影响；唯一被影响的功能是本地数据库辅助（走服务端回退） | 未解决，缺 `wrapper.node` 无法重定位表2 |
| 离线包缺 `base` 组件 | 用离线安装器会报依赖错 | 需要补 base 包，或手动 dpkg |
| 上游无 4.18.42 | 报错日志里的 `releases/tag/v4.18.42` 链接 404 | 无害，纯显示 |
