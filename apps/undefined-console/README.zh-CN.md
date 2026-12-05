<p align="center">
  <a href="README.md"><img src="https://img.shields.io/badge/%F0%9F%8C%90_Switch_to_English-English-0969da?style=for-the-badge" alt="Switch to English" /></a>
  <br/>
  <sub><a href="README.md">English</a> · <b>简体中文</b></sub>
</p>

# Undefined Console

面向 Undefined 的 `Tauri v2` 管理客户端，用于连接远程 Management API 和 Runtime API。

## 目标

- 支持 `Windows`、`macOS` 和 `Linux` 桌面端构建
- 基于同一套代码库支持 Android 构建
- 面向移动端友好的壳层，用于连接远程实例
- 本地连接配置档案，支持分别设置 Management 与 Runtime 的协议和端口

## 脚本

Biome 固定为 **2.5.10**，与 Chat 及根目录 WebUI 配置保持一致。使用 `npm ci` 进行可复现安装，使用 `npm run check` 运行完整校验套件。本应用的 `biome.json` 是独立嵌套配置（`root: false`）；详见[构建文档](../../docs/build.zh-CN.md#6-git-hook-集成)。

```bash
npm ci
npm run dev           # Vite Web 壳层
npm run build         # 共享前端构建产物
npm run tauri:dev           # 桌面端开发壳层
npm run tauri:build         # 桌面端生产安装包
npm run tauri:build:no-strip # Linux 本地打包失败时的 workaround
npm run tauri:android -- --apk
```

## Linux 本地构建说明

在部分较新的 Linux 发行版上，本地 AppImage 打包可能会在 `linuxdeploy` 阶段因 `strip` 兼容性而失败。如遇到此问题，请使用：

```bash
NO_STRIP=true npm run tauri:build
```

或者：

```bash
npm run tauri:build:no-strip
```

## 连接模型

- **Management**：打开配置好的 WebUI，并可在导航前使用管理密码登录。
- **Runtime**：探测所配置 Runtime 的 `/health` 与 `/openapi.json`。聊天鉴权在 Undefined Chat 或 WebUI 中配置。

连接编辑器会保存主机地址，以及 Management 与 Runtime 各自的协议/端口选择。新建档案默认使用 HTTP；对于 TLS 端点请选择 HTTPS。已有的使用 `managementUrl` / `runtimeUrl` 的档案在迁移时会保留原有的 HTTP/HTTPS 协议和端口。IPv6 主机支持输入 `::1` 或 `[::1]`，并统一生成仅带一对中括号的 URL。保存并重新加载已迁移的档案会保留这些选择。

`npm test` 使用内存存储与网络/导航桩运行连接迁移、保存/重载、探测和登录回归测试。它已包含在 `npm run check` 中，不会连接真实实例。

该脚手架有意保持前端壳层轻量，适合同时嵌入浏览器托管的 WebUI 与 Tauri 客户端中。

## Android 说明

Release 工作流需要 Android SDK、Java 17 及 Android 签名 secrets，并按 ABI 输出已签名的 release APK 产物。

## Android 发布签名

Android 应用标识符为 `com.undefined.console`。

Release 工作流目前要求在 `release` 环境中配置以下 GitHub Actions secrets：

- `ANDROID_KEYSTORE_BASE64`
- `ANDROID_KEYSTORE_PASSWORD`
- `ANDROID_KEY_ALIAS`
- `ANDROID_KEY_PASSWORD`

在本地生成密钥库，例如：

```bash
keytool -genkeypair \
  -v \
  -keystore undefined-console-release.jks \
  -alias undefined-console \
  -keyalg RSA \
  -keysize 4096 \
  -validity 3650
```

将其编码用于 GitHub Secrets：

```bash
base64 -w 0 undefined-console-release.jks
```

随后将生成的单行 Base64 字符串存入 `ANDROID_KEYSTORE_BASE64`，并将对应的密码和别名填入另外三个 secrets。

在 Release 工作流运行期间，CI 将执行以下步骤：

1. 将密钥库解码到 runner 临时目录。
2. 写入 `src-tauri/gen/android/keystore.properties`。
3. 修补生成的 Android Gradle app 模块以附加发布签名配置。
4. 为每个 ABI 分别构建已签名的 release APK。
