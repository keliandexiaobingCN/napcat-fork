# NapCat v4.18.41 适配 QQ 3.2.35-54395（arm64）

## 结论

**旧版 LinuxQQ 被腾讯强制下线，不是因为你的账号有问题，是因为客户端太旧。**

- 你原来用的 `3.2.34-53644`，NapCat 表里有它 → 之前一直能跑
- 腾讯推了 `3.2.35-54395`，旧版被服务端拒绝登录
- 新版 build 号 `54395` **不在 NapCat 的偏移表里** → 注入后无法挂钩 → 表现为登录异常/被踢

所以"最近开始踢"的真凶是**强制升级 + 框架未跟进**，而不是 IP、设备态或账号。前面几轮的排查方向可以作废了。

## 补的是什么

NapCat 靠两张字面量表把 `<版本>-<架构>` 映射到 `wrapper.node` 里收发包函数的**文件偏移**。表里没有你的 build，`PacketBackend` 会直接报错退出：

```
[Core] [Packet] PacketBackend 不支持当前QQ版本架构：3.2.35-54395-arm64
```

| 表 | 变量 | 消费点 | 缺失后果 |
|---|---|---|---|
| `SG` | `KK` | `InitSendPacket` → `pkt.init(recv, send)` | **硬失败**，`return !1` |
| `QAe` | `O8` | `NativePacketClient.init` → `MoeHoo.initHook(send, recv, ...)` | 警告并跳过，`?` 兜底 |

两张都得补，已补。

## 四组偏移

`wrapper.node` 的 text 段 `p_vaddr == p_offset == 0`，所以偏移可直接用。

| | 旧 3.2.34-53644 | 新 3.2.35-54395 | 位移 |
|---|---|---|---|
| 表1 `send` | `4AABA5C` | **`4AF347C`** | +0x47A20 |
| 表1 `recv` | `182C534` | **`184D568`** | +0x21034 |
| 表2 `send` | `83D1BD0` | **`842D18C`** | +0x5B5BC |
| 表2 `recv` | `83D5610` | **`8430BCC`** | +0x5B5BC |

### 证据强度

| 检查 | 表1 send | 表1 recv | 表2 send | 表2 recv |
|---|---|---|---|---|
| ±256 字节相似度 | 100% | 91.0% | 100% | 100% |
| ±1024 字节 | 94.2% | 93.6% | 100% | 100% |
| ±16KB | 64.6%¹ | 94.7% | **100%** | **100%** |
| 最佳对齐是否在候选点 | 是 | 是 | 是 | 是 |
| 候选点是否函数入口 | 是 | 是 | n/a² | n/a² |
| 函数长度（到首个 `RET`） | 208→208 | 440→440 | n/a² | n/a² |
| 落在哪个 section | `.text` | `.text` | **`.gcc_except_table`** | **`.gcc_except_table`** |
| 保留编码比例（判 code/data） | 0% | 0% | 8.59% | 37.89% |

¹ 表1 相邻函数改动较多，窗口越大相似度越低属正常。
² 表2 四个点在 ±1MB 内找不到 `RET`，且落在 `.gcc_except_table`（C++ 异常展开元数据）——**它们不是函数入口**。±16KB 100% 相似并非"重定位正确"的证据，恰恰相反：真代码函数在两版之间必然被重排，85,752 字节一字不差说明这是**数据块整体平移**。

**所以表2 的补丁只是"按同样位移跟着挪"，旧值本身就不指向代码，挪过去仍不指向代码。** 结果是 `MoeHoo` 的 `funchook_prepare` 失败，日志打 `[PacketHandler] 初始化失败: error hook`。这不影响收发消息（走表1），详见 `FINDINGS-error-hook.md`。

**未能佐证的一项**：原以为这些是 ARM64 硬件 AES 函数，实测 `AESE/AESD/AESMC/SHA*` 指令数为 **0**（新旧都是 0）。所以它们不是硬件 AES 实现——可能是软件流密码或包装层。这项检查是中性结果，既没确认也没否定。

## `appid` / `qua` 不用补

第三张表（`gse`）只是**缓存**，缺失时有运行时兜底：

- `getAppidV2()` 查不到 → `getAppidV2ByMajor()` 从 QQ 主程序里现读 appid
- `getQUAFallback()` 按 `V1_LNX_<version>_<build>_GW_B` 自动拼 qua

所以运行日志里出现下面这行是**正常的**，不是错误：

```
[QQ版本兼容性检测] 当前版本Appid未内置 通过Major获取 为了更好的性能请尝试更新NapCat
```

## 应用

```bash
# 1. 备份（重要）
cp -a /home/napcat/napcat/napcat.mjs /home/napcat/napcat/napcat.mjs.bak-4.18.41

# 2. 覆盖
#    把 out/napcat.mjs.v3 传到 /home/napcat/napcat/napcat.mjs

# 3. 重启
sudo systemctl restart napcat
```

> 路径按 `DEPLOY.md` 的专用账号方案（`/home/napcat`）。如果你仍用 root 起，把 `/home/napcat` 换回 `/root` 即可。

本版相对 NapCat 上游 4.18.41 的全部改动：

| 改动 | 位置 | 作用 |
|---|---|---|
| 表1 新增 `3.2.35-54395-arm64` | `napcat.mjs:12507` | 让 PacketBackend 认这个 build（**关键**） |
| 表2 新增 `3.2.35-54395-arm64` | `napcat.mjs:82554` | 尝试让 MoeHoo 也认（实际仍失败，无害） |
| 版本号 `4.18.42` | `napcat.mjs:8389` | WebUI 与日志显示 |
| 断线重连指数退避（cap 5min，±20% 抖动） | `napcat.mjs:64638/64640` | 对端连不上时不再每 5 秒狂试 |
| 被踢重连指数退避（cap 10min，±20% 抖动，1h 静默归零） | `napcat.mjs:82791/82808` | 被踢后不再 3.5 秒立刻重登 |

## 验证

启动后看日志：

```bash
grep -iE 'PacketHandler|PacketBackend|版本兼容性' /var/log/napcat/*.log
```

| 期望看到 | 含义 |
|---|---|
| `[PacketHandler] 初始化成功` | MoeHoo 挂钩成功（**实际未达成**，见下） |
| 没有 `PacketBackend 不支持当前QQ版本架构` | 表 1 命中 ✅ |
| `[PacketClient] NativePacketClient Hook 初始化成功` | napi2native 路径起来了，**这条才是收发消息的关键** ✅ |
| `当前版本Appid未内置 通过Major获取` | 正常兜底，可忽略 |

| 出现这个就是失败 | 含义 |
|---|---|
| `未找到对应版本的偏移数据: 3.2.35-54395-arm64` | 表 2 没打进去 |
| `[PacketHandler] 初始化失败: error hook` | 表 2 指向数据区（**预期会出现，不影响收发**） |
| `PacketBackend 不支持当前QQ版本架构` | 表 1 没打进去，此时完全不能收发 |

## 没有验证的部分（务必知道）

1. **我无法在这台机器上运行 arm64 Linux**，`node --check` 只证明了语法正确、字节往返无损，**没有验证挂钩后真的能收发消息**。
2. QQ 3.2.35 相较于 3.2.34 可能存在**协议层改动**，不只是位置移动。若出现"初始化成功但消息发不出去"，说明偏移是对的、但协议细节变了，那需要另一轮分析。
3. 这是**权宜之计**。腾讯下次推新 build，同样四个偏移要再定位一次。
4. 表2 的偏移**已知不指向代码**（落在 `.gcc_except_table`），补它只是为了让检查不报"未找到偏移数据"。MoeHoo 仍会失败，符合预期。

## 下次怎么自己重复

工具在 `tools/`，整套流程已在本次验证过：

```bash
# 1. 拆 deb
python tools/unpack-deb.py QQ_x.y.z_build_arm64.deb /tmp/qqNew
tar -xf /tmp/qqNew/data.tar.xz -C /tmp/qqNew/x ./opt/QQ/resources/app/wrapper.node

# 2. 带着已知偏移的旧 build 一起解出来，然后在旧 build 里定位 → 新 build
python tools/find-offset.py OLD/wrapper.node NEW/wrapper.node 0x4AABA5C 0x182C534 0x83D1BD0 0x83D5610

# 3. 逐个确认
python tools/verify-pair.py OLD/wrapper.node NEW/wrapper.node 0x4AABA5C <new> "t1.send"
python tools/func-extent.py OLD/wrapper.node 0x4AABA5C NEW/wrapper.node <new> "t1.send"

# 4. 打补丁
python tools/patch-napcat.py napcat.mjs --version 3.2.35-54395 --p1-send ... --p1-recv ...
```

`find-offset.py` 的做法是：把 `BL/B/B.cond/CBZ/ADRP/LDR-literal` 这些**编码了相对位移**的指令当通配符，其余字节要求精确匹配，再按邻域相似度排序。这样重新编译导致的位置变化不会干扰匹配。

## 一个更根本的判断

这件事印证了前面说过的话：**这类框架和 QQ build 是硬绑定的**。偏移表按 build 号硬编码，QQ 一改编译就全失效。所谓"改良提升版本"，本质上就是**每次都要重做一遍这个重定位**——本次的四个数字就是全部工作量的缩影。

NapCat 上游停更意味着以后这一遍只能自己做。工具已经给你了，但请清楚：这是一条需要长期跟进的维护线，不是改一次就完事的升级。
