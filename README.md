# macOS 微信 4.x 文字聊天记录离线提取工具

将 **macOS 微信 4.x（实测支持 4.1.x ~ 4.2.1，Apple Silicon / Intel）** 本地聊天记录数据库离线解密，并按**单聊 / 群聊**自动拆分为易读的 `.txt` 纯文本文件、`.csv` 会话总览索引以及 `.html` 离线浏览网页。

## 特性

- **不修改原版微信**：无需对 `/Applications/WeChat.app` 原地重签，无需 `sudo` 权限，无需关闭 macOS SIP。
- **纯本地离线运行**：所有数据库解密与文本转换均在本机离线完成，不上传任何数据。
- **开箱即用的 TXT 分类导出**：
  - `txt_仅纯文字/`：按 `单聊/` 与 `群聊/` 分类，每个联系人/群聊单独一个 `.txt`，仅保留纯文字对话。
  - `txt_按会话导出/`：保留 `[图片]`、`[语音]`、`[链接/文件/引用]` 等消息类型上下文标记。
  - `会话总览索引.csv`：按消息数排序列出所有会话的消息量、纯文字条数与起止时间（UTF-8 BOM 编码，支持 Excel / Numbers 直接打开）。
- **一键无痕清理**：支持导出完成后一键清除临时调试副本与本机缓存的明文密钥。

---

## 前置准备

1. **macOS 系统环境**：已安装 Xcode Command Line Tools（终端运行 `xcode-select --install`）及系统自带 `/usr/bin/python3`。
2. **同步手机历史聊天记录（可选）**：
   - 如果手机上的旧聊天记录是通过「备份聊天记录至电脑」生成的加密备份包（在 Mac 微信聊天窗口中翻不到），请先在**手机微信**打开：`我 -> 设置 -> 聊天 -> 聊天记录迁移与备份 -> 迁移 -> 迁移到电脑微信`，将需要提取的聊天记录迁移至 Mac 微信本地库。

---

## 快速使用

克隆本仓库并赋予脚本执行权限：

```bash
git clone https://github.com/bugdealerovo/wechat-macos-txt-exporter.git
cd wechat-macos-txt-exporter
chmod +x macos_extract_key.sh
```

### 1. 环境自检（只读，不修改任何文件）

```bash
./macos_extract_key.sh check
```

### 2. 一键提取密钥并导出全部 TXT 聊天记录

```bash
./macos_extract_key.sh all --days 36500 --out ./export
```

> **提示**：
> - 首次提取密钥时会正常退出正在运行的微信，并启动一个临时的隔离副本。
> - macOS 15+ 首次运行会弹出 **“想要访问来自其他 App 的数据”** 权限提示，请点击 **「允许」**；若弹出微信登录确认窗口，点击 **「进入微信」** 并在手机端确认即可自动完成密钥捕获与导出。

### 3. 单独转换已有 JSON 为 TXT（可选）

如果已经通过 `chatlog-keeper` 导出了 `wechat_messages.json`，可直接运行：

```bash
python3 export_to_txt.py --json ./export/wechat_messages.json --out ./export
```

### 4. 导出完成后清理临时副本与本机密钥残留

确认 `./export` 下的 `.txt` 文件无误后，建议清理本机临时调试副本（约 700 MB）及缓存密钥：

```bash
./macos_extract_key.sh clean
```

---

## 导出目录结构示例

```text
export/
├── txt_仅纯文字/
│   ├── 单聊/
│   │   └── 联系人A.txt
│   └── 群聊/
│       └── 示例群聊.txt
├── txt_按会话导出/
│   ├── 单聊/
│   └── 群聊/
├── 会话总览索引.csv
├── wechat_messages.html
└── wechat_messages.json
```

---

## 隐私与免责声明

- 本工具仅供**备份与管理用户本人在自身设备上合法登录的个人数据**使用，严禁用于任何侵犯他人隐私或违反法律法规的用途。
- 仓库 `.gitignore` 已默认屏蔽所有 `export/`、`*.db`、`*.key`、`*.txt`、`*.csv`、`*.json`、`*.html` 等数据文件，请勿强制提交个人聊天记录至公开仓库。

## 致谢

- [labazhou2024/chatlog-keeper](https://github.com/labazhou2024/chatlog-keeper) —— macOS 隔离调试副本与启动期 WCDB 密钥捕获核心实现
- [anpingjing/wechat-chatlog-decrypt-export](https://github.com/anpingjing/wechat-chatlog-decrypt-export) —— macOS 自动化流程参考
