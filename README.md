# 轻译（QingYi）v1.1.2

Windows 桌面翻译工具：划词即出「翻译 / 复制」两个图标，另有快捷翻译浮层、原生分辨率截图编辑、截图翻译、截图识字；支持微软免费引擎、百度翻译开放平台 API 与大模型（OpenAI 兼容）API。

## 快速开始

- **下载安装版（推荐）**：到 [Releases](https://github.com/Fate31643/QingYi/releases/latest) 下载 `QingYi_Setup_v1.1.2.exe`，双击按中文安装向导安装：
  - 默认安装到 `%LocalAppData%\Programs\QingYi`（按当前用户安装，默认无需管理员权限；也可在向导「选择目标位置」页自行改为其它目录，例如 `D:\Apps\QingYi`）。
  - 离线 OCR（PP-OCRv6）已随安装包自带并装到安装目录的 `components\ocr`，**安装后立即可用，无需首次释放或联网下载模型**。
  - 提供开始菜单「轻译」与桌面快捷方式，支持 Windows「设置 → 应用」标准卸载；开机自启（若开启）自动指向安装后的程序路径。
  - 主程序文件名为 `QingYi.exe`（启动后只在托盘待命，不弹窗；界面与托盘名称均为「轻译」）。
  - **卸载**：通过「设置 → 应用 → 轻译」或开始菜单「卸载 轻译」卸载；卸载会自动结束正在运行的轻译并清理其开机自启项，**默认保留 `%AppData%\轻译` 下的用户配置、API 密钥与历史记录**（如需彻底清除可手动删除该文件夹）。
  - 程序未做商业代码签名，若 Windows SmartScreen 拦截，点击「更多信息」→「仍要运行」。
- **历史单文件绿色版**：`v1.0.0` 及更早的 Release 提供单文件 `QingYi.exe`（内嵌 OCR、解压到临时目录运行）；也可按下文自行用 `build.ps1` 打包单文件版。安装版与绿色版共用 `%AppData%\轻译` 配置，同一时刻单实例运行（同时只会有一个实例驻留托盘）。
- **从源码运行 / 自行打包**：见下文「从源码运行 / 重新打包」。注意离线 OCR 二进制组件（约 32 MB）**不随源码仓库分发**（已被 `.gitignore` 忽略），打包前需按说明放置到 `components/ocr`。

开源许可：**Apache License 2.0**（见根目录 `LICENSE`；第三方组件遵循各自许可证，完整许可文本已内嵌在软件「设置 → 关于」中）。

各版本改了什么见 [CHANGELOG.md](CHANGELOG.md)；每个 Release 的说明里也会自动带上对应版本的改动清单。

### 下载校验与 GitHub 来源证明

由 GitHub Actions 自动构建发布的安装包（带 `.sigstore.json` 与 `SHA256SUMS.txt` 附件的版本）附有 **GitHub Artifact Attestation（构建来源证明）**：它用本仓库的 GitHub 工作流身份签名，证明该文件由本仓库 `.github/workflows/release.yml` 从对应标签源码构建且未被篡改。下载后任选一种方式验证：

1. **核对 SHA-256**（与 Release 说明或 `SHA256SUMS.txt` 中的值比对）：
   ```powershell
   Get-FileHash .\QingYi_Setup_vX.Y.Z.exe -Algorithm SHA256
   ```
2. **在线验证来源证明**（需安装 [GitHub CLI](https://cli.github.com/) 并先执行一次 `gh auth login`）：
   ```powershell
   gh attestation verify .\QingYi_Setup_vX.Y.Z.exe --repo Fate31643/QingYi --signer-workflow Fate31643/QingYi/.github/workflows/release.yml --deny-self-hosted-runners
   ```
3. **离线验证来源证明**（把 Release 中的 `QingYi_Setup_vX.Y.Z.exe.sigstore.json` 下载到安装包同目录，不用登录 GitHub）：
   ```powershell
   gh attestation verify .\QingYi_Setup_vX.Y.Z.exe --bundle .\QingYi_Setup_vX.Y.Z.exe.sigstore.json --repo Fate31643/QingYi --signer-workflow Fate31643/QingYi/.github/workflows/release.yml --deny-self-hosted-runners
   ```

> 说明：GitHub 来源证明解决「这个安装包确实出自本仓库、没有被掉包」；它**不是 Windows Authenticode 商业证书签名**，因此 SmartScreen 仍可能提示「未知发布者」。`v1.1.0` 及更早由维护者本地打包发布的安装包以 Release 说明中的 SHA-256 校验为准，后续由自动工作流构建的标签版本会自带来源证明。

| 操作 | 说明 |
| --- | --- |
| 划词 | 在任意程序里**拖动选中**或**双击选词**，旁边浮出两个等大的黑色图标：「译」= 翻译，右侧叠框图标 = 复制 |
| 鼠标远离图标 | 超过约 240 像素自动收起两个图标（译文弹窗不受影响） |
| 点「译」 | 弹出译文窗口，**只显示译文**；右下角复制图标可一键复制译文（短暂显示对勾）；点窗口外任意处或按 Esc 收起 |
| 点「复制」 | 把选中的文字写入剪贴板，并短暂显示「已复制」 |
| `Alt+C` | 快捷翻译浮层：自动读取当前选区并翻译；也可直接输入文本回车翻译；带翻译历史侧栏、固定窗口、切换翻译服务 |
| `F1` | 截图：进入后悬停窗口自动高亮（单击直接选中该窗口，拖动则自由框选）；左上角信息条显示坐标/尺寸，支持锁定宽高比、选区圆角与阴影；选区下方为 SnowAir 风格单行工具栏（左端可拖动），绘图工具选中时弹出颜色/粗细/填充浮条；光标旁放大镜显示 11×11 像素、坐标、色值，`Ctrl+C` 复制色值。`Enter` 完成复制，`Esc` 取消，`Ctrl+Z/Y` 撤销重做，`Ctrl+S` 保存（成功后自动关闭截图界面） |
| `Alt+X` | 截图翻译：框选（或悬停单击窗口）→ 识别与翻译过程播放扫描特效 → 译文**原位覆盖原图**（按原文字墨迹测量定位、图标行首自动避让）；`Enter` 复制带译文的截图；点工具栏「翻译」在译文 / 原文间切换 |
| `Alt+S` | 截图识字：框选 → 选区播放从上到下扫描线 → 识别完成后弹出结果窗口（可复制） |
| `Alt+Q` | 划词翻译开关：在开启 / 关闭划词翻译之间切换，与右键托盘菜单「启用划词翻译」勾选同步并弹出提示 |
| 托盘左键 | 按「设置 → 通用 → 单击托盘图标」：打开设置 / 打开快捷翻译 / 开关划词翻译 / 截图（默认）/ 无操作 |
| 托盘右键 | 「打开快捷翻译」「启用划词翻译」（可勾选切换）「截图」「微软翻译 / 百度翻译 / 大模型翻译」（三选一勾选，对应 `default_provider`）「设置」「退出」 |

热键冲突（被其它程序占用或与本软件其它热键重复）时设置页会提示并恢复原值；每项热键右侧均有「删除」按钮可清空为「未设置」（解除绑定），「恢复默认」一键还原；默认值：`F1` / `Alt+C` / `Alt+X` / `Alt+S` / `Alt+Q`。

## 功能清单（对照 SnowAir 翻译相关能力）

- 划词翻译（新增，按需求实现）：轮询检测划选 → 浮动双图标 → 翻译 / 复制；译文弹窗仅显示译文。
- 快捷翻译浮层（对应 SnowAir 的 `Alt+C` 快捷翻译）：语言选择、语言互换、消息气泡、字数统计、服务切换、翻译历史侧栏（新建 / 切换 / 删除 / 清空）、窗口固定、拖动、四边 / 四角拉边缩放（含右下角手柄）；每次呼出为新会话，历史自动保存。
- 翻译服务：微软（免费）、百度翻译开放平台、大模型 API。
- 多语种与自动方向：22 种常用语言；源语言「自动检测」、目标语言「自动（中英互译）」；中英混排按行数/汉字占比判断方向；简繁转换（字形级）。
- 截图（外观与交互仿 SnowAir）：原生分辨率框选与导出（不降采样）；抓屏方案仿 SnowAir `ScreenCapture.cpp`：检测到有高级颜色（HDR）屏时走 DXGI 桌面复制（`IDXGIOutput5::DuplicateOutput1`）申请 `R16G16B16A16_FLOAT`（FP16 scRGB 线性，1.0=80 尼特）表面，按 Windows `SDRWhiteLevel`（SDR 内容亮度白点）做反比缩放 + sRGB 编码色调映射（GPU 着色器执行，与 SnowAir 64K LUT 公式数值一致），避免 8 位抓屏把超白点亮度截成 255 死白（过曝）；纯 SDR 走 GDI 快路径，单块屏 DXGI 失败只对该屏回退 GDI，会话闲置 5 秒自动释放显存；`Ctrl+S` / 工具栏「保存」在文件成功写入后自动关闭截图界面（取消对话框或写入失败则保留界面以便继续操作）；悬停窗口自动识别高亮（单击选中窗口、拖动自由框选）；选区 2px 绿边（#34C759）+ 8 个 8px 白控点；左上信息条 `X / Y`、锁定宽高比、尺寸 `W×H px`、选区圆角（带滑条）与阴影开关；选区下方深色单行工具栏（左端 3×2 圆点手柄可拖动），顺序仿 SnowAir，颜色/粗细/填充作为绘图属性浮条按需弹出；放大镜为深色圆角卡片 + 11×11 像素放大 + 全幅绿十字 + 坐标/色值，`Ctrl+C` 复制色值；10 种标注工具、撤销重做、完工复制、保存 PNG/JPEG、贴图、识别、翻译、截取全屏。
- 截图识别 / 翻译的扫描动效（仿 SnowAir `ToolOcr`）：点击「翻译」或「识别文字」立即出现横贯选区、从上到下循环的柔光扫描线（300ms 一轮，最短播放保证可看见）；识别完成后切换为按识别行矩形的循环逐行扫框（660ms 一轮、行错开最多 200ms，描边 80% + 填充 10% 主题绿）；翻译结果落地时播放 460ms 逐行扫框 + 每槽内容 120ms 淡入（行延迟 step=min(20ms, 200ms/(n-1))）。识别文字在扫描结束后弹出结果窗口（「复制文字」左侧带「翻译」按钮，点击直接翻译识别原文，随后变为「原文」可切回，缓存不重复请求接口），翻译则直接原位覆盖。
- 截图翻译（原位覆盖对齐优化）：按每行像素测量真实墨迹框（阈值 + 行投影，跳过行首图标与圆点，避免遮挡图标）确定文字左缘与基线中心；段落分组收紧（行距阈值 0.55 倍字高），译文行数与原行数一致时逐行槽位对齐，不一致时按原文段高均分槽位并保持字号接近原字高；每槽底色单独采样原文外圈中位色，宽度只取覆盖原文与译文所需宽度，避免糊住右侧内容。`翻译` 按钮带选中态，再点一次切换原文。
- 外观：浅色 / 深色 / 跟随系统；无边框圆角卡片；字体仿照 SnowAir 使用系统字体（Microsoft YaHei / Microsoft YaHei UI，西文与 emoji 回退 Segoe UI / Segoe UI Emoji），字号整体放大一号；设置窗口自绘标题栏与外圈投影（淡且平滑渐隐的阴影随窗口自绘，下拉弹窗打开时不消失），可拖动 / 边缘缩放 / 最大化；所有弹出菜单自绘单层圆角边框，输入框右键菜单为白底中文。
- 托盘常驻、单实例（再次运行会唤出已有实例的设置窗口）、开机自启、全局热键；数据布局仿 SnowAir：用户配置默认存 `%AppData%\轻译`，exe 旁放 `config.json` 即切换便携模式（本机历史 `local.json` 始终留 `%AppData%\轻译`）。
- 命令行：`QingYi.exe --enter=quick|settings|screenshot|ocr`、`--reset`（重置配置，不动历史）、`--auto-start`（自启时静默进托盘）。

## 翻译服务与回退

在「设置 → 翻译服务」选择默认引擎：

| 引擎 | 类型 | 需要配置 | 本机实测（2026-12-25） |
| --- | --- | --- | --- |
| 微软翻译 | 免费（Bing 翻译网页接口） | 无 | 可用（中→英、英→中、日→中均成功） |
| 百度翻译开放平台 | 你的 AppID + 密钥 | 必填 | 已按官方通用翻译 API 规范实现（MD5 签名、语种映射、错误码中文提示、长文本分段）；**没有密钥，未做真实调用验证** |
| 大模型 API | OpenAI 兼容 `/chat/completions` | Base URL、API Key、模型名、系统提示词（可改） | 已验证缺少配置/连接失败的错误提示；**没有可用 Key，未做真实调用验证** |

**回退规则**：微软为唯一免费引擎；百度与大模型消耗你自己的额度，只在被选为默认引擎时调用，失败直接显示原因，不静默回退。旧版配置里已移除的引擎（离线 / 谷歌 / 哔哩哔哩）启动时自动改回微软。

### 百度翻译开放平台

1. 到 <https://fanyi-api.baidu.com/> 申请通用翻译（标准版）AppID 与密钥。
2. 填入「设置 → 翻译服务 → 百度翻译开放平台」，点「测试百度翻译」。
3. 请求：`POST https://fanyi-api.baidu.com/api/trans/vip/translate`，表单 `q / from / to / appid / salt / sign`，`sign = md5(appid + q + salt + 密钥)`（32 位小写）；超过约 1800 字自动分段。语种映射：`zh-CN→zh`、`zh-TW→cht`、`ja→jp`、`ko→kor`、`fr→fra`、`es→spa` 等。

### 大模型 API

- 默认预设：DeepSeek（`https://api.deepseek.com/v1`，`deepseek-chat`），另有 OpenAI、通义千问、智谱 GLM、Kimi、硅基流动快捷填充；也可填任意 OpenAI 兼容地址（含本地 Ollama 等，`localhost/127.0.0.1` 自动绕过代理）。
- 只使用非流式 `/chat/completions`；提示词要求只输出译文，自动去掉 ` thinking…` 与 Markdown 代码围栏。

## 使用说明与限制

- **划词触发**：仅由鼠标拖动（≥5px）或双击/三击触发，不支持纯键盘选区的自动弹出；选区文本上限 5000 字符。
- **选区读取**：先走 Windows UI Automation `TextPattern`（Notepad 等已验证，不改剪贴板）；不支持的程序（如 Tk 窗口）回退为模拟 `Ctrl+C`，读取后**恢复你原有的剪贴板文本**（已实测）。剪贴板里原本是图片/文件等非文本时无法恢复，会被选区文本覆盖。
- **终端类窗口**（cmd / PowerShell / Windows Terminal / mintty / PuTTY）不做 Ctrl+C 兜底，避免打断程序；请改用截图翻译或快捷翻译。
- **管理员权限窗口**：普通权限运行时收不到其选区/热键，需右键以管理员身份运行轻译。
- **截图**：先整屏截原生像素再变暗后框选（静态截图框选）。显示与导出均按原生像素 1:1；本机单屏 1920×1080 逻辑 / 200% 缩放下验证：框选 300×200 逻辑 = 产物 600×400 像素，与屏幕像素一致。多显示器与混合 DPI 仅做虚拟桌面合并与比例换算，**未实测**。
- **未包含的 SnowAir 模块**：屏幕录制、演示画布、长截图、包浆 / 水印 / 反色 / 多边形 / 星形等扩展标注；贴图不含透明度和描边设置；截图识别结果为独立结果窗口（非 SnowAir 的原位可编辑文本层），悬停高亮为窗口级（非元素级）；原图覆盖翻译不含逐词彩色采样与长按对比；语言方向被指定而原文含路径/代码等无需翻译片段时，这些片段保持原文不覆盖。
- **离线 OCR**：PP-OCRv6 模型随安装包提供（需 CPU 支持 AVX2/FMA）。**安装版**直接把模型装在安装目录 `components\ocr`，运行时优先直接读取，启动即用；**自打单文件便携版**内嵌在 exe 内，首次识别释放到 `%AppData%\轻译\plugin` 后复用（exe 同级若有完整 `components\ocr` 也会优先使用）。
- 快捷翻译浮层唤醒时不抢焦点；点击输入框才进入编辑。未固定时点外部/失焦/按 Esc 收起；固定后常驻置顶，直到点关闭或再按 `Alt+C`。

## 目录结构

```
QingYi/
├─ README.md / LICENSE / VERSION / requirements.txt
├─ .github/workflows/release.yml  GitHub Actions 自动构建 + 来源证明（actions/attest）+ 发布 Release 工作流
├─ build_installer.ps1       一键构建安装包入口（调用 installer/build_installer.py）
├─ build.ps1                 打包单文件便携版脚本（把 OCR 组件与许可文本内嵌进 轻译.exe）
├─ installer/
│  ├─ build_installer.py     两段式安装包构建脚本（PyInstaller onedir -> Inno Setup）
│  ├─ qingyi_onedir.spec     PyInstaller onedir 配置（主程序 QingYi.exe，不含重复内嵌 OCR）
│  ├─ setup.iss              Inno Setup 标准安装包脚本（简体中文向导、免提权安装、自启与卸载处理）
│  └─ version_info.txt       Windows 版本资源（由 build_installer.py 按 VERSION 自动生成）
├─ assets/                   应用图标 logo.ico / logo.png
├─ licenses/                 第三方许可汇总文本、生成脚本与上游原文（THIRD_PARTY_LICENSES.txt 内嵌进程序）
├─ tools/fetch_ocr.py        一键下载离线 OCR 组件到 components/ocr
├─ src/                      源码（Python + PySide6，含 uia_gen COM 包装）
├─ components/ocr/           【不入库，需按下文自行准备】离线 OCR 运行库与 PP-OCRv6 模型
├─ release/                  【不入库】安装包构建产物（QingYi_Setup_vX.Y.Z.exe）
└─ 轻译.exe                  【不入库】build.ps1 生成的单文件便携版产物
```

### 安装版与便携版分发

- **安装版（主推）**：分发 `QingYi_Setup_vX.Y.Z.exe` 一个安装文件即可。安装目录内包含 `QingYi.exe`、`_internal\` 运行库与 `components\ocr\` 离线 OCR；用户配置、密钥、历史与日志仍存于 `%AppData%\轻译` 和 `%LocalAppData%\轻译`，**不会被打进安装包或留在安装目录**（除非用户自己往安装目录放入 `config.json` 主动开启便携模式）。
- **单文件便携版（自行打包）**：运行 `build.ps1` 得到的单个 `轻译.exe` 可独立拷走分发，OCR 首次使用时释放到 `%AppData%\轻译\plugin`。配置、密钥与历史同样在系统用户目录，不随 exe 泄露。

### 数据与日志位置（仿 SnowAir）

| 类别 | 默认位置 | 说明 |
|---|---|---|
| 用户设置 `config.json` | `%AppData%\轻译\config.json` | **便携模式**：exe 同目录已存在 `config.json` 时，读写 exe 旁这份（启动时不会主动在程序目录新建） |
| 本机数据 `local.json` | `%AppData%\轻译\local.json` | 保存**快捷翻译**历史（`history` 节，最多 100 个会话，可在快捷翻译右上角「翻译历史」查看/清空）；**划词翻译与截图识字/截图翻译不记录历史** |
| 缓存 `Cache` | `%LocalAppData%\轻译\Cache` | 下拉框箭头图标缓存（`Cache\UI\`）等；设置页「数据与配置 → 打开缓存目录」（位于「打开日志目录」旁）可一键打开 |
| 日志 `Logs` | `%LocalAppData%\轻译\Logs\QingYi-YYYY-MM-DD.log` | 按天分文件，自动清理 14 天前旧日志；记录启动、OCR 释放、配置写入失败与未捕获异常 |
| 离线 OCR 插件 | 安装目录 `components\ocr`（安装版）；`%AppData%\轻译\plugin`（单文件版释放） | 查找顺序：exe 同级完整 `components\ocr` → `%AppData%\轻译\plugin` → 包内内嵌组件释放 |

`config.json` 关键字段：`default_provider`、`source_lang`、`target_lang`、`theme`、`baidu.{appid,secret}`、`llm.{base_url,api_key,model,system_prompt}`、`selection.{enabled,drag,double_click}`、`hotkeys.{screenshot,quick_translate,screenshot_translate,screenshot_ocr,selection_toggle}`、`tray_click`、`auto_start`。密钥为明文保存在该 JSON 中，请勿把填过密钥的 `config.json` 发给别人。点设置里「重置配置」或命令行 `--reset` 会备份为 `config.json.bak` 并恢复默认设置（不动翻译历史，便携模式下保留 `config.json` 占位）。配置写入失败不再静默忽略，会弹托盘通知并写入日志。

## 从源码运行 / 重新打包

### 1. 环境依赖

- Windows 10 / 11 x64，Python 3.11+（开发环境为 Python 3.13）。
- 离线 OCR 需要 CPU 支持 **AVX2 / FMA** 指令集（仅在线翻译、截图、划词不依赖此项）。

```powershell
git clone https://github.com/Fate31643/QingYi.git
cd QingYi
pip install -r requirements.txt
```

### 2. 准备离线 OCR 组件（必须，不入源码仓库）

`components/ocr/` 已被 `.gitignore` 排除。OCR 引擎与模型均来自上游 **lw.PPOCR.C v1.3.0** 官方 Release，本软件所用的运行库 DLL 与模型文件已与该 Release 内文件逐字节核对一致（SHA-256 相同）。

#### 方式 A：一键脚本（推荐）

在仓库根目录执行：

```powershell
python tools/fetch_ocr.py
```

脚本会自动下载下面两个官方 zip（合计约 49 MB）并提取所需文件到 `components/ocr/`。如果已手动下载好两个 zip，也可以离线指定目录执行：`python tools/fetch_ocr.py --zip-dir <zip所在目录>`。

#### 方式 B：手动下载

打开上游发布页 <https://github.com/lxw112190/lw.PPOCR.C/releases/tag/v1.3.0>，下载这两个附件：

| 下载附件 | 直链 | 解压后复制哪些文件 | 放到 |
| --- | --- | --- | --- |
| `lw.PPOCR.C-1.3.0-windows-x64-msvc.zip`（16.5 MB） | <https://github.com/lxw112190/lw.PPOCR.C/releases/download/v1.3.0/lw.PPOCR.C-1.3.0-windows-x64-msvc.zip> | `lw.PPOCR.C-1.3.0-windows-x64-msvc/bin/` 下的 `lw_ppocr_c.dll`、`msvcp140.dll`、`msvcp140_1.dll`、`msvcp140_2.dll`、`msvcp140_atomic_wait.dll`、`msvcp140_codecvt_ids.dll`、`vcruntime140.dll`、`vcruntime140_1.dll`（共 8 个 dll；`api-ms-*.dll` 不需要） | `components/ocr/runtime/` |
| `lw.PPOCR.C-1.3.0-ppocrv6-small-runtime.zip`（30.6 MB） | <https://github.com/lxw112190/lw.PPOCR.C/releases/download/v1.3.0/lw.PPOCR.C-1.3.0-ppocrv6-small-runtime.zip> | `ppocrv6-small/` 下的 `det.lwm`、`cls.lwm`、`rec.lwm`、`ppocr_keys.txt`（共 4 个文件） | `components/ocr/models/` |

放好后目录应为：

```
components/ocr/
├─ runtime/
│  ├─ lw_ppocr_c.dll
│  └─ （7 个 MSVC 运行库 dll）
└─ models/
   ├─ det.lwm
   ├─ cls.lwm
   ├─ rec.lwm
   └─ ppocr_keys.txt
```

程序只校验上表 5 个核心文件（`lw_ppocr_c.dll` 与 4 个模型/字典文件）存在且非空；`pack.id` / `runtime.id` 只是版本标记，可写可不写。打单文件便携版时 `build.ps1` 会把 `components/ocr` 内嵌进 `轻译.exe`；打安装包时 `setup.iss` 会把 `components/ocr` 原样装进安装目录（优先被程序直接读取）。

### 3. 运行与打包

```powershell
python src\main.py                                         # 源码运行（托盘常驻；直接读取项目根目录 components\ocr）

# 打标准安装包（推荐分发方式）：PyInstaller onedir + Inno Setup -> release/QingYi_Setup_v<VERSION>.exe
python installer\build_installer.py                        # 或 powershell -ExecutionPolicy Bypass -File .\build_installer.ps1

# 打单文件便携版（自包含单 exe）：-> 根目录 轻译.exe（内嵌 OCR 与许可文本）
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

打标准安装包额外需要 **Inno Setup 6**（含中文语言包 `ChineseSimplified.isl`）：
- 可用官方安装包免管理员安装：`innosetup-6.7.3.exe /VERYSILENT /CURRENTUSER /DIR=E:\Tools\InnoSetup`，并将 `ChineseSimplified.isl` 放入安装目录的 `Languages\`（上游仓库 `jrsoftware/issrc` 的 `Files/Languages/Unofficial/` 目录内提供）。
- 构建脚本会自动在常见安装路径中查找 `ISCC.exe`，也可通过 `python installer\build_installer.py --iscc "C:\路径\ISCC.exe"` 或环境变量 `ISCC_PATH` 显式指定。
- 版本号唯一权威源为根目录 `VERSION` 文件；`build_installer.py` 会自动同步 `src/settings_ui.py` 的 `VERSION`、`installer/version_info.txt` 以及传给 Inno 编译器的版本宏，避免版本号漏改。

源码运行模式不支持注册开机自启，需使用安装版或打包后的 exe。

另外：`licenses/THIRD_PARTY_LICENSES.txt` 已随仓库提供，`build.ps1` 直接使用；`licenses/build_licenses.py` 仅供维护者按当时依赖的精确版本重新汇总许可原文时参考。

### 4. GitHub 自动构建与来源证明发版

仓库已配置 `.github/workflows/release.yml`（Windows runner 自动拉取 OCR 与 Inno Setup 6.7.3 + 中文语言包，无需本机手工打包）：

- **正式发布（推送标签触发）**：
  1. 修改根目录 `VERSION`（如改为 `1.1.2`），并在 `CHANGELOG.md` 补一条同号的 `## vX.Y.Z` 段落（发版工作流会自动把它写进 Release 说明；没补会带一条提醒），提交并推送到 `main`（标签名必须与 `VERSION` 一致为 `vX.Y.Z`，否则门禁拒绝构建）。
  2. 推送标签：`git tag v1.1.2` 后 `git push origin v1.1.2`（或在 GitHub 网页新建同名标签的 Release 也可触发）。
  3. 工作流自动完成：安装依赖 → 拉取 OCR → PyInstaller onedir + Inno 打包 → 版本与内嵌许可校验 → `actions/attest` 生成 **GitHub Artifact Attestation** → CI 内用 `gh attestation verify` 分别做离线与在线自验 → 把安装包、`SHA256SUMS.txt`、`.sigstore.json` 上传到对应 Release 并设为 Latest → 最后按**无登录访客链接**下载核对哈希。
- **手动试跑（不发布 Release、不动任何线上安装包）**：在 GitHub「Actions → Release (build + GitHub attestation) → Run workflow」手动触发；会完整跑构建、签名与验证，并把产物作为工作流附件（保留 7 天）保存，供本机下载实测 `gh attestation verify`。

## 第三方组件与致谢

- 交互与功能参考 **SnowAir**（作者 **CM-idea**，https://github.com/CM-idea/SnowAir ，开源许可证：Apache License 2.0，Copyright (c) 2026 CM-idea）：快捷翻译浮层、翻译历史、全局热键、托盘与主题；截图框选与窗口高亮、选区信息条、放大镜、工具栏外观与绘图属性浮条、识别/翻译的扫描线·逐行扫框·淡入动效、原图覆盖翻译排版，以及 HDR 抓屏方案（`ScreenCapture.cpp` 的 DXGI `DuplicateOutput1` FP16 scRGB 桌面复制、按系统 `SDRWhiteLevel` 白点反比缩放与 sRGB 编码的色调映射公式、空帧重建与会话缓存策略）亦参考 SnowAir 实现；离线 OCR 组件 `lw_ppocr_c.dll` 及 PP-OCRv6 模型取自本机 SnowAir 插件目录原样复制。SnowAir 的 ScreenCapture 模块源自 xland/ScreenCapture（`https://github.com/xland/ScreenCapture`，Copyright (c) xland，MIT License），MIT 许可原文如下：
  ```
  Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
  The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
  THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
  ```
- 划词按钮与划词弹窗感谢 **manggo**（作者 Pylogmon，https://manggo.pylogmon.cn ，闭源软件）的交互设计；manggo 的界面构建框架 **MyGo**（作者 egoist，https://github.com/egoist/mygo ，`v1.0.0-beta.15`，MIT License）在此一并致谢。
- **lw.PPOCR.C**（`https://github.com/lxw112190/lw.PPOCR.C`，MIT，`Copyright (c) 2026 天天代码码天天`）：内嵌纯 C 离线 OCR 推理引擎 `lw_ppocr_c.dll`（无第三方推理运行时依赖）。
- **PP-OCRv6 模型与字典**（`https://github.com/PaddlePaddle/PaddleOCR`，Apache License 2.0，`Copyright (c) PaddlePaddle Authors`）：内嵌 `det/cls/rec.lwm` 与 `ppocr_keys.txt`（包标识 `ppocrv6-small-1.3.0`）。注意模型是 Apache-2.0 而非 MIT。
- 图标与字体：界面全部 SVG 图标均为代码自绘几何矢量（「选择」光标为自写直线多边形）；Logo 图形由思源黑体 Noto Sans SC Bold（SIL OFL 1.1，© 2014-2021 Adobe）离线生成位图（依 OFL 官方 FAQ 1.1/1.1.1/1.13，图形不受 OFL 约束；**exe 内不含任何字体文件**）；界面字体在运行时调用 Windows 系统已安装的 Microsoft YaHei 字体栈渲染。溯源记录见 `licenses/logo_and_icon_provenance.txt`。
- **PySide6 / Shiboken6 / Qt 6（6.12.1）**：LGPL-3.0 许可（以独立 DLL 动态链接方式提供，可替换对应 Qt DLL；附带 Mesa3D `opengl32sw.dll` 为 MIT 许可）。
- **Python 3.13 运行时**：PSF License Version 2（含官方 LICENSE 所列历史许可）；捆绑 OpenSSL 3.5.7（Apache-2.0）及标准库 C 组件 Expat、libffi（MIT）、bzip2、Unicode UCD（Unicode License V3）。
- **Pillow 13.0.0**：MIT-CMU 许可（随附其完整 LICENSE，涵盖捆绑的 libwebp、lcms2、libavif、FreeType、libjpeg、libtiff、openjpeg、zlib、xz 等 C 库许可）。
- **comtypes**（MIT，含自动生成的 `uia_gen` COM 包装代码）、**olefile**（BSD 许可，Pillow 依赖）。
- **PyInstaller**：引导程序按 Bootloader Exception 嵌入（免除组合程序 GPL 限制）；打入的运行钩子 `_pyi_rth_utils` 为 Apache-2.0，`setuptools`/`more_itertools` 等为 MIT，`packaging` 为 BSD-2-Clause/Apache-2.0，`typing_extensions` 为 PSF-2.0。
- 以上全部组件的版权行与许可证原文已汇总到 `licenses/THIRD_PARTY_LICENSES.txt`（由 `licenses/build_licenses.py` 从上游官方 LICENSE 文件自动生成）并内嵌进 `轻译.exe`；软件「设置 → 关于 → 第三方组件与致谢 → 查看完整许可文本」可随时查看或保存副本。
- 微软翻译使用 Bing 翻译网页接口，请求格式参考 SnowAir 实现。
- 本软件不收集、不上传任何文本或图片；联网只发生在你主动翻译且当前使用在线引擎时。

## 开源许可

- 本仓库轻译自身代码采用 **Apache License 2.0**（全文见根目录 `LICENSE`）。
- 内嵌、调用或参考的第三方组件（SnowAir、lw.PPOCR.C、PaddleOCR PP-OCRv6 模型、PySide6/Qt、Python、Pillow、comtypes、olefile、PyInstaller 等）遵循其各自的原始许可证，版权声明与许可全文见 `licenses/THIRD_PARTY_LICENSES.txt` 及上文「第三方组件与致谢」。
- 用户通过「设置」自行填写的百度 / 大模型 API 密钥仅保存在本机配置文件（`%AppData%\轻译\config.json` 或便携模式 exe 同级 `config.json`），仓库与发布产物中均不包含任何个人密钥。
