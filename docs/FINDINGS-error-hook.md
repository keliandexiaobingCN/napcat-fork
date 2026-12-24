# 补充分析：`error hook` 的真实原因

> 针对日志第 6 行 `[ERROR] [PacketHandler] 初始化失败: error hook` 的追查。
> 结论：**这个问题在我打补丁之前就存在**，不是补丁引入的；它不影响收发消息。

## 1. 两套独立的 Hook 机制

NapCat 里有两条并行的包处理实现，各自用不同的原生模块、各自查不同的偏移表：

| 路径 | 类 | 用的模块 | 查的表 | 调用形式 |
|---|---|---|---|---|
| PacketBackend | `VK` → `zK` → `GK` → `jK` | `napi2native.linux.arm64.node` | `SG`（表1） | `initHook(send, recv)` 两参，返回布尔 |
| NativePacketClient | `GAe` | `MoeHoo.linux.arm64.node` | `QAe`（表2） | `initHook(send, recv, cb, o3mode)` 四参，返回 `"success"` |

两条路径在 `napcat.mjs:83310-83313` 处同时装配：

```js
const n = new yse({ logger: e }), r = new GAe({ logger: e }), i = new $Ae({ logger: e });
...
await r.init(n.getFullQQVersion(), s.o3HookMode === 1);   // ← MoeHoo 路径
```

`GAe.init` 的返回值**被 await 但没有检查**，所以它失败只打一行 ERROR，不中断流程。

## 2. 日志里那行到底是谁打的

`napcat.mjs:82713-82731`（`GAe.init`）：

```js
const a = this.MoeHooExport.exports.initHook?.(i, o, (c, u, l, d, f) => {
  this.emitPacket(c, u, l, d, f);
}, n);
return a !== "success" ? (this.logger.logError(`[PacketHandler] 初始化失败: ${a}`), !1) : (this.logger.log("[PacketHandler] 初始化成功"), !0);
```

也就是说 `初始化失败: error hook` 里的 `error hook` 是**原生模块的返回值**，原样拼进日志。

| 日志 | 来源 | 判定 |
|---|---|---|
| `[ERROR] [PacketHandler] 初始化失败: error hook` | `napcat.mjs:82727`（`GAe.init`，MoeHoo） | **真失败** |
| `[INFO] [PacketClient] NativePacketClient Hook 初始化成功` | `napcat.mjs:25132`（`jK.init`，napi2native） | **真成功** |

`pushLogInfo` 的实现是 `this.logger.info(e)`，确实会打印，所以两行都是真实状态。它们不矛盾，因为它们描述的是两个不同组件。

**发消息走的是 PacketBackend。** 调用链 `apis.PacketApi.pkt.operation.sendPacket`（`napcat.mjs:78981`）里的 `pkt` 是 `zK` 实例，也就是表1 那条路。

## 3. 原生侧：`initHook` 的返回值是怎么产生的

对 `MoeHoo.linux.arm64.node`（1,286,824 字节，ELF DYN AArch64，未 strip，`.text` 的 vaddr 恰等于 file offset）反汇编 `_Z8InitHookP10napi_env__P20napi_callback_info__`（`0x1ad60`–`0x1b120`）。

rodata 里的错误串全部枚举（`0x03f640` 起）：

```
0x3f640 "wrapper.node"
0x3f828 "Invalid send_rva_hex argument"
0x3f848 "stoull"
0x3f858 "recv_rva_hex argument"
0x3f870 "hook_cb"
0x3f878 "error create tsfn"
0x3f890 "status: %d\n"
0x3f8a0 "error tsfn"
0x3f8b0 "error search"
0x3f8c0 "error prepare send"
0x3f8d8 "error hook"
0x3f8e8 "error prepare recv"
0x3f900 "error install"
0x3f910 "success"
```

控制流（逐指令核对过）：

| 地址 | 行为 | 失败去向 |
|---|---|---|
| `0x1ada4` | `napi_get_cb_info` | `0x1afd8` → `napi_throw_error("Invalid number of arguments")` |
| `0x1adb4` | 实参个数 < 3 | 同上 |
| `0x1add4` | `napi_get_value_string_utf8`（send_hex，buf 17 字节） | `0x1b090` → `napi_throw_error("Invalid send_rva_hex argument")` |
| `0x1ae30` | `strtoull(base 16)` 解析 send → `x25` | — |
| `0x1ae84` | 取 recv_hex | `0x1aff4` → `napi_throw_error("Invalid recv_rva_hex argument")` |
| `0x1aec8` | `strtoull` 解析 recv → `x24` | — |
| `0x1af04` | `LSR x1, x24, #1`、`LSR x0, x25, #1` | — |
| `0x1af0c` | `BL getRva2Addr`（`0x1a3f0`）→ 返回打包值 `(x0, x1)` | — |
| `0x1af2c` | `napi_create_string_utf8("hook_cb")` | — |
| `0x1af6c` | `napi_create_threadsafe_function` | `0x1b0b0` → `puts("error create tsfn")` + `__printf_chk("status: %d")` → 返回 `"error tsfn"` |
| `0x1af80` | `B.NE 0x1b01c`（打包标志位为 1 才继续） | 否则 `0x1af84` → 返回 `"error search"` |
| `0x1b030` | `funchook_create` | — |
| `0x1b048` | `funchook_prepare`（send，回调 `0x1a048`） | `0x1b104` → `puts("error prepare send")` |
| `0x1b064` | `funchook_prepare`（recv，回调 `0x1ab10`） | `0x1b110` → `puts("error prepare recv")` |
| `0x1b074` | `funchook_install` | `0x1b0e4` → `puts("error install")` |
| `0x1b07c` | 成功 | 返回 `"success"` |

**关键点：三个 `puts` 之后都 `B 0x1b0ec`，汇到 `0x1b0f0` 统一取 `"error hook"` 作为返回值。**

```asm
0x1b0e4  ADRP x0, 0x3f000
0x1b0e8  ADD  x0, x0, #0x900        ; "error install"
0x1b0ec  BL   puts
0x1b0f0  ADRP x1, 0x3f000
0x1b0f4  MOV  x0, x19
0x1b0f8  ADD  x1, x1, #0x8d8        ; "error hook"   ← 统一返回串
0x1b0fc  ADD  x3, sp, #0x80
0x1b100  B    0x1af94               ; napi_create_string_utf8
```

所以 **`"error hook"` 是 `funchook_prepare(send)` / `funchook_prepare(recv)` / `funchook_install` 三者任一失败时的统一返回值**；区分哪一步失败的信息只走 `puts`（标准输出），**不进 `logger`**。

这解释了一个此前的困惑：`napcat.log` 里只有 `error hook`，找不到 `error install` / `error prepare`。因为前者走 logger 写文件，后者走 `puts` 写进程 stdout（在 systemd 里就是 journal）。要看到它，得查：

```bash
journalctl -u napcat -n 500 --no-pager | grep -E "error (install|prepare)"
```

## 4. 为什么 hook 会失败：表2 的偏移落在数据段

用 ELF section 表核对（`tools/sections.py`）：

| 偏移 | 目标 | section | 权限 | 代码特征 |
|---|---|---|---|---|
| 表1 send `0x4AF347C` | 新 | `.text` | R-X | CODE-LIKE（0% 保留编码） |
| 表1 recv `0x184D568` | 新 | `.text` | R-X | CODE-LIKE（0%） |
| 表2 send `0x842D18C` | 新 | **`.gcc_except_table`** | **只读** | 8.59% 保留编码 |
| 表2 recv `0x8430BCC` | 新 | **`.gcc_except_table`** | **只读** | 37.89% 保留编码，DATA-LIKE |

**旧 build 完全一样：**

| 偏移 | 目标 | section |
|---|---|---|
| 表1 send `0x4AABA5C` | 旧 | `.text` |
| 表1 recv `0x182C534` | 旧 | `.text` |
| 表2 send `0x83D1BD0` | 旧 | **`.gcc_except_table`** |
| 表2 recv `0x83D5610` | 旧 | **`.gcc_except_table`** |

`.gcc_except_table` 存放 C++ 异常展开信息（栈回溯元数据），不是可执行代码。`funchook_prepare` 需要反汇编目标函数的序言来找可改写的指令，拿到数据只会解出非法指令序列然后失败。

### 佐证：新旧之间这一整块逐字节相同

| 项 | 向前连续相同 | 向后连续相同 | 合计 |
|---|---|---|---|
| 表2 send | 47,741 字节 | 38,011 字节 | **85,752 字节** |
| 表2 recv | 62,653 字节 | 23,099 字节 | **85,752 字节**（同一块） |
| 表1 send | 1 字节 | 40 字节 | 41 字节 |
| 表1 recv | 18 字节 | 48 字节 | 66 字节 |

真正的代码函数在两版之间会被编译移位、指令重排，不可能有 85 KB 一字不差。这块是数据。
对比表1：两个点周围几乎全变（1 字节 / 18 字节），正是代码被重排的样子。

## 5. 地址换算链已核对

`getRva2Addr`（`0x1a3f0`）用 `dl_iterate_phdr` 遍历已加载模块，lambda `_ZZ11getRva2AddrmmENUlP12dl_phdr_infomPvE_4_FUNES0_mS1_`（`0x19d08`）只做 `strstr(phdr->dlpi_name, "wrapper.node")`，命中就把 `dlpi_addr` 作为模块基址返回，最终 `addr = rva + dlpi_addr`。

`wrapper.node` 第一个 PT_LOAD 是 `off=0x0 vaddr=0x0`，**文件偏移与 RVA 在首段内相等**，所以表里的数字（原本按文件偏移测出来的）可以直接当 RVA 用。表2 两个值都在首段范围内（`0..0x88FEA2C`），换算没问题 —— 问题纯粹是**这两个数字本身不指向函数**。

## 6. 影响面

| 能力 | 状态 |
|---|---|
| 收发消息、登录 | 正常（走表1 / PacketBackend） |
| OneBot11 适配器 | 正常 |
| MoeHoo 包级 Hook（`GAe` 那套） | 不可用 |

`GAe` 对外暴露 `onSend` / `onRecv` / `onCmd` / `onExact`。在 `napcat.mjs` 里实际登记的回调只有一个：

```js
// napcat.mjs:83315
r.onCmd("OidbSvcTrpcTcp.0xcde_2", ({ type: W, hex_data: $ }) => { ... })
```

它解析出 `inner.value` 后赋值给 `a`，日志打 `[NapCat] 已启用数据库辅助支持能力`；失败打 `[NapCat] [0xCDE_2] 解析失败:`。因为 hook 没装上，这个回调永不触发，`a` 保持 `undefined`，NapCat 走不依赖本地数据库的回退路径（额外走服务端接口拿群成员等信息）。

**群表情回应（emoji_like）不受影响**：`registerParseGroupReactEvent()`（`napcat.mjs:72404`，用 `packetHandler.onCmd`）在全文件中没有调用点；实际装配的是 `registerParseGroupReactEventByCore()`（`napcat.mjs:81681`），走 core 事件 `event:emoji_like`。

## 7. 结论

- `error hook` **不是补丁造成的**——表2 在旧 build 里同样指向数据区。
- 表1 的四个数字是正确且已验证的（PacketBackend 工作、消息发送成功、登录成功）。
- 表2 的数字是"按同样的位移跟着旧值挪"，但**旧值本身就不指向代码**，所以再怎么平移都不对。
- 这条 ERROR 是噪音，不影响任何实际功能，**建议留着别管**（它是有诊断价值的真实信号，不该被抹掉）。

## 8. 想彻底解决需要什么

需要一份 `wrapper.node`（任意 linuxqq 包里的 `/opt/QQ/resources/app/wrapper.node`），然后：

1. 在 `.text` 段内定位收发包的真正函数（可用"表1 已验证的两个函数"作为锚点，`MoeHoo` 处理的是同一协议族的包，函数形态相近）。
2. 重算表2 的 `send` / `recv` RVA。
3. 用 `tools/sections.py` 确认落在 `.text`（CODE-LIKE），再用 `tools/a64check.py` 验证保留编码比例为 0。

当前工作区里没有 `wrapper.node`（源 deb / tar.gz 已删除），所以这一步暂时做不了。

## 9. 未验证项

- 究竟失败在 `prepare send`、`prepare recv` 还是 `install`——需要 `journalctl` 里那行 `puts` 才能定。三者都归结为同一个返回值，对结论无影响。
- 表2 是否曾在某个历史 QQ 版本上真正可用，无法从现有材料判断。

---

# 2026-12-22 补充：`error hook` 已修复

## 根因（修正 12-03 的结论）

1. **MoeHoo 对传入的偏移先右移 1 位**：`MoeHoo.linux.arm64.node` 的 `InitHook` 里
   `lsr x1, x24, #1` / `lsr x0, x25, #1` 后才调 `getRva2Addr(rva_send, rva_recv)`，
   即 `QAe` 表里的值必须是 **函数 RVA × 2**。12-03 的分析没注意到这一步，直接把表值当 RVA，才误以为"落在数据段"。
2. QAe 表里 `3.2.35-54395-arm64` 的两个值（`842D18C` / `8430BCC`）按 >>1 后是
   `0x42168C6` / `0x42185E6` —— **2 mod 4，不是指令边界**，是上游补表时算错的（3.2.35 之前的表值都对齐）。
   在 **实际安装的** wrapper.node（147,183,032 字节，`/opt/QQ/resources/app/wrapper.node`；
   注意 sdcard 里那份 148,165,952 字节的是别的版本）里，这两个地址落在无关的小函数中间，
   所以 `funchook_prepare` 失败 → 返回 `"error hook"`。

## 正确的目标函数

拿已知正确的 3.2.34（QAe: send 0x83D1BD0/recv 0x83D5610 → >>1 得 0x41E8DE8 / 0x41EAB08）
对照 3.2.34 的 wrapper.node 后确认，MoeHoo hook 的是 **MSF 层的收/发包函数**：

| 方向 | 函数（task_manager.cc） | 3.2.34 RVA | 3.2.35 RVA | 大小 |
|---|---|---|---|---|
| send | `InternalPushTask`（"MSF task pushed seq..."） | 0x41E8DE8 | **0x4230804** | 0x480 |
| recv | `DidRecvResponseData`（"MSF recv seq..."） | 0x41EAB08 | **0x4232524** | 0x654 |

3.2.35 的两个函数与 3.2.34 指令逐条一致（仅地址不同），确认无误。

## 修复

`napcat.mjs` 里 `QAe["3.2.35-54395-arm64"]` 改为（值 = RVA × 2）：

```json
"3.2.35-54395-arm64": { "send": "8461008", "recv": "8464A48" }
```

改了两处（内容一致，均备份为 `napcat.mjs.bak_moehoo`）：
- `$BR/root/napcat/napcat.mjs`（实际加载，栈里路径就是它）
- `/root/napcat/napcat.mjs`

## 重启验证（2026-12-22 20:44）

日志证据（`/data/.../files/usr/tmp/nc_restart.log`）：

```
[PacketHandler] 加载成功
[PacketHandler] 初始化成功                 ← 修复前是 "初始化失败: error hook"
[NapCat] 已启用数据库辅助支持能力          ← 0xcde_2 回调终于在 hook 后触发（原来永不触发）
[NapCat] [WebUi] WebUi User Panel Url: http://0.0.0.0:6099/...
自动快速登录成功: <QQ号>
[PacketClient] NativePacketClient Hook 初始化成功 platform=linux.arm64
OneBot v11 适配器已连接。
```

`error hook` / `初始化失败` 在日志中 0 次出现。

## 重启实例的注意点（给以后用）

不能用 root 直接跑 manager.py（QQ 会以 uid 0 跑，Chromium 的 /dev/shm 检查会 EACCES），
也不能只 `su 10179`（缺附加组 3003 AID_INET 等 → socket bind/网络 EACCES）。
正确姿势：

```
su -c 'su -g 10179 -G 3003 -G 9997 -G 20179 -G 50179 -G 99909997 10179 -c "sh /data/.../files/usr/tmp/nc_restart.sh"'
```

脚本：`work/ncnew/nc_manage.sh`（proot 参数与 QQ 实例一致）+ `nc_restart.sh`（stop_account → setsid start_account）。
本机 SELinux 不允许 magisk→untrusted_app 的 bounded transition，所以走「uid 10179 + 附加组」这条路。

## 遗留

- 上游表仍缺 3.2.35 的 QAe 正确值（NapCatQQ 已归档），若以后重装 NapCat 需重新打这两处补丁。
- 3.2.36-55173（SG 表有、QAe 无）的 QAe 值同样需要按上面的方法补（可用 3.2.36 wrapper 同理定位）。

## 2026-12-22 补充：3.2.36-55173 的 QAe 值 & r9 安装包

从 GitHub 镜像 `a1515333102/QQ-Releases` 的 `9.9.38+3.2.36`（`QQ_3.2.36_261202_arm64_01.deb`，control Version 3.2.36-55173；
注意 `261216` 那份是 3.2.36-55723，另一个构建号）提取 wrapper.node（148,165,952 字节）后，
用 `work/ncnew/calc_moehoo_offsets.py` 按同样的字符串 xref 法定位：

| 方向 | 函数 | RVA | 大小 |
|---|---|---|---|
| send | `InternalPushTask` | 0x42C5D44 | 0x480 |
| recv | `DidRecvResponseData` | 0x42C7A64 | 0x654 |

QAe 值（RVA×2）：

```json
"3.2.36-55173-arm64": { "send": "858BA88", "recv": "858F4C8" }
```

同时核对 SG 表 3.2.36 的 `4B9DC2C` / `188FD6C` 确实是 3.2.36 wrapper 的函数起点（size 0xE0 / 0x1D8），无误。

已写入设备 napcat.mjs（md5 `c7d621886e3c886371041de4b686d76c`，两处 runtime 文件）并在 3.2.35 上重启复验：
`[PacketHandler] 初始化成功`、`[NapCat] 已启用数据库辅助支持能力`、快速登录成功、aiocqhttp 已连接。

另：用 `work/build_r9.py` 把打过偏移补丁的 napcat.mjs 重打为
`out/napcat-v4.18.52-qq3.2.35-54395-fullfix-r9-arm64.tar.gz` 和 `out/NapCat-v4.18.52-arm64-3.2.35-r9.Astr`，
并替换了设备上 `apps/installed/napcat.community/payload/napcat.tar.gz`（旧包备份 `.bak_before_r9`）。


## 2026-12-24 补充：gse 补 3.2.35 appid + 静默 ENOENT 日志警告

1. **gse 表补 3.2.35-54395-arm64**：NapCat 4.18.52 的 `gse` 表有 3.2.34 和 3.2.36-55173，缺 3.2.35-54395，
   导致启动刷 `[QQ版本兼容性检测] 当前版本Appid未内置 通过Major获取`。兜底从 `major.node` 读到 appid=537403760，
   直接补表项即可（与兜底值一致，免去读 major.node + 刷提示）：
   ```json
   "3.2.35-54395-arm64": { appid: 537403760, qua: "V1_LNX_NQ_3.2.35_54395_GW_B" }
   ```
   3.2.36-55173-arm64 的表项（appid 537404843 / qua V1_LNX_NQ_3.2.36_55173_GW_B，QAe 858BA88/858F4C8）本来就在。

2. **静默 `File already deleted` 警告**：两个 `p5` logger 实例（`new p5(t.logsPath)` 与模块级 `en = new p5(u2e.logsPath)`）
   同时跑 `cleanOldLogs`，并发 unlink 同一个 7 天前的旧日志，后一个拿 ENOENT 就打了 WARN。
   改 `deleteOldLogFile` 的 catch：ENOENT 分支改为 `void 0`（静默），其它错误照常 logError。
   清理本身正常：7 天前（< Date.now()-6048e5）的日志确实被删，剩下的 12-17 23:02 起都未满 7 天。

3. 部署：两处 napcat.mjs（`/root/napcat/napcat.mjs`、`.../napcat.community/runtime/napcat/napcat.mjs`），
   md5 `475b0d864e3b706f934ff1f028b0d4b3`，备份 `.bak_1224`；`node --check` 通过。
   20:07 重启后日志：无 File already deleted、无兼容性提示；PacketHandler 初始化成功 / 数据库辅助已启用 /
   FFmpeg Native Addon / 快速登录 <QQ号> / aiocqhttp 已连接 全部正常。
   另重打 r10：`out/napcat-v4.18.52-qq3.2.35-54395-fullfix-r10-arm64.tar.gz`、`out/NapCat-v4.18.52-arm64-3.2.35-r10.Astr`。
