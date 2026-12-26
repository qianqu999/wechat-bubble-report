# Windows 首次运行

本页适用于 Windows x64。Mac 请读[Mac 配置与采集](macos.md)。让用户把 ZIP 交给能访问本机文件和微信窗口的 Codex。解压后在本轮直接执行脚本。若仅收到“安装这个技能”，安装后跑 `setup` 即止。要做报告时继续执行对应流程。不要要求用户提前装 Python、运行终端或下载微信插件。

## 给 Codex 的启动命令

把 `$skill` 换成解压后含 `SKILL.md` 的目录，工作文件和成品使用不同的绝对路径。以下命令由 Codex 运行，按目的选一条，不要全部执行。

```powershell
$start = Join-Path $skill 'scripts\start.ps1'
& $start setup
& $start setup --render-only
& $start demo --example team --out (Join-Path $task '同事示例.html')
& $start capture --contact '松子' --year 2025 --work (Join-Path $task 'private\session-a') --proof
```

- 无参数等同于 `setup`。`doctor` 还检查微信程序的常用安装路径。三者都不截图、不翻页。`demo` 和 `render` 只准备排版，`capture` 会先自检全部组件，通过后才等待指定窗口。`plan`、`look`、`review`、`prepare`、`join`、`check` 不安装第三方包。已有用户授权时可直接运行对应命令。
- `capture` 核对目标、日期与授权的规则见[窗口说明](windows.md)。安装权限与读取私聊是两件事。用户只同意配置环境时，不能试读任何聊天。核对用行图需在本次许可范围内。真实内容只在私有任务目录处理，不作为安装参数、测试样本或共享附件。
- 等进程结束，检查 `$LASTEXITCODE`。首次下载可能需几分钟，保持原进程，不要反复启动。返回 0 后再宣布成功。返回失败时处理具体错误，修复后运行原命令。已有采集进度时按窗口说明续采。

## 运行环境和故障处理

1. 启动器优先使用已有可用的 64 位 CPython 3.12 至 3.14，必要时从 [NuGet 的 Python 包](https://www.nuget.org/packages/python/3.13.17) 获取专用解释器并校验 SHA-256。专用目录默认位于 `%LOCALAPPDATA%\WechatBubbleReport`。不写系统 Python、不改 PATH 或注册表、不自动安装微信。
2. 脚本按任务在独立虚拟环境检查版本与实际导入，仅在缺失、版本不匹配或自检失败时安装或修复。Python 组件来自 PyPI，随包三个 `requirements-*.txt` 锁定版本与 Windows 安装包散列值。优先用系统中文 OCR，缺少时使用带本地模型的 RapidOCR。排版优先用已有 Chrome 或 Edge，必要时由 [Playwright](https://playwright.dev/python/docs/browsers) 获取专用无界面 Chromium。在空白离线页面验证排版能力。
3. 首次下载需联网。若安全沙箱拦截安装，按宿主规则申请必要联网、写入或进程权限，不关闭安全设置。可用 `$env:WBR_HOME = Join-Path $task '.bubble-runtime'` 指向持久、可写的私有短路径。后续命令复用此路径，不放到采集目录、技能目录或分享目录。用户无需自己找包。企业网络不允许下载时，说明具体缺失项，不要转用不明镜像。
4. 解释器有问题可设 `$env:WBR_PYTHON='portable'` 再运行入口。若系统策略不允许 PowerShell 脚本且已有上述兼容 Python，在准许的环境中可直接用 `python -I -B -X utf8 "<技能目录>\scripts\report.py" setup` 及同入口的其他命令，自动安装逻辑仍在。不要改变脚本执行策略。
5. 若用户没有简体中文识别组件，脚本会自动尝试备用引擎。系统引擎自检能过但反复误读时，可设 `$env:WBR_OCR='rapidocr'`，在新的私有目录重新识别。浏览器受限时可用 `$env:WBR_BROWSER='private'`。这些变量只对当前进程和子进程生效。要完全禁止脚本补下载时可设 `$env:WBR_OFFLINE='1'`，已就绪的环境仍可使用，`WBR_WHEELS` 可指向经授权的本地 wheel 目录，文件仍需通过散列校验。
6. 若任务环境无法访问用户电脑上的微信，自动安装不能补足窗口权限。已有聊天文件时继续离线制图。未获授权时不访问窗口，不向其他设备或外部服务传送聊天记录。

若需释放空间，先结束脚本，仅清理本技能独立运行目录，确认里面没有用户的工作文件。之后会按需重新配置。
