移动端接入说明（方案 B）
=========================

手机上用可信 HTTPS 打开验收地址。Chrome 菜单或 Safari 分享菜单中选择
「添加到主屏幕」，从主屏幕图标打开并核对独立窗口和问答功能。
离线可重新打开静态界面，动态问答及证据需要联网。
同源 /mobile 是移动布局网页壳，可用于手机浏览器对照。

原生 Flutter 应用
-----------------
在项目根目录执行 python tools/prepare_mobile.py。安装 Flutter SDK 和
Android 工具链后，在 dist/medqa_mobile 目录执行：

    flutter run --dart-define=MEDQA_BASE_URL=https://验收地址
    flutter build apk --release --dart-define=MEDQA_BASE_URL=https://验收地址

iOS 在 macOS 上用 Flutter 和 Xcode 运行，验收时使用同一个 HTTPS 地址。
Android 工程生成时已加入 INTERNET 权限。URL 由构建参数注入。

三个接口
--------
GET  /health       读取组件状态
GET  /demo/cases   加载演示题库
POST /ask          提交 question 和 session_id，显示状态、答案、证据和分段耗时

用同一个服务测试网页、PWA 和原生应用。现场分别留存主屏幕图标、
独立窗口、原生问答截图，以及可对照的响应状态、证据和分段耗时。
