# 微信文字聊天记录多端离线提取工具（macOS / Windows / Android）

将 **macOS**、**Windows**（微信 4.x 新架构）以及 **Android**（`EnMicroMsg.db`）的微信本地聊天记录离线解密，并按 **单聊 / 群聊** 自动拆分为易读的 `.txt` 纯文本文件与 `.csv` 会话总览索引。

---

## 支持平台与推荐路线一览

| 设备 / 系统 | 推荐提取路线 | 对应脚本 | 是否需要 Root / 关 SIP |
|---|---|---|---|
| **macOS**（微信 4.1.x ~ 4.2.1+，Apple Silicon / Intel） | 直接运行 macOS 一键脚本（隔离副本提取密钥 + 离线导出 TXT） | `./macos_extract_key.sh` | **不需要**（免 `sudo`、免关 SIP、不改原版 `WeChat.app`） |
| **Windows 10 / 11**（微信 PC 4.0.x ~ 4.2.x `Weixin.exe`） | 直接运行 PowerShell 一键脚本（优先只读内存扫描 + 离线导出 TXT） | `.\windows_extract.ps1` | **不需要** |
| **Android 手机（未 Root 普通手机，推荐）** | 手机微信 `设置 -> 聊天 -> 聊天记录迁移与备份 -> 迁移 -> 迁移到电脑微信`，再跑上方 **Windows** 或 **macOS** 脚本 | `macos_extract_key.sh` 或 `windows_extract.ps1` | **不需要 Root**（最安全稳妥） |
| **Android 手机（已 Root / 安卓模拟器 / Termux）** | 纯 Python 直接离线解密 `EnMicroMsg.db`（支持 `--adb` 自动拉取，也可在手机 Termux 本地跑） | `python3 android_export.py` | 需要 Root 权限读取 `/data/data/com.tencent.mm` |
| **iPhone / iPad** | 若电脑空间充足可用 Finder/iTunes 不加密备份；空间不足则同样通过手机微信「迁移到电脑微信」后跑 **macOS / Windows** 脚本 | `macos_extract_key.sh` 或 `windows_extract.ps1` | **不需要越狱** |

---

## 导出成果保存位置与目录结构（三端统一格式）

### 1. 运行结果保存在哪里？

各平台脚本均支持自定义输出路径；若运行时未手动指定输出路径，则保存在以下默认目录：

| 平台脚本 | 自定义保存路径参数（推荐） | 未传该参数时的默认保存路径 |
|---|---|---|
| **macOS** (`./macos_extract_key.sh`) | `--out ./export`（保存在当前目录下的 `export/`） | `~/wx-macos-work/export`（即 `/Users/<用户名>/wx-macos-work/export`） |
| **Windows** (`.\windows_extract.ps1`) | `-OutDir .\export`（保存在当前目录下的 `export\`） | `%USERPROFILE%\wx-win-work\export`（即 `C:\Users\<用户名>\wx-win-work\export`） |
| **Android** (`python3 android_export.py`) | `--out ./export_android` | `./export_android`（当前命令所在目录下的 `export_android/`） |
| **单独 JSON 转 TXT** (`python3 export_to_txt.py`) | `--out ./export` | `./export`（当前命令所在目录下的 `export/`） |

### 2. 输出目录内部结构

无论从哪个平台提取，最终生成的文字记录结构完全一致：

```text
export/
├── txt_仅纯文字/
│   ├── 单聊/
│   │   └── 联系人A.txt          # 仅保留纯文字对话：[YYYY-MM-DD HH:MM:SS] 发送人: 内容
│   └── 群聊/
│       └── 示例群聊.txt
├── txt_按会话导出/
│   ├── 单聊/                    # 除文字外，保留 [图片]、[语音]、[链接/文件/引用] 等上下文标记
│   └── 群聊/
├── 会话总览索引.csv              # UTF-8 BOM 编码（Excel / Numbers 直接打开），按消息数降序索引所有会话
├── wechat_messages.html         # 桌面端导出附带：本地浏览器离线气泡阅读网页
└── wechat_messages.json         # 桌面端导出附带：结构化全量 JSON
```

---

## 一、 macOS 版使用指南（微信 4.1.x ~ 4.2.1+）

### 前置条件
- 已安装 Xcode Command Line Tools（终端执行 `xcode-select --install`）及系统自带 `/usr/bin/python3`。
- 若需要提取手机上的历史记录，请先在手机微信选择 **「迁移 -> 迁移到电脑微信」**（注意：选“迁移”而非“备份聊天记录至电脑”）。

### 运行步骤

```bash
chmod +x macos_extract_key.sh

# 1. 环境只读自检（不修改任何文件）
./macos_extract_key.sh check

# 2. 一键提取密钥 + 导出 + 按会话拆分为 TXT
./macos_extract_key.sh all --days 36500 --out ./export

# 3. 确认 ./export 下的 TXT 无误后，一键清理临时调试副本与本机缓存密钥
./macos_extract_key.sh clean
```

> **提示**：macOS 15+ 首次启动隔离副本时会弹出 **“想要访问来自其他 App 的数据”** 系统弹窗，点击 **「允许」**；若弹出微信登录确认小窗口，点击 **「进入微信」** 并在手机上确认即可自动完成提取。

---

## 二、 Windows 版使用指南（微信 PC 4.x `Weixin.exe`）

### 前置条件
- Windows 10 / 11，已安装 **Python 3.10+**（安装时勾选 `Add Python to PATH`）。
- 本机已登录你的微信，且需要提取的聊天记录已同步或从手机「迁移」至电脑端。

### 运行步骤（在 PowerShell 中执行）

```powershell
# 如提示脚本执行策略限制，先对当前窗口临时放行：
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# 1. 环境只读自检（自动查找 xwechat_files 数据目录）
.\windows_extract.ps1 check

# 2. 一键提取密钥 + 离线解密 + 拆分为 TXT
# （若微信存储位置改到了自定义盘符，可加 -DataRoot "D:\xwechat_files"）
.\windows_extract.ps1 all -Days 36500 -OutDir .\export

# 3. 导出完成后清理本机缓存密钥与临时目录
.\windows_extract.ps1 clean
```

---

## 三、 Android 手机版使用指南

### 路线 A：未 Root 普通安卓手机（最推荐）
Android 7+ 系统限制了非 Root 环境读取 `/data/data/com.tencent.mm` 私有沙盒（且微信禁用了 `adb backup`）。对于普通未 Root 手机：
1. 确保手机与电脑连接同一 Wi-Fi（或热点），打开手机微信：`我 -> 设置 -> 聊天 -> 聊天记录迁移与备份 -> 迁移 -> 迁移到电脑微信`。
2. 迁移完成后，直接在电脑上运行上方的 **Windows 脚本（`windows_extract.ps1`）** 或 **macOS 脚本（`macos_extract_key.sh`）** 即可无损导出全部 `.txt`。
*(备选：也可以在电脑安装自带 Root 权限的安卓模拟器如 MuMu/雷电，把聊天记录迁移到模拟器微信中，再用下方路线 B 直接提取。)*

### 路线 B：已 Root 安卓手机 / Root 安卓模拟器 / 手机端 Termux

`android_export.py` 采用 **纯 Python（仅依赖 `pycryptodome`）** 逐页解密 SQLCipher `EnMicroMsg.db`，无需编译 `pysqlcipher3`，可在 Windows / macOS / Linux 或**安卓手机本机 Termux** 上直接运行。

```bash
pip3 install pycryptodome
```

#### 用法 1：电脑通过 ADB 自动从已 Root 手机/模拟器提取并导出 TXT
```bash
python3 android_export.py --adb --out ./export_android
```

#### 用法 2：对已导出的 `EnMicroMsg.db` 与 `auth_info_key_prefs.xml` 离线解密
- 数据库路径：`/data/data/com.tencent.mm/MicroMsg/<32位目录>/EnMicroMsg.db`
- 配置文件路径：`/data/data/com.tencent.mm/shared_prefs/auth_info_key_prefs.xml`

```bash
python3 android_export.py \
  --db ./EnMicroMsg.db \
  --prefs ./auth_info_key_prefs.xml \
  --out ./export_android
```

#### 用法 3：直接在安卓手机本机 Termux（已 Root）中运行
```bash
pkg install python
pip install pycryptodome
su -c "cp /data/data/com.tencent.mm/shared_prefs/auth_info_key_prefs.xml ./ && cp /data/data/com.tencent.mm/MicroMsg/*/EnMicroMsg.db ./EnMicroMsg.db && chmod 644 ./auth_info_key_prefs.xml ./EnMicroMsg.db"
python android_export.py --db ./EnMicroMsg.db --prefs ./auth_info_key_prefs.xml --out ~/storage/downloads/wechat_txt
rm -f ./EnMicroMsg.db ./auth_info_key_prefs.xml
```

#### 用法 4：已知 7 位数据库密钥（或手动传入 `--uin` / `--imei`）
```bash
python3 android_export.py --db ./EnMicroMsg.db --key a1b2c3d --out ./export_android
```

---

## 四、 单独将已有 `wechat_messages.json` 转为 TXT

```bash
python3 export_to_txt.py --json ./export/wechat_messages.json --out ./export
```

---

## 文件清单

| 文件 | 说明 |
|---|---|
| `macos_extract_key.sh` | macOS 微信 4.x 一键自检、隔离副本取密钥、导出与清理脚本 |
| `windows_extract.ps1` | Windows 微信 4.x PowerShell 一键自检、取密钥、导出与清理脚本 |
| `android_export.py` | Android `EnMicroMsg.db` 纯 Python SQLCipher 离线解密与 TXT 导出工具（支持 ADB / 离线 / Termux） |
| `export_to_txt.py` | 跨平台通用转换器：将 `wechat_messages.json` 按单聊/群聊拆分为纯文字 `.txt` 与 `.csv` 索引 |

---

## 隐私与免责声明

- **全程离线**：所有数据库解密与文本转换均在用户本机离线完成，不含任何上传与遥测逻辑。
- **合规边界**：本仓库工具仅限用于**备份与管理用户本人在自身设备上合法登录的个人数据**，请勿用于任何侵犯他人隐私或违反法律法规的用途。
- **防泄漏保护**：仓库 `.gitignore` 已默认屏蔽所有 `export*/`、`*.db`、`*.key`、`*.txt`、`*.csv`、`*.json`、`*.html` 等数据文件，请勿强制将个人聊天记录提交至公开仓库。

## 致谢

- [labazhou2024/chatlog-keeper](https://github.com/labazhou2024/chatlog-keeper) —— 桌面端（Windows / macOS）数据库密钥提取与离线解密核心实现
- [anpingjing/wechat-chatlog-decrypt-export](https://github.com/anpingjing/wechat-chatlog-decrypt-export) —— 桌面端自动化导出流程参考
