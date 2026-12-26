# 移植 K90 Touch ID（Mesa）到 sheng 的可行性调研

- 日期：2026-12-26
- 设备：Xiaomi Pad 6S Pro（`sheng` / SM8550），macOS 27.3（26C5035r）
- 状态：**阶段 1 只读核对完成（2026-12-27）；开始阶段 2/3 实现**
- 目标参考：[iola1999/hackios-redmi-k90-annibale](https://github.com/iola1999/hackios-redmi-k90-annibale)

## 1. 结论

**可以移植，但不能直接搬 K90 的驱动；应复用 K90 的 iOS Touch ID 接入架构，硬件层改用 sheng 现有的 FPC1020 TA 栈。**

K90 的 Touch ID 实现分成两层：

- **K90 专用硬件/TA 层**：Redmi K90（`annibale`，SM8750）的 Goodix QFS4008 屏下超声波指纹、`fingerpr_ann` TA、FOD 坐标、触控分流、BGE 标定矩阵等，不能用于 sheng。
- **iOS 集成层**：`biometrickitd` 插件 `libBKDM1.dylib`（子类化 `BiometricKitXPCServer`）、身份目录、`MiniAppleKeyStore` 的 `BioUnlocked`（`sls = 7`）与一次性解锁令牌、`MiniACM` 生物识别凭据、loader 发布 `/arm-io/mesa`、launchd 任务 `com.apple.biometrickitd.mesa` 等。这一层思路可移植，但需要适配 macOS 27.3 与 sheng 当前实现。

sheng 已经具备硬件和 TA 基础：FPC1020 侧边指纹已经能通过厂测签名 TA `fpcsheng.mbn` 完成录入、匹配，并通过 `keymaster64` 完成 Gatekeeper 令牌流程。真正缺少的是 **iOS 原生 BiometricKit / Touch ID 接入层** 和 **AppleKeyStore 生物解锁状态机**。

## 2. 参考项目：K90 的 Touch ID 实现

主仓库文档：

- [`docs/analysis/2026-12-25-touchid-feasibility.md`](https://github.com/iola1999/hackios-redmi-k90-annibale/blob/main/docs/analysis/2026-12-25-touchid-feasibility.md)
- [`docs/plan/2026-12-20-touchid-fingerprint-design.md`](https://github.com/iola1999/hackios-redmi-k90-annibale/blob/main/docs/plan/2026-12-20-touchid-fingerprint-design.md)
- [`docs/analysis/2026-12-19-s33-passcode-ratchet.md`](https://github.com/iola1999/hackios-redmi-k90-annibale/blob/main/docs/analysis/2026-12-19-s33-passcode-ratchet.md)

实际代码在独立仓库：

- 内核 `k90-port` 分支：<https://github.com/iola1999/hackios-xnu-kernel/tree/k90-port>
  - `xnu/files/bsd/dev/annibale/annibale_fp.c`
  - `xnu/files/bsd/sys/annibale_fp.h`（`/dev/annibale-fp` ABI、FOD 坐标、identity 结构）
  - `xnu/files/bsd/dev/annibale/annibale_qtee.c` 及 `annibale_qtee_fs.inc` / `annibale_qtee_persist.inc`
  - `xnu/files/iokit/Kernel/MiniAppleKeyStore.cpp`
  - `xnu/files/iokit/Kernel/MiniAppleCredentialManager.cpp`
- 用户态 `k90-port` 分支：<https://github.com/iola1999/hackios-xnu-userland/tree/k90-port>
  - `userland/src/services/bkdm1_mesa.m`（编译为 `/usr/lib/libBKDM1.dylib`）
  - `bkdm1_private.h`、`bkdm1_alignment.h`、`bkdm1_catacomb.inc`、`bkdm1_trace.inc`
  - `tools/k90auto/package_touchid.py`
  - `tools/k90auto/jobs/com.apple.biometrickitd.mesa.plist`

### K90 的实现要点

```text
指纹按下
  -> annibale_fp 内核驱动 / Goodix QFS4008
  -> 用户态 biometrickitd -module 1
  -> libBKDM1.dylib 子类 BiometricKitXPCServer
  -> /dev/annibale-fp ioctl（enroll / match / detect / identity）
  -> 匹配成功
  -> MiniAppleKeyStore 进入 BioUnlocked（sls=7）并广播锁状态事件
  -> SpringBoard / SBAccessibilityMesaUnlockTrigger 完成解锁
```

K90 文档截至 2026-12-26 的真机进展：

- 系统设置录入、录入进度节点、删除/身份目录、锁屏触摸匹配和锁屏解锁已在真机多轮验证。
- 熄屏按压唤醒和锁屏指纹区点击误触已有修复记录。
- 仍在继续验收：第二枚指纹追加/取消后的保留、部分应用内认证、第三方应用 `LAContext` 生物识别、钥匙串生物识别 ACL 等。
- K90 明确说明：没有 Apple SEP，当前是软件信任的锁屏生物识别；首次解锁仍只接受密码，数据卷未启用原生文件数据保护，不能等同于真 iPhone 的硬件安全隔离。

## 3. sheng 当前已有的指纹基础

以下文件位于 `out/local-work/UniXNU-sheng`（上游 `UniXNU-sheng` 仓库）：

- `package/ShengFingerprint.h`
  - 侧边 FPC1020 指纹（`fpc,fpc1020` / `xiaomi-fingerprint`）。
  - 供电：PM8550B L9B，3.3 V。
  - Reset：TLMM GPIO 41；IRQ：TLMM GPIO 40。
  - 定义 `org.unixnu.fingerprint` 内核控制接口及 FPC TA 命令号。
- `package/FingerprintProbe.cpp`
  - boot 参数 `fingerprint=1` 启用。
  - 已完成 QTEE / CAppLoader 通道、`fpcsheng.mbn` 加载、UFS RPMB 监听器，以及 `keymaster64` TA 加载。
  - 当前为内核控制 socket `org.unixnu.fingerprint`（并非 K90 的 `/dev/annibale-fp` ioctl 形态）。
- `firmware/fingerprint/manifest.json`
  - 需要本机提取并校验的签名固件：`fpcsheng.mbn`、`keymint.mbn`。
  - 设备路径：`/private/var/ngpu/firmware/qcom/sm8550/sheng/`。
- `scripts/sheng-fp-cli.c`
  - 已实现 FPC TA：
    - `BIO_BEGIN_ENROLL / BIO_ENROLL / BIO_END_ENROLL`
    - `BIO_BEGIN_IDENTIFY / BIO_IDENTIFY / BIO_IDENTIFY_UPDATE`
    - 模板增删查、DB 读写分块
    - HW Auth 相关命令
  - 已实现 KeyMint Gatekeeper：`GK_ENROLL`（`0x21001`）、`GK_VERIFY`（`0x21002`）。
  - 使用独立的 macOS UID `10001`（注释为专用 macOS 槽位，不碰 Android `uid=0`）。
  - 模板数据库：`/var/db/sheng-fp/db.bin`；Gatekeeper 文件：`gk_secret.bin`、`gk_handle.bin`。
- `scripts/fp/`
  - `Xiaomi Fingerprint.app`、`sheng-fp-manager`、`pam_sheng_fp.so`、`sheng-fp-login-policy`。
  - 支持录入进度、最多 5 枚模板、删除/重命名、`sudo` PAM 指纹认证等。
  - README 明确：这不是 Apple SEP/Touch ID 身份、登录授权、安全令牌、全盘访问或钥匙串解锁。

### 当前 keybag 状态

我们的 `UniXNU/drivers/AppleKeyStoreState` 目前是**软件密码 keybag**：

- `NativeKeyStoreKeybag.h` 支持 `sls` 解锁/锁屏状态、密码校验、失败退避、按用户密码、双槽持久化与软件密钥包装。
- `NativeKeyStorePasscodePolicy.h` 明确拒绝 biometry、companion、SEP、TRM 和受限环境密钥（`-14`）。
- 现有文档和代码只描述普通密码解锁，尚无 `BioUnlocked`（`sls=7`）或一次性空口令解锁消费者。
- 当前本地 `out/local-work/UniXNU`、`out/local-work/UniXNU-sheng` 中未找到 `MiniAppleKeyStore`、`MiniAppleCredentialManager`、`MiniACM`、`BiometricKitXPCServer`、`libBKDM1`、`arm-io/mesa`、`biometrickitd.mesa` 等 K90 集成代码；仅有 `AppleKeyStoreState` 与 `KeyStoreProbe.cpp` 相关路径。

## 4. 可复用与不可复用清单

| 项目 | K90 实现 | sheng 处理方式 |
| --- | --- | --- |
| 指纹硬件 | Goodix QFS4008 屏下超声波、FOD 坐标、触控分流 | 不移植，保留 FPC1020 侧边电容 + 现有驱动 |
| 指纹 TA | `fingerpr_ann` + `keymaster64` | 不移植，复用 `fpcsheng.mbn` + 现有 `keymint.mbn` / Gatekeeper 流程 |
| 指纹驱动 ABI | `/dev/annibale-fp` ioctl | 可参考设计；对外提供 sheng 的 FPC 桥接接口（内核 ioctl 或受控服务） |
| 录入/匹配协议 | `bkdm1_mesa.m` 调用 `/dev/annibale-fp` | 保留 `libBKDM1` 结构，调用处换成 FPC TA enroll/identify |
| 身份目录 | `bkdm1_catacomb.inc` / `bkdm1_alignment.h` | 可复用/适配，映射 iOS identity UUID 与 FPC 模板 ID |
| `biometrickitd` 接入 | `libBKDM1.dylib` + `com.apple.biometrickitd.mesa` 任务 | 需按 macOS 27.3 私有 API 重新核对并接入 |
| KeyStore 生物解锁 | `MiniAppleKeyStore` `sls=7`、一次性解锁令牌、`BioUnlocked` | 需要扩展我们的 `AppleKeyStoreState` keybag 状态机与 selector/query |
| 生物识别 ACL | `MiniACM` / `MiniAppleCredentialManager` | 可后置；先做系统设置录入和锁屏解锁，再补应用 `LAContext` / keychain ACL |
| 设备树/挂载 | `/arm-io/mesa`、单文件 bindfs 挂载 `libBKDM1.dylib` | 可参考接入方式，需在 UniXNU payload / loader / launchd 配置中实现 |

## 5. 建议的移植阶段

### 阶段 1：macOS 27.3 兼容性只读核对

在 sheng 真机/系统卷上确认：

1. `/usr/libexec/biometrickitd`、`BiometricKit.framework`、`BiometricSupport.framework`、`LocalAuthentication` 等是否存在及版本。
2. 系统设置是否有可用的 Touch ID/指纹入口；或是否需要发布 `mesa` 设备树节点后才出现。
3. macOS 27.3 `biometrickitd` 期望的 `-module 1` 加载路径、权限、签名/信任要求。
4. 与 K90 的 iOS 26.6.2 23G90 相比，`BiometricKitXPCServer` 等私有类名、方法、结构布局和状态码的差异。

### 阶段 2：FPC TA 的 Touch ID 桥接层

复用现有 FPC 栈，新增面向 iOS 服务的稳定接口：

- 将现有 `org.unixnu.fingerprint` 控制通道或新 ioctl 封装成 enroll/identify/delete/status 操作。
- 保留 FPC TA 自带的模板加密/存储与 Gatekeeper UID `10001`，避免与 Android 指纹数据冲突。
- 建立 iOS identity catalog：UUID、显示名称、模板索引、用户 UID、删除/同步一致性。
- 处理录入进度、重采/取消、超时与传感器错误。

### 阶段 3：移植并适配 `libBKDM1`

- 参考 `bkdm1_mesa.m` 实现 sheng 的 `libBKDM1.dylib`，保留 `BiometricKitXPCServer` 子类与身份目录逻辑，替换硬件调用为 FPC 桥接。
- 先完成 host 单元测试（录入状态机、身份 catalog、对齐节点、错误处理）。
- 再在 sheng 上通过设置页录入与基础匹配验收。

### 阶段 4：KeyStore/锁屏接入

- 在 `AppleKeyStoreState` 增加 `sls=7`（`BioUnlocked`）、一次性解锁令牌、锁屏状态事件、失败次数/退避/重启状态等。
- 让 `libBKDM1` 仅在 `forUnlock` 匹配成功后通知 KeyStore 发放一次性解锁状态。
- 接入设备树 `mesa` 节点、launchd 任务、`libBKDM1` 挂载与信任链。
- 后续再评估 `LAContext`/应用认证、`MiniACM` 生物识别 ACL 和钥匙串集成。

## 6. 风险与边界

- **没有 Apple SEP**：即使成功，也只是软件可信的生物识别解锁，不具备硬件密钥隔离、Secure Enclave 保护或原厂 iPhone 的数据保护强度。
- **首次解锁仍需要密码**：不能把软件生物解锁当作首次开机解锁或全盘加密根信任。
- **私有 API 版本风险**：K90 的结论基于 iOS 26.6.2（23G90）；sheng 为 macOS 27.3（26C5035r），所有 `BiometricKit` / `biometrickitd` / `AppleKeyStore` 私有接口都要在本地重新确认。
- **FPC TA 与模板隔离**：需要确保 iOS 使用独立模板/Gatekeeper 槽位，不破坏 Android 侧指纹数据；现有 UID `10001` 是基础，但仍需真机验证双系统切换互不影响。
- **系统服务权限与稳定性**：`libBKDM1` 需要在 `biometrickitd` 进程上下文运行，不能依赖用户态 GUI 或交互式管理员授权；需要严格的超时、取消和异常清理，避免卡死锁屏/设置。
- **K90 当前尚未完成所有场景**：第二枚指纹、取消录入、应用认证和 keychain ACL 仍在其自身验收列表中，sheng 移植后需单独测试。

## 7. 参考证据路径

sheng 侧：

- `out/local-work/UniXNU-sheng/package/FingerprintProbe.cpp`
- `out/local-work/UniXNU-sheng/package/ShengFingerprint.h`
- `out/local-work/UniXNU-sheng/scripts/sheng-fp-cli.c`
- `out/local-work/UniXNU-sheng/scripts/fp/README.md`
- `out/local-work/UniXNU-sheng/scripts/fp/FingerprintManager.swift`
- `out/local-work/UniXNU/drivers/AppleKeyStoreState/README.md`
- `out/local-work/UniXNU/drivers/AppleKeyStoreState/NativeKeyStoreKeybag.h`
- `out/local-work/UniXNU/drivers/AppleKeyStoreState/NativeKeyStorePasscodePolicy.h`
- `out/local-work/UniXNU-sheng/firmware/fingerprint/manifest.json`

K90 侧见第 2 节链接。


## 8. 阶段 1：macOS 27.3 26C5035r 只读核对结果（2026-12-27）

在 sheng（Mac17,11，macOS 27.3 26C5035r）真机与 26C5035r IPSW 提取的 dyld 共享缓存上核对：

1. **组件齐全**：`/usr/libexec/biometrickitd` 存在；`BiometricKit.framework`、`BiometricSupport.framework`（具体二进制位于 dyld 共享缓存，磁盘上仅 `Resources/` 与 `_CodeSignature/`）、`LocalAuthentication.framework`、`/System/Library/PrivateFrameworks/AppleKeyStore.framework` 均存在。
2. **`biometrickitd` 不再走 iOS 的插件加载路径**：macOS 27.3 的 `/usr/libexec/biometrickitd`（arm64e+arm64）内置 `BiometricKitXPCServerMesa`、`BiometricKitXPCServerMesaSwift` 与 `BiometricKitXPCServerVirt`，不包含 `/usr/lib/libBKDM%lu.dylib` 字符串，也不解析 `-module` 参数；唯一 `dlopen` 是 `_isInternalBuild() && MGGetBoolAnswer(<virtualization key>)` 时的 `/usr/local/lib/libBKDMVirt.dylib`。因此 K90 的 `-module 1` + `/usr/lib/libBKDM1.dylib` 注入方式不能直接套用。
3. **基类与数据结构一致**：`BiometricSupport` 导出 `BiometricKitXPCServer`、`BiometricOperation`、`BiometricEnrollOperation`、`BiometricMatchOperation`、`BiometricPresenceDetectOperation`、`BiometricKitXPCExportedClientObject`、`BKCatacomb`、`CatacombComponent`、`UserProtectedConfig`、`SystemProtectedConfig`；`BiometricKit` 导出 `BiometricKitIdentity`、`BKDevice*`。方法/属性布局与 K90 的 23G90 参考基本一致，但有少量差异：
   - `BiometricKitXPCServer` 在 macOS 27.3 没有 `currentAccountUserID` / `hasMultipleUserAccounts` 方法；基类通过 OpenDirectory 校验/解析用户（`isValidUser:`、`getUserUUIDForUID:userUUID:` 等），默认账号可直接使用本机 UID（sheng 为 501）。
   - `performGetProtectedConfigCommand` 的签名是 `performGetProtectedConfigCommand:outSetCfg:outEffectiveCfg:`。
   - `BiometricKitXPCServer` 的 `init` 会建立内部队列/对象并调用 `initAutoBugCapture`，未见强制 SEP 访问。
   - `BiometricMatchOperation` 新增/确认属性 `forPreArm`、`useCase`、`noBioLockoutUserID`、`noBioLockoutAuthData`；`BiometricKitIdentity` 有 `flags`、`updateCount`、`matchCountContinuous`、`accessory`。
4. **系统当前运行状态**：`com.apple.biometrickitd` 已由 launchd 启动（`/usr/libexec/biometrickitd --launchd`，由 IOMatch `AppleBiometricServices`/`AppleUSBNCMData` 事件和 MachServices `com.apple.biometrickitd` 拉起），但因系统缺少 `AppleBiometricServices` 且 MobileGestalt `HasMesa` 为假，不会提供 Touch ID 能力。
5. **SIP 仍为 enabled**（`csrutil status: enabled`），不能依赖 `DYLD_INSERT_LIBRARIES` 注入系统 `biometrickitd`；owner addon 的可执行文件通过 owner trust cache 运行。
6. **启动/信任机制**：`build-fingerprint-app.py` 构建的二进制会进入 owner addon 并由 `build-boot-runtime.py` 自动加入 owner trust cache；addon 的 `Library/LaunchDaemons/*.plist` 会被投放到 Data 卷 `/Library/LaunchDaemons`。`BootWatchdogPolicy` 支持通过 `disable-jobs=` 合并写入 `/private/var/db/com.apple.xpc.launchd/disabled.plist`。

### 据此修订的阶段 2/3/4 落地方案

- **不再尝试 `libBKDM1` 注入 Apple 的 `biometrickitd`**；改为构建独立的 sheng 守护进程 `sheng-biometricd`：
  - 直接链接 `BiometricSupport.framework` 的 `BiometricKitXPCServer` 基类（用 `.tbd` 桩，运行时解析 dyld 共享缓存）；
  - 参考 `bkdm1_mesa.m` 实现子类 `BiometricKitXPCServerSheng`，把 `annibale_fp` ioctl 替换为现有 `org.unixnu.fingerprint` 内核控制通道的 FPC1020 TA 操作（enroll/identify/sensor/DB）；
  - 用新 LaunchDaemon 任务（`org.unixnu.sheng-touchid`）声明 MachServices `com.apple.biometrickitd`，并通过 `disable-jobs=com.apple.biometrickitd` 停用系统原任务，避免 Mach 服务重名。
- **发布 `/arm-io/mesa` 节点**：在 sheng 内核设备树注册表中创建带 `name` 属性的 `/arm-io/mesa` 节点（不发布 `mesaType`），让 MobileGestalt `HasMesa` / `touch-id` 返回真并让 System Settings 出现 Touch ID 入口。
- **KeyStore 生物解锁（阶段 4）**：在 `AppleKeyStoreState` 增加 `sls = 7`（`BioUnlocked`）、`ss |= 0x10` 一次性生物解锁令牌及空口令 `aks_unlock_device` 消费逻辑；由 `sheng-biometricd` 在 `forUnlock` 匹配成功后通过受控内核通道触发。
- **FPC 桥接（阶段 2）**：优先直接在 `sheng-biometricd` 内通过 `org.unixnu.fingerprint` 实现 enroll/identify/DB 封装，并沿用现有 `/var/run/sheng-fp-operation.lock` 与每启动一次 `BIO_INIT` receipt，不破坏现有 `Xiaomi Fingerprint.app` 与 sudo 指纹。


## 9. 阶段 2/3/4 实现进展（2026-12-27，touchid 分支）

已按修订方案落地，全部通过离线/宿主验证，尚待重新编译刷机后真机验收：

### 9.1 打包与内核接入（`tools/apply_fix_touchid_patches.py`）

- `scripts/fp/sheng-biometricd`：独立守护进程，链接 `BiometricSupport.framework` / `BiometricKit.framework`（`.tbd` 桩），子类化 `BiometricKitXPCServer`，注册 `com.apple.biometrickitd` Mach 服务。
- `unixnu-build-boot-runtime-touchid.patch`：扩展 `merge_launchd_cache` 支持 `ProgramArguments` 覆盖；在 owner addon 中生成合并后的 `xpc/launchd.plist`（detached 签名并由 owner trust cache 收录），把系统原 `com.apple.biometrickitd` 任务的 ProgramArguments 指向 `/private/var/ngpu/fingerprint/sheng-biometricd`，保留原 MachServices 与启动事件。系统原 `biometrickitd` 不再运行。
- `unixnu-sheng-build-fingerprint-app-touchid.patch`：`build-fingerprint-app.py` 编译并签名 `sheng-biometricd`（ad-hoc、`UNIXNU_PAGE_SIZE`、随指纹 addon 进入 trust cache）。
- `unixnu-sheng-fingerprint-probe-mesa.patch`：`FingerprintProbe.cpp` 在 `sheng_fingerprint_probe()` 中发布 `/arm-io/mesa` 节点（仅 `name = "mesa"`，不设 `mesaType`），使 MobileGestalt `HasMesa` / `touch-id` 生效并让 System Settings 出现 Touch ID 入口。
- `unixnu-sheng-fingerprint-ctl-bio-unlock.patch` + `applekeystorestate-bio-unlock.patch`：见 9.3。

### 9.2 FPC 桥接与 BiometricKit 服务（阶段 2/3）

- `scripts/fp/sheng_fpc_bridge.{h,c}`：通过现有 `org.unixnu.fingerprint` 内核控制通道封装 FPC1020 TA 操作（BIO_INIT、加密 DB 加载/保存、SET_ACTIVE_GID、KeyMint Gatekeeper HAT 供给、传感器等待/采集、录入步进/完成、匹配/自适应更新、模板列表/删除、触发 AKS 生物解锁）。沿用现有 `/var/run/sheng-fp-operation.lock` 与每启动一次 `BIO_INIT` receipt，与 `Xiaomi Fingerprint.app`/sudo 指纹共享同一 TA 模板库（`/var/db/sheng-fp/db.bin`），不破坏 Android 侧数据。
- `scripts/fp/sheng_biometricd.m`：实现身份目录（catalog 存放在 `/private/var/db/sheng-touchid/catacomb`，启动时自动收养 TA 中已有的 FPC 模板）、录入进度/对齐包（3060 字节节点拓扑）、匹配/失败计数/锁态查询（IOKit AppleKeyStore selector 7/17 DER 解析）、保护配置持久化等。真机上已确认进程初始化、BIO_INIT receipt、TA 模板列表读取成功（非注册测试时已运行通过）。
- 录入失败回调、取消竞争、超时与释放检测均以串行 `_hwQueue` + 可重入会话锁实现。

### 9.3 KeyStore 生物解锁（阶段 4 最小实现）

- `NativeKeyStoreKeybag.h`：首次密码解锁/首次设置密码后在内核内存缓存软件主密钥 `bioMasterKey_`（模拟 SEP 持有的生物解锁密钥；仅软件信任，重启即失效）；新增 `canBioUnlock()` 与 `unlockWithBioMaster()`，在锁定后无需密码即可重新解包类密钥。
- `NativeKeyStoreEvents.cpp`：新增导出 `native_aks_bio_unlocked()`；成功后在 30 秒窗口内将 selector 17/35 的 `sls` 报为 `7`（BioUnlocked）、`ss |= 0x10`（mesa token），selector 7 同步置 `0x10`；`aks_unlock_device(0, NULL, 0)` 空口令消费该状态并清除软锁标志；锁定/密码解锁/重置会清除或失效该令牌。
- `FingerprintProbe.cpp` 新增 `setsockopt(SHENG_FP_CTL_BIO_UNLOCKED)`（root-only 控制通道）调用 `native_aks_bio_unlocked()`；守护进程仅在 `forUnlock` 真实匹配成功且允许后触发，并在 `BKMatchDetailUnlocked` 中返回 YES。

### 9.4 已完成的离线验证

- `python3 tests/test_automation.py`：23 项全部通过（含 Touch ID 补丁接线/幂等、对齐包与策略纯 C 测试）。
- `xcrun clang ... sheng_biometricd.m sheng_fpc_bridge.c` 编译通过；`UNIXNU_PAGE_SIZE=16384 python3 scripts/build-fingerprint-app.py` 构建并签名通过。
- 在现有构建请求上实际运行 `build_fingerprint_runtime`：生成含 `xpc/launchd.plist`、签名与 `fingerprint/sheng-biometricd` 的 addon，合并缓存中 `com.apple.biometrickitd` 的 ProgramArguments 已指向新守护进程。
- `AppleKeyStoreState` 宿主测试 `test_closed_boundary.py`、`test_keybag_crypto.py` 全部通过；额外临时宿主测试验证了 `unlockWithBioMaster()` 在锁定后恢复类 A 密钥。

### 9.5 待真机验证（需要重新编译刷机）

1. 刷入新 boot 后运行 `/Users/apple/Desktop/编译双启动镜像.command` 生成并刷入：确认 `/private/var/ngpu/xpc/launchd.plist` 与签名生效，`pgrep biometrickitd` 不再出现原版进程，`com.apple.biometrickitd` 由 `sheng-biometricd` 提供；`ioreg -p IODeviceTree -l | grep -A3 mesa` 可见 `/arm-io/mesa`。
2. 打开 System Settings → Touch ID & Password，确认出现 Touch ID 入口，尝试录入（需手指多次按压/抬起侧边传感器）、重命名、删除，观察 `log show --predicate 'process == "sheng-biometricd"'` 和 `/var/log/sheng-touchid.log`。
3. 用 `sheng-fp-cli identify` 交叉验证 Touch ID 录入的模板可被现有 TA/Gatekeeper 身份体系识别；再验证锁屏 Touch ID 解锁（观察 `sysctl kern.unixnu_aks_diag` 的 selector 9/17 返回与 sls=7 是否触发）。
4. 已知待适配风险：`BiometricKitXPCServer` 在 macOS 27.3 的 `performGetBiometrickitdInfoCommand:` 结构体布局沿用 K90/iOS 推测，若 System Settings 报错需真机日志校正；`BKMatchDetailCredentialSet/ACM` 尚未实现；Keychain 生物 ACL、第三方应用 LAContext 需后续验证。
