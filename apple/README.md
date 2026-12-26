# Stellar Video · Apple 客户端

同一套 SwiftUI 和 AVPlayer 客户端支持 iPhone、iPad 和 Mac。要求 iOS / iPadOS 17 或 macOS 14 及以上。

## 首次运行

1. 按[服务端说明](../README.zh-CN.md)启动 Stellar Video，确认设备能连到服务。外出时可先接入自己的私有网络。
2. 用 Xcode 打开 StellarVideo.xcodeproj。Mac 选择 Desktop，iPhone 和 iPad 选择 Mobile。在真机运行时选自己的签名团队，按需设置唯一的 Bundle ID。请将个人签名配置留在本地。
3. 运行后填写播放器根地址和访问码。模拟器连接本机服务可使用 http://127.0.0.1:18770。真机请使用设备可访问的服务地址。仅在可信私网使用 HTTP。记住登录时，钥匙串保存会话，退出登录会移除会话。

## 观看

- 在目录中搜索、收藏，或从最近播放中续看。进度与网页版共用，重新打开影片时刷新。
- 优先尝试原画直放。无法播放时尝试兼容模式。切换到其他音轨使用服务端 HLS 转码，最高 720p，会增加 NAS 负载。
- 支持主副文本字幕、字号、延迟以及本次播放导入的本地字幕。图片字幕、在线搜索、离线下载和文件改名暂未集成。画中画和外接播放时，自绘字幕可能无法随画面显示。

## 开发与测试

工程已生成。改动 project.yml 后在 apple 目录运行 xcodegen generate。Desktop 的 Test 操作覆盖地址和字幕等单元测试。

Mobile 的界面测试使用专用模拟器和临时生成的双音轨静音视频。先在仓库根目录准备好 Python 依赖、Node.js 和带 libx264 的 ffmpeg，再执行以下命令。

    npm ci
    npm run build
    .venv/bin/python apple/demo.py

服务监听 127.0.0.1:18979。在 Xcode 里选择 Mobile 和模拟器，执行 Test。每次完整测试前重启演示服务以清空上次播放进度。测试结束后用 Ctrl+C 停止服务。
