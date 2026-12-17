# Lumina

Windows 剪贴板管理器。常驻托盘，自动记录文本 / 图片 / 文件的复制历史，支持全文检索、
分类标签、Pin 固定、JSON 格式化查看，以及带标注（矩形、圆形、箭头、画笔、马赛克、
文字）的区域截图。

技术栈：Python 3.13 + Tkinter，数据库 SQLite（含 FTS5 全文索引）。主入口 `main.py`，
业务代码在 `lumina/`，测试在 `tests/`，数据库在 `data/lumina.db`。

# 快速开始

依赖只装在项目 `.venv` 里，**系统 `python` 没有**，所以下面统一用虚拟环境解释器。
先装依赖：

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

再启动（不带子命令即等价于 `run`）：

```powershell
.venv\Scripts\python.exe main.py
```

首次运行会按代码内置默认值在项目根生成 `config.json`（`db_path` 是相对路径
`data/lumina.db`），之后所有设置改动都写回它。仓库**不跟踪** `config.json`
—— 它会变，而且可能含有密匣的密钥材料。

环境有问题先跑自检，别靠猜：

```powershell
.venv\Scripts\python.exe main.py doctor
```

它会一次列出解释器（是否 venv）、各运行时依赖、Tesseract 的版本与语言包、
配置文件 / 数据库 / 日志的落点。用系统 `python` 启动时，OCR、托盘、密匣会
静默降级 —— `doctor` 会把这种「看起来正常但少东西」的状态直接标出来。

常用快捷键在 `config.json` 里配置，默认 `ctrl+alt+v` 采集、`ctrl+alt+s` 区域截图、
`alt+v` 打开历史面板。

标题栏的「工具」下拉提供三个独立的调试小工具，粘贴即解析，结果可一键复制
（只读展示，不写剪贴板历史）：

- **JSON 格式化** — 格式化接口入参，重复键告警。结果栏**只放转换后的 JSON 本身**，
  不附字段结构摘要（用户明确要求去掉）。
  底部左下角的「JSON ▾」下拉与剪贴板详情栏那颗按钮**是同一份代码**：
  模式清单、文案、顺序、图标、勾选语义全部来自 `lumina/json_modes.py`，
  只有「怎么转换」的调用流程各自实现（详见下面「JSON 下拉的唯一来源」）。
  五项依次是 **格式化**（2 空格）、**压缩**（紧凑单行）、
  **展开转义**（把字符串值里的 `\n` 展开成真实换行，用来读被挤成一行的异常栈）、
  **Java 转义**、**恢复原文**（原样回显左栏输入）。
  **Java 转义**先压成紧凑单行，再整体转成 **Java 字符串字面量内容**——可直接贴进实体类的
  `setPayload("...")`，由用户自己在两侧补双引号（状态栏会写明这一点）。
  逐字符转义 `\` → `\\`、`"` → `\"`、LF/CR/TAB/BS/FF → `\n` 等，
  其余控制字符与孤立代理字符走 `\uXXXX`，中文原样保留。
  **不用特判 `u` 陷阱**：JLS 3.3 按前导反斜杠奇偶判定，转义产出的 `\\u0041`
  实测 javac 编译通过且值为字面 `\u0041`；测试里用**真实 javac 编译 + 运行回读**
  验证 Java 侧 `String` 的值恰好等于紧凑 JSON。
  命名依据：JLS §3.10.7 的官方术语是 **Escape Sequences**，Java 生态的事实标准
  API 是 `StringEscapeUtils.escapeJava()`（早先叫「参数化」，无规范出处且易与
  parameterized query 混淆，已改）。**注意与 `escapeJava` 有一处刻意不同**：
  它会把中文转成 `\uXXXX`，这里保留原文以便阅读。
  模式是窗口状态而非一次性动作——切了压缩之后继续输入仍按压缩展示。
  JWT 窗口没有这个下拉（它没有可转换的模式，多一个空入口只会让人以为漏了什么）。
- **日期转换** — 版式照用户给的参考图重做，是**三栏并排**（其他工具是左右两栏，这个是三栏，
  而且**没有底栏**）。从上到下：**① 实时时钟条**（横跨全宽）→ **② 三栏卡组**。
  三栏依次是：

  | 栏 | 标题 | 输入 | 两个下拉 | 结果 |
  |---|---|---|---|---|
  | 1 `stamp` | 时间戳 → 日期时间 | 时间戳（秒/毫秒均可） | 自动识别 · 目标时区 | 北京时间日期时间 |
  | 2 `date` | 日期时间 → 时间戳 | `2026-11-04 15:32:33` | 时间基准 · 输出单位 | 纯数字串（默认毫秒） |
  | 3 `zone` | 北京时间 → 美东时间 | 北京时间 | 时间基准 · 结果时区 | 美东日期时间 + `EST UTC-5` |

  每栏内部的元素顺序固定（与参考图一致）：**标题 → 副标题 → 输入框 → 标签+下拉 ×2 →
  绿色通栏「转换」按钮 → 浅绿结果块**。结果块是**淡绿底 + 淡绿描边**，块内第一行左边写
  「转换结果」、右边是绿色的「复制」，下面才是深绿色的结果值；结果块所在行 `weight=1`，
  窗口拉高时只有结果块变高。
  三栏用 `grid` 的 `uniform="pane"` 强制等宽，**每栏 `padx` 必须对称**（每侧 `GAP//2`）——
  早先写成「首栏左侧 0、末栏右侧 0」，实测三栏宽度 403/398/403 差 5px，肉眼能看出来。
  ① 是**一行三列**：`当前北京时间 ｜ 当前时间戳 ｜ 当前美东日期`，三列等宽，列间以 1px
  竖线分隔；三个时间值统一用绿色（这套主题里的「活数据」色），每秒自动刷新。
  美东日期下面标出星期与 `EST`/`EDT`。**小绿点只在底行两处**——左下「实时更新中」、
  右下「本地时区」（跟在美东那一列的正下方并对齐该列左缘）——绿点是「这个值在实时跳」
  的可见凭据，三格各自的说明行都不加（加满就不成其为标记了）。
  三根输入各自独立：一栏填错不会影响另一栏的结果；下拉一改**立刻重算**（不走 180ms 防抖，
  因为改下拉是有意动作，等防抖只会显得卡）。
  **底栏整个去掉了**（用户明确要求）：三栏各自带主按钮和「复制」，没有可放底栏的东西。
  基类因此加了 `has_footer` 开关（默认 `True`，只有本窗口覆写成 `False`），
  `_build()` 里的高度偏移量按同一条件减掉 `FOOT_HEIGHT + 1`，省下的高度全部给正文。
  没有状态栏之后的反馈改走**结果块标题行**：复制成功临时显示「已复制 N 字符」、
  没有结果时显示「还没有结果可复制」，1.6 秒后恢复成「转换结果」——`_toast(key, text)`
  必须由触发点显式传栏名，早先按「当前激活栏」找会串到隔壁去。
  时钟与美东日期是**实时值**，点「清空」只清三个输入框，时钟条保留——
  否则窗口看起来像坏了。
  **美东夏令时自行按规则计算，不走 `zoneinfo`**：Windows 不自带 IANA 时区库，本项目
  也不依赖 `tzdata`，`ZoneInfo("America/New_York")` 在本机直接抛 `ZoneInfoNotFoundError`。
  规则是 3 月第二个周日 07:00 UTC 起、11 月第一个周日 06:00 UTC 止（2007 年起固定）。
  两种 DST 边界都处理了：**前拨跳过的那一小时**（美东 02:00–02:59 不存在）报错而非猜一个；
  **回拨重叠的那一小时**（美东 01:30 出现两次）取较早的 EDT 并明确告知。
  `convert()`（自动判定那套）的时间差**不取绝对值**：终点早于起点时明说「终点比起点早」
  并把状态灯点红，而不是悄悄对调两个时间给出方向相反的结论。跨夏令时的一天会老实算出 25 小时。
  纯逻辑在 `lumina/datetime_tools.py`（零 UI 依赖，`tests/test_datetime_tools.py` 直接测）：
  三栏分别对应 `timestamp_to_zone()` / `to_timestamp()` / `convert_zone()`，
  统一返回 **4 元组** `(主值, 副行, 状态文本, 状态类型)`；选项表 `ZONE_CHOICES` /
  `INPUT_UNIT_CHOICES` / `OUTPUT_UNIT_CHOICES` 是**唯一来源**，界面只遍历不写死。
  历史：早期版本是「一个输入框 + 自动判定三种能力（时间戳 / 时区互转 / 两点时间差）」，
  按用户要求改成纵向分段式；美东日期原本是独立的第二段，后按用户要求并入时钟条成为第三列；
  最后按参考图改成三栏并排。自动判定那条路仍以 `convert()` 保留（`_analyze` 走它），
  但已不是主入口。
  **最小尺寸也比其他工具大**（`min_width = 1000` / `min_height = 620`，其余四个是 660×440）：
  三栏并排，每栏至少要放得下「北京时间 (UTC+08:00)」（实测约 185px），
  宽度退回 660 时每栏只剩 ~205px，下拉文案会被裁成「北京时间 (UTC+08:0」。
  **开窗后三栏都不聚焦**（用户要求「光标不用聚焦到任何输入框」）：`_initial_focus_target()`
  返回 `None`，基类只做 `focus_force()`，光标停在窗口自身而非某个输入框。理由有二：
  三栏是**并列**的三件事（时间戳 / 日期时间 / 时区互转），默认聚焦第一栏等于替用户做了
  选择；而且聚焦会让那一栏的灰色示例文字消失（`_hide_placeholder` 挂在 `<FocusIn>` 上），
  开窗时三栏提示应当同时可见。`focus_force()` **不能跟着删**——ESC 最小化走的是窗口级
  绑定，没有窗口焦点就收不到按键。
- **JWT 解密** — 解码 header / payload 并换算 `exp`/`iat` 为本地时间，标注是否过期。
  **只解码不验签**：本地没有密钥，签名原样列出并明确标注「未校验」。工具名叫「解密」
  是用户选定的文案，但行为上**从不做密码学验证**，界面上那句「未校验」不能去掉。
  兼容 `Bearer ` 前缀、`Authorization:` 头、外层引号、换行折断、标准/URL-safe base64 混用。

工具窗口是**无边框窗口，但不留白**：顶部一条 30px 操作条，左上角是信号条标识 +
**工具名**（`JSON 格式化` / `JWT 解密` / `日期转换`，次级文字色 + 小一号字号，紧跟一道发丝线），
右侧是**最小化 / 最大化 / 关闭**三个线条图形按钮（无文字）。工具名同时作为窗口标题，
任务栏与 Alt+Tab 显示的也是它。**「输入 / 结果」这类分区小标题仍不出现**——左栏蓝条
= 可编辑输入，右栏青条 = 只读结果；右下角斜纹为缩放抓手。
**左右两栏都按字符折行，行为完全一致**：超过栏宽自动换行，不出现横向滚动条。
两栏内容区宽度严格相等，同一段文本在两栏折在同一处。用 `char` 而非 `word` 是因为
JSON 里没有空格，`word` 对一整行压缩 JSON 完全无效；折行只是显示层行为，
`get("1.0", "end")` 取到的仍是原始文本，不会往内容里插入换行符。
底部只有**清空**与**复制结果**两个按钮（JSON 窗口在最左另加一个「JSON ▾」下拉）：
左栏本身可编辑，Ctrl+V 直接粘贴即可，不另设「粘贴」按钮；「复制结果」复制的是
右栏所见文本。

**双击顶栏切换最大化/还原**（工具窗口与主面板一致），符合 Windows 原生习惯。最大化
用的是工作区矩形，不会盖住任务栏。实现要点：`<Double-Button-1>` 只送到「收到第一次
press」的那个控件，所以工具窗口的容器 `rail`、信号条 `mark`、标题 `title_label`
三块要各自绑定；主面板标题栏的大片空白由容器 `title_bar` 接收，绑容器即可。双击后
必须清掉拖动锚点（`_drag_off`），否则最大化窗口会被随后的 `<B1-Motion>` 拖走。
窗口四角是**尖角**，与剪贴板主面板保持一致：主面板 `_make_rounded_bg` 只画矩形
填充、从不调 `SetWindowRgn`，两个窗口并排看若一圆一直就风格割裂。工具窗口的
`_apply_round_region` 相应改用 `CreateRectRgn`（方法名沿用旧名，只为不动调用点），
`_paint_shell` 也改用 `draw.rectangle` 而非 `rounded_rectangle`——圆角时描边要沿弧线
走，视觉上比主面板「软」一档。**注意区域裁剪这一层不能直接删掉**：外壳是按客户区
尺寸绘制的，缺了 `SetWindowRgn` 时 DWM 会在边缘留一圈未绘制的黑边；它现在不产生
圆角，只负责把窗口区域钉成精确的 `width x height`。顶边保留一条冷光扫描线（纯装饰）。

**工具窗口支持八向拖拽改尺寸**：四边各 6px、四角各 12px 的透明热区，光标按方向
变成上下 / 左右 / 斜向箭头。热区压在 `CONTENT_INSET`（8px）那一圈外壳缝隙里，
不会盖住正文与顶栏，所以点边框附近的文字仍是选中文字而不是改尺寸。右下角那道
斜纹抓手只是**视觉提示**（告诉用户「这个角可以拉」），真正的事件由角热区接管。

这里**刻意没有**用主面板那套 Win32 方案（`WS_THICKFRAME` + `WM_NCHITTEST`）。
实测给 `winfo_id()` 那个 TkChild 加上 `WS_THICKFRAME` 后：① 客户区从 920x640 被
压成 **906x626**（多出 14px 非客户区）；② `PrintWindow` 抓到的最外圈像素由干净的自绘
描边色变成 `(227,227,227)` / `(255,255,255)`——**系统灰边露出来了**，与自绘的圆角
裁剪打架（当时四角还是圆角）。本窗口是「整块 Canvas 自绘 + 区域裁剪」，露系统边框
就毁了观感，因此改用纯 Tk 热区，不动任何窗口样式。左侧与上侧缩放会**同步移动原点**（移动量按「实际
改掉的尺寸」算，不是原始鼠标位移），否则窗口会一边缩一边飘。

窗口**正常出现在任务栏与 Alt+Tab 里**。无边框会让 Tk 给窗口打上
`WS_EX_TOOLWINDOW`（该标志的语义就是「不进任务栏」），因此要换成
`WS_EX_APPWINDOW`，并在每次 `<Map>` 时重新声明一次——构造期设置会被 Tk 在映射那
一刻覆盖。工具窗口与主面板共用同一套实现，见 `lumina/taskbar.py`。

**最小化绝对不能翻转 `overrideredirect`。** 这一条是本项目踩得最深的一个坑：

Tk 的 `iconify()` 对无边框窗口直接抛 `TclError: override-redirect flag is set`，
自然的绕法是「临时 `overrideredirect(False)` → `iconify()` → 唤回时再翻回来」。
但**每次翻转都会重建 HWND**（实测 `0x3a2e1480` → `0x559a07c8` → `0x1f40160c`），
新窗口带着 Tk 刚重设的 `WS_EX_TOOLWINDOW` 重新进任务栏，explorer 于是撤掉任务栏
按钮，`WM_SETICON` 设过的图标也一并丢失。用户看到的就是**「窗口一显示，任务栏图标
就没了，点按钮也不切换最小化」**。

正确做法是走 Win32 `ShowWindow(SW_MINIMIZE)` / `SW_RESTORE`：无边框窗口能正常最小化
（矩形移到 `-32000`），而 HWND、扩展样式、框位标志、图标句柄**全程不变**。显隐同理，
用 `ShowWindow(SW_SHOW)` / `SW_HIDE` 而不是 `deiconify()` / `withdraw()`——后者会重新
应用 `overrideredirect` 对应的扩展样式。

主面板的最小化按钮原先调的是 `withdraw()`，那是**隐藏**而不是最小化，窗口会从任务栏
彻底消失，用户再也找不回来。

**ESC 是「最小化到任务栏」，不是关闭。** 主面板与工具弹框一致：`<Escape>` 绑到各自的
`escape()`，内部复用最小化按钮那条路径。三种语义要分清，不要混：

| 动作 | 入口 | 窗口去向 |
|---|---|---|
| 最小化 | ESC / 顶栏最小化按钮 | 留在任务栏，点一下回来 |
| 隐藏 | `hide()`（截图前让位、热键切换） | 从任务栏彻底消失 |
| 关闭 | 顶栏的叉 / `close()` | 销毁窗口，工具弹框释放实例 |

**这条改动牵出两个必须一起修的问题**，否则 ESC 一点就「回不来」或「开出第二个窗」：

1. `show_window` 原来只发 `SW_SHOW`，而**它对最小化窗口完全无效**——实测调完
   `IsIconic` 仍为 True、`winfo_viewable()` 仍为 0，窗口挂在任务栏上永远回不来。
   现在先判 `IsIconic`，为真改发 `SW_RESTORE`。
2. `show()` 原本无条件调 `apply_mode()`，它会按屏幕尺寸重新居中。最小化还原时这
   属于多余动作，实测把最大化几何 `1920x1032` 冲成当时的默认尺寸 `1160x720`
   （默认值现已提到 1360×840，见下面「窗口默认尺寸」一节；这里要记的是
   **「最大化几何被默认值覆盖」这个行为**，不是那个具体数字）。现在先判
   `is_minimized()`，还原路径跳过 `apply_mode()`。

另外**同一工具只保留一个窗口实例**（`panel._tool_windows`）：ESC 改成最小化后，
最小化的窗口仍挂在任务栏上，若再从工具菜单点一次就新建第二个，用户会看到两个同名
窗口、各存一份输入。现在 `open_tool` 命中实例表就只 `summon()` 唤回；点叉关闭时
`close()` 会把自己从表里摘掉，下次重开得到全新实例。

无边框窗口**收不到键盘焦点时 ESC 不会触发**，所以两处都在显示后 `focus_force()`。

### JSON 下拉的唯一来源

剪贴板详情栏与工具弹框都有「JSON ▾」下拉。**它们不是两套平行实现，模式定义只有
一份**：`lumina/json_modes.py`。此前这段东西散在三个地方——`DetailPane` 的
`JSON_MODE_LABELS`、`_transform_json` 里的 `{'format': '格式化', ...}`、
`tool_window` 的 `JSON_MODE_LABELS` 与 `_json_menu` 的 items 列表——靠两条测试
互相比对来防漂移，那其实是「用测试补架构缺口」。

`json_modes` 提供：模式顺序 `MODE_ORDER`、结果态名 `MODE_LABELS`（「已格式化」）、
动作名 `ACTION_LABELS`（「格式化」）、菜单三元组 `MODE_ITEMS`（label / hint / 图标
kind），以及 `build_menu_items()`——直接吐出可交给 `JsonPopup` 的 items 列表。
两侧都调它，菜单因此**必然一致**；测试改成断言 identity（`assertIs`），谁再在
本地抄一份就立刻失败。

**只抽「模式是什么」，不抽「怎么转换」。** 两侧的线程模型与状态机本质不同，
强行合并会破坏详情栏的竞态保护：

| 维度 | 剪贴板详情栏 | 工具弹框 |
|---|---|---|
| 线程 | 后台线程 + 轮询 `collect` | 同线程直接算 |
| 输入 | 历史记录 `row["content"]` | 左栏控件文本 |
| 忙碌/竞态 | `_json_busy` + `_json_request` 序号 | 无（同步） |
| 结果去向 | `_json_text` → 重建预览 | `output` 控件 |

所以 `build_menu_items` 有两个独立开关而**不复用一个**：`busy`（转换中禁用四个
转换项，工具弹框恒传 `False`）与 `can_restore`（是否处于转换态）。合并成一个参数
会让工具弹框在「还没转换过」时也禁用恢复项，或反过来把转换项禁成一片灰。

两侧初始状态差异是**预期之内**的：工具弹框出生即 `format` 态（它生来看格式化
结果），详情栏初始是「原文」态、恢复项禁用。

**Java 转义的结果不做语法着色。** 它的产物不是 JSON，引号全变成 `\"`，
`json_syntax_spans` 的字符串规则整段失配，只剩裸数字与 `true` 被误标成
`num`/`lit`——深色主题下表现为「大部分白字、个别词突然有色」。所以
`_build_text_body` 里 `escape_java` 走纯文本路径（`if self._json_mode !=
"escape_java"` 才调 `_highlight_json`）。

### 顶栏菜单：悬停展开，不带箭头，且要先解锁

工具 / 截图 / **隐域** / 设置四个按钮**文案里没有下拉箭头**（用户要求「统一去掉
下拉的箭头样式」），改为**鼠标悬停自动展开**。可发现性完全由悬停提供，别再以
「提示可点」为理由把 `▾` 加回来；`tests/test_panel_menu_hover.py` 会直接失败。

从左到右的次序固定为 **工具 → 截图 → 隐域 → 设置**：前两颗是日常操作（打开工具、
截屏），**隐域**紧随其后但不再往右挨着设置——用户明确要求它「在截图后、设置前」。
隐域 = **隐秘数据记录**的入口，下拉里只有「密匣」一项，点了打开**密匣 · 银行资产**
窗口（见下节）。

**新增顶栏按钮要同时改三处**，漏一处就是隐蔽 bug：
① `_bind_hover_menu` 的那圈循环；② `_on_global_click` 的放行元组（漏加 → 点它会被
当成「点了其他地方」，刚解锁的悬停立刻被打掉）；③ `_popup_hover_contains` 的
`menu_btns` 列表（漏加 → 它与邻居之间横向划过会被误判为离开、菜单收起，就是记忆里
那个「从右往左划不弹」的方向性 bug）。

**但悬停默认是关闭的**——必须先**点过一次**顶栏菜单按钮才解锁（用户要求「只有
第一次点击上面菜单某一项后才触发鼠标放到某一个菜单上自动弹出下拉框」）。
`_hover_armed` 控制这道门，只挂一次、跨菜单共享：

| 时机 | `_hover_armed` |
|---|---|
| 面板刚构造 | `False` |
| 点任一顶栏菜单按钮（开或收都算） | `True` |
| **点菜单按钮与弹窗以外的任何地方** | 复位 `False` |
| 隐藏 / 最小化面板 | 复位 `False` |

**「点其他地方就取消」是刻意的**（用户要求「点击激活后 如果点击其他地方取消
激活」）：激活只管这一轮操作，用完随手点到列表 / 详情就回到纯点击状态，避免
鼠标偶然扫过顶栏又弹菜单。所以 `_hover_outside_click` 挂在 `win` 的
`<ButtonPress-1>` 上，并且要**放行三类点击**：四颗菜单按钮（那是激活本身）、
弹窗内部（那是菜单自己的交互，否则点一下选项就把激活打掉）、以及任何非 widget
目标（`winfo_toplevel` 会抛，整段包 `try`）。

**离开面板要复位，不是洁癖。** 面板被热键唤出时光标常正好压在按钮上，Tk 会补发
一个 `<Enter>`；若解锁状态一直留着，就会出现「叫出剪贴板就自动蹦出菜单」——这正是
上一轮加延迟想压掉、但根本压不住的那个现象（延迟只挡首次、挡不住之后的每次唤出）。

点击路径当然保留：键鼠习惯不同，触控板用户也没有可靠的悬停。

### 金额保护与隐域解锁

首次进入密匣或记账时设置一个独立保护口令（至少 10 个字符），后续用它解锁金额。存单本金和记账金额在 SQLite 中使用 AES-256-GCM 加密，密文直接放在原 `principal` / `amount_cents` 字段（BLOB）中；随机数据密钥仅在解锁期间保存在进程内存。口令通过 Argon2id 派生包装密钥，`config.json` 只保存 KDF 参数、盐值和经 AES-GCM 包装的数据密钥，不保存口令或明文数据密钥。遗失口令无法恢复金额。

升级首次启动会直接清除旧版密匣/记账表后重建，不生成备份；剪贴板表与其数据不会被清理。除金额字段外，分类、账户、备注、银行/存单名称等元数据仍是明文。

### 密匣 · 银行资产

「隐域 → 密匣」打开的是一个**独立窗口**，与工具窗口共用同一套外壳（无边框 +
自绘描边 + 任务栏归属 + ESC 最小化），但**不进 `TOOLS` 注册表**——那个注册表喂
顶栏「工具」下拉，两者是不同的入口，混进同一个表会让工具菜单里多出一项。
实例表复用 `panel._tool_windows`，key 是 `vault`，同样只保留一个实例。

页面是**两级行结构**：

| 层级 | 内容 |
|---|---|
| 银行主行 | 银行名、存单笔数、本金合计、加权年化、最近到期、预计利息合计、删银行 |
| 存单子行 | 缩进两格、正文字重；名称 + 期限月数、本金、票面年化、到期日 + 倒计时、预计利息、删除 |

列固定为 **银行/存单 · 本金 · 年化 · 到期＋倒计时 · 预计利息 · 操作**。
顶部**三张指标卡固定同一行**：**本金 / 预计利息 / 已到期**；已移除90天内到期卡片，主金额字号按可用宽度适配。本金、预计利息仅计到期日不早于今天的存单（含今日到期），本息与加权年化也采用同一范围；已到期卡仅计到期日早于今天的存单，副行同一行显示「本金 ¥… · 利息 ¥…」，不表示已实际到账。明细倒计时及状态标记仍保留原规则。

**核心口径（改之前先读 `lumina/vault_tools.py`）**：

- 利息是**单利、按月份折算**：`本金 × 年利率 × 月数 ÷ 12`。不是复利，不是按天。
- 加权年化的分母是 **`Σ(本金 × 月数 ÷ 12)`**（资金时间），**不是本金合计**。
  用本金直接平均会低估长期存款、高估短期存款——一笔 6 个月和一笔 3 年的存款，
  占用的资金时间差 6 倍，不该等价看待。
- 到期分三档：**已到期（`≤ 0` 天，含当天）/ 紧急（`≤ 7` 天）/ 正常**。
  （两个阈值不要混：`URGENT_DAYS = 7` 是**颜色档**的边界，
  `SOON_DAYS = 90` 是**指标卡**的统计口径，见下面那条。）
  三档使用独立状态色：已到期赭红（浅色 `#A34E42`，整行淡底 `#F7E9E4`）、
  紧急暗琥珀 `#805A24`、正常青绿 `#237451`。仅已到期铺整行底色；交互蓝不承担状态语义。
- **浅色 / 深色切换**：密匣每次新建窗口默认浅色（暖米白），不跟随 Windows 应用模式，
  也不跟随主面板主题；标题栏右侧的「切换深色 / 切换浅色」可即时切换本窗口，
  不改系统主题、不改数据库。
  当前选择在窗口关闭前有效，关闭后重新打开恢复默认浅色；最小化后唤回保留当前选择。
  切换时原窗口、银行折叠状态与数据保留，主面板和其他工具主题不受影响。
- **布局修正**：密匣角热区限制为 8px，避免覆盖顶栏两角；指标卡高度按实际字体需求统一计算，
  表头和脚注自适应高度；银行名按实际加粗字体测宽，数字列保持普通字重，避免列宽错位。
- **当前视觉：墨蓝金 × 暖米白金**（取自「黄金深一度」长图，替代雾白 × 深海蓝版）：
  深色是长图上半段的墨蓝底 + 香槟金，浅色是下半段的暖米白 + 墨蓝字。

  | 区域 | 浅色（暖米白，默认） | 深色（墨蓝金） |
  |---|---|---|
  | 顶栏 / 窗口背景 | `#F7F4EA` | `#0B1E2A` |
  | 卡片 | `#FFFDF7` | `#142C3A` |
  | 交互蓝 | `#244A68` | `#75B5E8` |
  | 香槟金色条 | `#C9A24C` | `#D8A64A` |
  | 主文字 | `#132B39` | `#E8F0F4` |
  | 次要文字 | `#4F6675` | `#A9BEC9` |
  | 中性细边框 | `#DED7C2` | `#2C4B59` |

  两套 palette 只在 `VaultWindow` 定义，`LedgerWindow` 完全继承、不覆写，
  换肤时密匣与记账不会各自漂色。记账独立默认浅色（暖米白），密匣同样默认浅色；
  记账「记一笔」提供支出 / 收入双段选择，账户快捷项补充支付宝、微信、京东支付、
  银联云闪付；分类 / 账户快捷选择与输入列对齐。流水备注同一行显示，超长以 `...`
  截断，悬停 400ms 显示完整备注（极长内容可滚动）；隐藏、锁定或关闭时清除气泡。
  流水采用分类 / 账户 / 备注 / 金额 / 操作独立对齐列，列标题只显示一次；金额统一列宽右对齐，带收支符号，单行约38px；整行悬停高亮。日期头显示本日收入与净支出（退款冲减支出，转账不计收支），有筛选时注明筛选后小计。金色只作色条与标题点缀，别拿它写正文
  （米白底上对比度不够）；交互蓝与三档状态色保持原色相，测试同时钉死
  色相范围与 AA ≥4.5。顶栏融入背景；外壳 `_edge()` 直接用中性 border，
  不与强调色混色。
- **整窗外壳色只在 `_surface_bg()` 一处定义**（基类 ``_ToolWindow`` 的钩子，
  默认恒等于 `T["window_bg"]`，所以对既有的四个工具窗口零影响）。密匣覆写成
  `P["surface"]`，随本窗浅深切换。
  这个色散在窗口本体、自绘外壳、正文容器、底栏抓手，**以及那圈透明缩放热区**上，
  热区还各有 `_edge_enter` / `_edge_leave` 两次改色——漏一处就是一圈与周围不同色的
  **脏边**（透明、不报错、不闪），极难定位。`VaultPaletteChromeTests` 逐个热区读 `bg`
  比对，并走一次真实的 `<Enter>`→`<Leave>` 验证「还原分支没有写死旧色」。
- **顶栏的品牌色通过覆写基类的 `_rail_theme()` 实现**，不重写 `_build_rail`：
  rail 几何、拖动绑定、三个控制按钮的 `pack` 顺序全部复用基类，换色只动一个方法。
  控制按钮的**图形色与底色成对换**——红底上画深灰线等于按钮消失。
- **到期计算口径保留**：内部 `soon` 收 `1 ≤ 天 ≤ 90`，`matured` 收 `≤ 0`（含当天），两者互斥；90天内到期已不单独显示卡片。`pick_urgent`（主行显示哪一笔）用同一条划界。

**刻意不做存款保险额度线**（用户明确要求「不用设置50万上限」）：
`vault_tools` 的模块文档写明「刻意不提供任何额度相关计算」，
`tests/test_vault_tools.py::NoInsuranceLimitTests` 用 AST 扫**非文档字符串**的
字面量与数值常量把这条钉死——解释「为什么不做」的说明文字不会被误判成违规。

数据落在 **`vault_bank` / `vault_deposit` 两张独立表**，不复用 `clipboard` 表
（避免被清理策略、FTS 索引、列表页查询污染）。两表**不用外键级联**（与项目其余
部分一致，sqlite 默认 `foreign_keys` 是关的），删银行在 `BEGIN IMMEDIATE`
事务里先删存单再删银行。

**银行与存单写入链必须保留 `wait_window`**（`VaultWindow._add_bank` / `_add_deposit`）：
自定义对话框的构造函数只搭界面就返回，用户此刻还没输入，`dialog.result`
必然是 `None`。建完对话框必须 `self.win.wait_window(dialog.win)` 等它关闭，
**再**读 `result` 并校验写入令牌。少了等待，输入无法写进数据库，而且**界面上不报任何错**。

**新增银行表单**：约 360px 宽，居中模态，复用密匣当前浅深主题及存单表单的输入框、按钮和留白。
Enter 添加，Escape / 关闭 / 取消按钮均取消；名称去除首尾空白，空白名称显示行内错误并保留弹框。
隐藏时新增银行不读取银行、存单或统计；隐藏、锁屏或关闭窗口会取消弹框，失效写入令牌禁止写入。
`DepositWritePathTests` 用「构造期把对话框自动填好并提交」的真实模态往返
钉住这条，判据是**库里真的多了一行**。

**新增存单表单**：约 500px 宽，跟随密匣浅深主题，示例常驻；本金支持 `40万` 并显示标准金额。银行使用平面描边选择框；名称下方提供1年期、2年期、3年期、5年期存款快捷项，点击同步填入名称和12/24/36/60个月存期，不覆盖到期日。
存期可点选 3 / 6 / 12 / 24 / 36 月，也可自填；起存日默认今天，只有点击「计算到期日」
才按月份计算（目标月缺少对应日时取月末），不会因修改起存日或存期自动覆盖手填到期日。
起存日仅为计算辅助，不新增数据库字段。即时预览预计利息与本息；未填完不弹错误，提交错误
标记字段并保留输入。Enter 保存、ESC 取消、Tab 顺序切换；名称默认「定期存款」且可修改。
所属银行记住本窗口上次成功写入的选择，取消或写库失败不更新，不写系统设置或配置。

**排序**：`sort_index` 列已建好，增删时写入，渲染一律 `ORDER BY sort_index, id`。
**拖拽排序尚未实现**（本轮只做静态版），下一轮直接改这个列即可。

实现上有五个不显眼但必需的处理：

1. **`<Enter>` 延迟 180ms 再展开**（`HOVER_OPEN_DELAY`），不是收到事件就开。
   解锁后延迟到期还要**再校验一次指针确实仍在按钮矩形内**，否则指针已划走
   也会误开。
2. **解锁门的判断放在 `_hover_enter()`，不放在 `_bind_hover_menu` 的闭包里。**
   闭包拿不到，测试只能 eval Tk 绑定脚本——既脆弱，又**测不出这道门到底拦没
   拦住**（变异验证会显示「未捕获」）。抽成方法后可直接调用。
3. **收起判定要覆盖「三颗菜单按钮 + 弹窗」的整体，不能只看当前锚点那一个。**
   这条踩过一个**方向性 bug**：只算锚点时，打开*设置*的合并区是 `x[586,764]`，
   往左划到*截图*（`x[535,584]`）落在区外 → 轮询判定「已离开」→
   `_close_popup_menu()` 顺带取消了截图排队中的 180ms 展开任务，于是
   **从右往左划不弹**；打开*工具*时合并区 `x[484,660]` 恰好盖住截图，往右划
   就正常。用户实测报的就是这个单边现象，所以测试必须**逐个锚点 × 逐个目标
   按钮做全组合**，只测一个方向拦不住。
4. **收起判定还要把弹窗并进来**，鼠标从按钮往下划进弹窗必然先离开按钮，
   在 `<Leave>` 里收起等于弹窗永远点不到。弹窗定位在按钮下沿 `+4`，穿过这道缝
   时也不能误收起，所以 `_popup_hover_contains()` 把若干矩形并成一个外接矩形，
   再留 6/10px 容差。收起靠 `_poll_popup_hover` 轮询（和 `FlatMenu` 的
   `_check_outside_click` 同思路），不用事件——跨两个 Toplevel 的 `<Leave>`/
   `<Enter>` 序列既不可靠也不连续。
5. **切换到另一个按钮时必须先 `_close_popup_menu()`。** 否则划过
   「工具→截图→设置」时每个按钮都开一个 Toplevel，屏幕上留下**三个弹窗残影**
   （实测 176x102 / 148x141 / 178x155 叠在一起）。这是实测抓到的真实缺陷。

测试有个易踩的坑：`_hover_open` 会读**真实指针**做前置校验，而测试环境的
光标位置不受控。直接用 `SetCursorPos` 挪真实光标在**全量跑时会因顺序污染失败**
——前面的任务栏测试隐藏/最小化过窗口，按钮屏幕坐标随之失效（出现过单项通过、
全量 2 红）。正确做法是把 `winfo_pointerxy` **打桩**到按钮中心：被测逻辑
（校验、关旧、开新）全都照走，但不依赖光标与窗口可见性。

`_reset_hover_armed()` 会**同时取消排队中的 `after` 任务**，不只清标志——否则
面板离场 / 点了别处之后那笔延迟任务仍会到期执行，用户会看到「点了别处还是弹了」。
`tearDown` 里也要调它，`_close_popup_menu()` 只清轮询、不碰 `_hover_open_job`，
残留会串到下一个测试实例。

### 主面板的留白（顶栏 / 搜索胶囊 / 控制按钮三处耦合）

**「边框显宽」的真实成因是顶栏比例失衡，不是四周普遍宽。** 实测（当时的默认
窗口 1160×720，像素采样）原始留白是左 22 / 右 22 / 底 36 / **顶 48**。顶部之所以
特别突出，
是因为顶栏与内容区同为 `window_bg`（`#F2F2F7`）且**中间没有分隔线**——`x=窗口
中线` 一路扫下来 `y=0..48` 是一整段连续同色，用户看到的是**一块 48px 空白**，
而不是「30px 顶栏 + 10px 间隙」两段。

所以这里最有效的手段不是继续缩尺寸，而是**加一条 1px 发丝线**（`separator`
色）把同色块切开。当前值（方案 A，轻度收紧）：

| 项 | 原值 | 现值 |
|---|---|---|
| 顶栏高度 `_hdr_h` | 30 | **26** |
| 顶栏→内容间隙 | 10 | **6** |
| 内容左右内边距 | 14 | **12** |
| 底部内边距 | (0,6) | **(0,2)**（二次收紧，原为 (0,4)，详见下一节） |
| 顶栏发丝线 | 无 | **`separator` 1px** |

实测结果：顶部 **48 → 34**（含 1px 线，净空白 33）、左右 **22 → 20**、
底部 36 → 34。改这几处时有三个**必踩的耦合**：

1. **`_hdr_h` 与 `_search_h` 必须分开**。原先共用一个 `_sh_h`，同时喂给顶栏、
   `_search_wrap`、`_search_canvas` 和 `_layout_search` 的 `h = ...`。直接改小
   会把搜索胶囊一起压扁，占位图标随即贴边。
2. **窗口控制按钮的画布尺寸必须跟随顶栏**。`_make_control_button` 里原先写死
   `size = max(30, int(round(32 * dpi)))`，而按钮是 `pack(fill="y")` 进顶栏的；
   顶栏 26 时画布被裁到 26，但图标仍按 26 居中画在中心点，下半截直接缺失。
   现在画布直接取 `self._hdr_h`。
3. **`body_w = self._cw - 56` 是手写魔数**，与 `body_split.pack(padx=12)` 是两份
   独立写死的值，`_left_col_width` 里还有一份同样的公式作首帧兜底。改 padx
   必须同步改这两处减数，否则首帧左右栏宽度偏 4px，要等第一次 `<Configure>`
   才自我纠正（表现为打开瞬间右栏内容闪一下）。

`tests/test_panel_layout_compact.py` 用**运行时几何**钉住这三点（不是扫源码正则，
避免「注释里写了就算通过」）：搜索胶囊实际渲染高度独立于顶栏、按钮的**请求**
高度不超顶栏、图标不超画布、顶栏下确有 separator 色 1px 线、左右留白未回弹。
注意按钮那条必须查 `btn['height']`（请求值）而不是 `winfo_height()`——后者报的
是 `fill="y"` **裁剪后**的值，正好把缺陷掩盖掉（首次写测试时确实漏过，靠变异
验证才发现）。

### 底部状态行与详情栏上下两条固定条

两处都按同一个思路收紧：**先找出「隐形撑高」，再动数值**。

| 项 | 原值 | 现值 | 省 |
|---|---|---|---|
| 底部整块同色区（窗口底 − footer 顶） | 34 | **26** | 8 |
| └ footer 文字行 | 22 | **16** | 6 |
| 详情栏上条 `META_H` | 58 | **50** | 8 |
| 详情栏下条 `ACTION_H` | 42 | **38** | 4 |
| 动作栏下间距 | 6 | **4** | 2 |

**底部那 6px 是 Tk 的默认值偷走的。** `tk.Label` 默认 `bd=2`（上下各 2px 立体
边框）+ `pady=1`，8 号 YaHei 的 16px 文字行被撑到 22px。底纹与窗口同为
`window_bg`，肉眼看不出有边框，只觉得「下面这块空白有点厚」。显式写
`bd=0, pady=0` 就回到 16px，**字号一个字没动、提示文案原样保留**。同理
`_meta_title` / `_meta` 两个 Label 也一并去掉了默认边框。

**两条固定条的高度改成了类常量**：`DetailPane.META_H = 50`、`ACTION_H = 38`。
原先 `Frame(height=58)` / `Frame(height=42)` 是散在两处的字面量，而且都配了
`pack_propagate(False)`——高度不会跟随内容，内容少就空着，改起来还容易漏一处。
`META_H=50` 的依据是两行内容实测 35px（「预览」19 + 元信息 16），上下各留
7px；`ACTION_H=38` 的依据是按钮固定 30px，上下各留 4px（实测按钮 `y=4`、
底 `34`、五个按钮 y 完全一致，居中且不贴边）。

`tests/test_panel_footer_spacing.py`（10 项）守三类点：

1. **Label 不能带默认 `bd` / `pady`**——这条最容易在「重写这段布局」时被退回，
   因为新写的 `tk.Label(...)` 又不会自己带上 `bd=0`。
2. **固定条高度与内容需求自洽**——上下界同时卡：低于内容会截断，高出 16px
   以上算冗余留白（原 58 vs 内容 47 就是这种情况）。
3. **底部整块空白有上限**——footer 的 bg 与窗口同色，这几段在视觉上是
   **一整块**，`winfo_height()` 只能证明「控件多高」，证不出「用户看到多大一片」。

**变异验证踩到一个教训**：最初 `gap <= 12`、`block <= 30` 这类**阈值断言容忍了
2px 的回退**，把 footer `pady` 从 2 退回 4、`_actions` 下间距从 4 退回 6、
`meta_text` pady 从 4 退回 6，三个变异体全部漏过。改法是把阈值卡到精确值
（`gap <= 10`），并补一条 `test_packing_paddings_are_tight` **直接读
`pack_info()` 的实际间距**——间距是精确量，不该用「宽松一点也说得过去」的
方式去断言。补完后 11/11 全捕获。

### 左栏各层的水平对齐（卡片 / 搜索胶囊 / 分组标题）

**搜索胶囊是满铺的，卡片原来是内缩的——两者没对齐。** 实测（左栏宽 493）：

| 层 | 改前 | 改后 |
|---|---|---|
| 搜索胶囊 | `[0, 492]` | `[0, 492]` |
| chip 胶囊行 | `[0, …]` | 不变（只铺到内容宽度，本身不满宽） |
| 列表卡片 | `[14, 478]` | **`[0, 492]`** |

搜索胶囊走 `pack(fill="x")`，左右边界就是左栏的 0 / 492；卡片却按
`margin = 12` 内缩，再叠加圆角描边的 2px 抗锯齿，实测可见边界是 14 / 478
——列表比搜索框左右各窄一圈，读起来像「下面那列小一号」。

改法是新增 `_card_margin()` 作为**唯一来源**并返回 0。取 0 而不是「让搜索框也
内缩」（方案 B）的理由：卡片有圆角和描边，紧贴左栏边缘时圆角直接切在边界上
会像被裁掉；而搜索胶囊是 `radius=h//2` 的全圆头，贴边本来就是它的正常形态。
两者对「贴边」的容忍度不同，所以让卡片跟搜索框走，而不是反过来。

**改 margin 时必须同步的四处**（这是本次最容易漏的地方）：

1. `_refresh_cards` 传给 `_render_list` 的 `margin` — 绘制起点与卡片宽度
2. `_on_canvas_click` 的**收藏热区横向基准**
3. 分组标题的 x
4. `card_w = cw - 2 * margin` 的宽度计算

第 2 项原先是 `canvas_x >= 12 * dpi + favorite_zone`——那个 `12` 乘的是
**字面量而不是 margin 变量**，只是当时两者都等于 12 才碰巧对上。margin 改成 0
后若不跟着改，收藏热区整体偏右 12px，**点星标会落到空白处且不报任何错**。

分组标题原来写 `margin + 2`：margin=12 时是 14，看着和卡片图标（12）齐；margin
变 0 后就只剩 2，标题会悬到卡片外面。现在直接对到图标列 `margin + 12`，两者恒等。

`tests/test_panel_left_align.py`（9 项，变异验证 4/4 全捕获）。**对齐那条必须做
像素实测**——卡片是圆角描边位图，`winfo_width()` 报的是画布宽度，报不出实际
绘制出来的可见边界。另外两条守「单一来源」：扫源码断言没有硬编码的
`margin=int(round(12 * d))` 和 `12 * self._dpi + favorite_zone`，因为字面量写死时
**运行时一切正常**，只有改 margin 的那天才悄悄错位。

### 右缘滚动条通道：卡片与搜索胶囊都要让出

**用户实测报告：「剪贴板左侧列表项中滚动条压着列表项了」。** 这是上一条的连带
问题，`margin` 改成 0 之后才暴露。

滚动指示条不是独立控件——`_on_list_scroll` 把矩形**画在列表画布内部的右缘**
（`x1 = 画布宽 - 3`，宽 4px），不占布局、不挤压任何东西。改 margin 之前卡片右
边界是 478、画布 493，中间那 8px 空隙正好把指示条挡在外面；margin 改成 0 后卡片
铺到 483 附近，指示条 4px 就压在卡片右侧圆角上了。

**缩小容器没用**：容器变窄时画布也跟着变窄，指示条跟着挪，二者永远重叠。只能让
**卡片自己的右边界**退到通道左侧。新增 `_scrollbar_gutter()` = `SCROLLBAR_W`(4)
+ `SCROLLBAR_RIGHT_PAD`(3) + `SCROLLBAR_GAP`(3) = 10px（逻辑像素，乘 DPI）。

**搜索胶囊必须用同一个值**（这是最容易漏的地方）：它和卡片本来就是为「左右边界
一致」才对齐的，只给卡片让通道会让上面那行重新突出 10px，等于把刚修好的对齐问题
换个方向又犯一遍。

改后实测（左栏宽 493，DPI 1.0）：

| 项 | 值 |
|---|---|
| gutter | 10 |
| 卡片 x | `[0, 483]` |
| 搜索胶囊 x | `[0, 483]` |
| 指示条 x | `[486, 490]` |
| 卡片右边界 ↔ 指示条左边界 | 间隙 **3px** |
| 指示条右缘 ↔ 画布右缘 | 余量 3px |

**测试里的两个坑**：

1. **「不重叠」和「有间隙」是两回事**。首版断言写 `ind_x0 >= card_right`，
   `gutter` 少算那 3px 间隙时卡片右边界**恰好等于**指示条左边界，判等也算通过
   （实测漏过）。但视觉上贴着同样难看——卡片圆角描边有抗锯齿，紧贴会像是被切断。
   现在断言 `actual_gap >= SCROLLBAR_GAP`。
2. **不能只做像素实测**。锁屏 / RDP / 受保护桌面下 `ImageGrab.grab()` 直接
   `OSError: screen grab failed`（连全屏 `grab()` 都失败），该测试会红。所以补了
   一条基于**画布坐标**的 `test_cards_align_with_search_pill_by_canvas_bbox`
   ——卡片的 `bbox` 就是真实绘制范围，比 `winfo_width()` 精确，且不依赖屏幕。

**`test_diff_history_regressions` 的 ast 加载器需要跟着改**：它按白名单抽取
`HistoryPanel` 的方法重组出一个假类，`_render_list` 新依赖 `_scrollbar_gutter()`
后，白名单里没有就会 `AttributeError`。同时还得把 `SCROLLBAR_W` 等**类常量**一起
抽出来（只抽 `Assign`，不抽 `AnnAssign`——后者注解 `ClassVar[tuple]` 在 exec 类体时
会被求值，而那里没有导入 `ClassVar`，直接 `NameError`）。

### 滚动指示条的 y 坐标：必须偏移到当前视口

**用户报告：「滚动条为啥滚动的时候直接到最上面隐藏了，滚动条的滚动逻辑有问题」。**

根因是**两套坐标系混用**：

- `yview()` 返回的是**视口在整段内容里的比例**（如 `0.001–0.158`）
- Canvas 图元的坐标是**画布坐标**——随滚动一起移动的那种

原代码把 `first * h` 直接当画布 y 塞进 `create_rectangle`，图元就被钉死在滚动
区域的最顶端那一段。实测轨迹：

| 滚动偏移 `canvasy(0)` | 图元 y 坐标 | 视口范围 | 结果 |
|---|---|---|---|
| 6 | `[2, 110]` | 6 ~ 705 | 还在屏内（**所以初看以为正常**） |
| 144 | `[33, 142]` | 144 ~ 843 | 整条跑到视口上方 → **消失** |
| 420 | `[66, 175]` | 420 ~ 1119 | 同上 |

修法是加上当前滚动偏移：`off = canvas.canvasy(0)`，`y0 = off + first * h`。
这样图元被抬到「此刻视口所在的位置」，相对视口就固定不动了。

这个缺陷**只在滚动后暴露**，初始态完全正常——所以测试必须扫多个滚动位置，
只测初始态等于没测。

守卫 `tests/test_panel_scroll_indicator.py`（7 项）。三个要点：

1. **既要不飞出视口，又要跟着内容走**。只测前者，修成一条钉死不动的假滚动条
   也能通过；所以另有 `test_indicator_tracks_scroll_position` 断言顶端
   `≈ first * h` 且随滚动单调下移。
2. **源码级兜底**。几何测试依赖真实滚动，无图形环境会被 skip；另有一条纯源码
   检查断言 `_on_list_scroll` 里出现 `canvasy(0)` 且没有退回
   `y0 = max(2, first_x * h)`。
3. **z 序不变量**。`tag_raise` 那行删掉**测不出**（新建图元天然在最后），已在
   测试注释里如实记录；保留它是防御将来把创建挪到渲染之前。

### 滚动条：可鼠标拖拽，且贴到右边缘

原来的指示条只是指示——看得见、抓不住。现在支持**按住拖动**、**点轨道跳跃**，
并且右端几乎贴着左栏边框。

几何（逻辑像素，乘 DPI）：

| 常量 | 值 | 作用 |
|---|---|---|
| `SCROLLBAR_W` | 4 | 画出来的条宽 |
| `SCROLLBAR_RIGHT_PAD` | 1 | 条右端距画布右缘（原 3 → 1，贴边框） |
| `SCROLLBAR_GAP` | 2 | 条与内容的间隙 |
| `SCROLLBAR_HIT_W` | 12 | **可抓取热区宽**，比条宽得多 |

**`SCROLLBAR_HIT_W` 必须远大于 `SCROLLBAR_W`**：4px 的细条用鼠标几乎抓不中。
热区从画布最右缘往左量 12px，多出来的部分**盖在卡片右侧边缘上**——只参与按下
判定，不影响绘制，所以不需要为它让出 12px 的空白通道（那会把列表整体缩小一圈，
正是之前修掉的「比搜索框窄」的毛病）。

三个实现坑：

1. **`<Button-1>` 只能绑一次**。Tk 里对同一事件重复 `bind`（不带 `"+"`）是
   **覆盖**而不是叠加，所以列表选择与滚动条拖拽必须走同一个分派器
   `_on_scrollbar_or_click`：先问滚动条，不要才交回 `_on_canvas_click`。
2. **必须 `grab_set`**。`<B1-Motion>` 只在指针位于控件内时投递，拖快一点就滑出
   画布，拖动会突然断掉。抓住指针后无论它跑到哪都还归本控件。
3. **`grab_release` 必须配对**。忘了释放会让整个面板的鼠标事件被这个画布吞掉，
   表现为「点别处全无反应」。测试直接断言 `grab_current() is None`。

拖拽手感靠**记住抓取偏移**：按下时记下指针相对滑块顶端的距离，拖动全程保持它，
滑块就不会在指针底下突然跳一下（不记的话一按就位移，手感很差）。
点在滑块上 → 保持偏移；点在轨道空白 → 直接跳过去并把指针当滑块中心。

交互反馈：悬停时条加深并切换 `sb_v_double_arrow` 光标，提示这里能拖。

守卫 `tests/test_panel_scrollbar_drag.py`（11 项，变异 **7/7 全捕获**）。除几何与
拖拽行为，还包括两条源码级检查：`<Button-1>` 全局只出现一次绑定、`_on_scrollbar_release`
里必须有 `grab_release`——这两处一旦改错都是「不出异常、只是功能悄悄失效」。

### 窗口默认尺寸：1360×840，且必须按工作区兜底

默认窗口从 **1160×720 提到 1360×840**（逻辑像素，实际会乘 DPI）。在 1920×1080
的机器上占工作区从 60%×70% 提到 **70.8%×81.4%**，左右栏各宽约 76px，列表不必那么挤，
详情区读长文本也不用频繁滚动。实测该环境下窗口为 `1360×840 @(280,96)`，
左栏 493 / 详情 806，水平与垂直居中偏差都是 0。

`config.json` 可以覆盖，两个键都是**逻辑像素**（与默认值同单位，之后才乘 DPI）：

```json
{ "panel_width": 1500, "panel_height": 900 }
```

两个键**都可以不写**，缺失或留空即用默认值。取值规则：

| 输入 | 结果 | 原因 |
|---|---|---|
| 缺省 / `""` | 1360×840 | 没填就是没填 |
| `1200` | 1200×840 | 只覆盖宽，高保持默认 |
| `"1400"` / `1400.9` | 1400 | 字符串与浮点都吃，按整数处理 |
| `"abc"` / `null` / `[1400]` / `{"w":1400}` | 1360×840 | **非法值静默回落**，不抛错 |
| `0` / `100` | 880×520 | 抬到硬下限 `MIN_PANEL_W/H` |
| `99999` | 不超过默认值 2 倍 | 挡住手滑把窗口撑爆 |

**非法值必须静默回落而不是抛错**：配置文件是用户手改的，为一行拼错的值让剪贴板
打不开是本末倒置。硬下限存在的原因是**双栏布局会被压塌**——左栏 `LEFT_MIN=400`
加详情 `DETAIL_MIN=380`，再算上 `_left_col_width()` 里的 `-56` 内边距减数和分隔占的
21px，至少要 857 才不挤，所以下限取 `MIN_PANEL_W=880`。`test_hard_minimum_covers_two_column_layout`
把这四项加起来反向校验，任何一处调大而下限没跟着走都会红。

**最容易改回去的坑：高度必须按「工作区」而不是「整屏」兜底。** 整屏高含任务栏
（本机 1920×1080 的任务栏占 48px，工作区只有 1032）。早先 `apply_mode` 用的是
`h = min(self._ch, self.win.winfo_screenheight())`，默认高度一旦调大就会**把窗口底边
塞到任务栏底下**——1366×768 的机器上尤其明显（整屏 768 / 工作区约 720）。现在窗口
尺寸与居中位置统一由 `_window_size_limits()` 给出，它内部走 `_work_area()`
（`SystemParametersInfoW(SPI_GETWORKAREA)`），并在工作区报出 0 或负数时
（远程桌面 / 多屏未就绪）退回整屏，避免拿到 0 尺寸。

`tests/test_panel_window_size.py` 用 `mock` 替换 `_work_area()` 来**模拟小屏**，
所以在 1920×1080 的机器上也能验证 1366×768 的兜底路径，不依赖本机分辨率。
9 个变异体（高度退回整屏、去掉上下限、非法值抛错、apply_mode 退回整屏居中、
默认值改回 1160×720 等）逐一验证过，全部被捕获。

**注意 `_work_area()` 与 `_window_size_limits()` 的返回顺序不同**：
前者是 `(x, y, 宽, 高)`，后者是 `(宽, 高, x, y)`。写测试时直接把工作区元组
透传给 `_window_size_limits` 会得到「宽=0」——实测踩过，别省那一步转换。

**任务栏按钮的「点一下最小化、再点一下还原」需要额外的样式标志。** 无边框窗口是
纯 `WS_POPUP`，`WS_MINIMIZEBOX` / `WS_MAXIMIZEBOX` / `WS_SYSMENU` **全为 0**
（实测 `STYLE=0x96000008`），缺了它们点任务栏按钮只会把窗口提到前台。这三个是
**纯行为标志**，补上后 Windows 自己接管该交互，实测不会因此露出原生标题栏
（`WS_CAPTION` 仍为 `0x0`）。注意这些标志在 `overrideredirect` 翻转时会被冲掉——
这也是上面「不要翻转」的另一个理由。

**任务栏图标必须按尺寸分槽设置，`iconphoto` 与 `iconbitmap` 都不可靠。**
`iconphoto` 对无边框窗口完全无效（实测 `WM_GETICON` 三个槽位全返回 0）；
`iconbitmap(<ico>)` 能设上，但**不区分尺寸**——实测把 ico 里 32x32 那张塞进本该放
16x16 的 `ICON_SMALL` 槽位，三个槽位拿到同一个 HICON，`GetIconInfo` 读出来是
`(32, 32)`。任务栏按钮取 `ICON_SMALL` 绘制，尺寸对不上就画不出图标。

正确做法是 `LoadImageW` 按尺寸各加载一次，`WM_SETICON` 分别写进 `ICON_SMALL`(16px)
与 `ICON_BIG`(32px)——实测分别得到 `(16, 16)` 与 `(32, 32)`，`ICON_SMALL2` 由系统
自动跟随 SMALL。HICON 在进程内缓存，避免每次显示都新加载一个句柄造成泄漏。

图标由 `lumina/app_icon.py` 在运行时绘制（深色玻璃底 + 蓝紫光晕 + 剪贴板剪影 +
LUMINA 字样，与托盘图标同源），存成含 16/32/48/256 四种尺寸的 ico 后复用，因此
仓库里不需要提交任何二进制资源。

除图形界面外还带一组命令行子命令（`-c` 可指定配置文件）：

```powershell
.venv\Scripts\python.exe main.py list      # 列出最近记录
.venv\Scripts\python.exe main.py search "关键字"   # 全文检索
.venv\Scripts\python.exe main.py stats     # 数据库统计
```

其余子命令：`pin` / `unpin` / `tag` / `export` / `clean`。

# 打包命令

用 PyInstaller 打成单文件 Windows 程序。首次打包先安装打包期依赖（不在 `requirements.txt` 里）：

```powershell
py.exe -m pip install pyinstaller
```

**完整 exe 打包命令：**

```powershell
py.exe -m PyInstaller --clean --noconfirm --onefile --windowed --name "Lumina" `
    --icon "lumina-app.ico" `
    --version-file "version_info.txt" `
    --add-data "config.json;." `
    --add-data "data/schema.sql;data" `
    --hidden-import "tkinter" `
    --hidden-import "_tkinter" `
    --hidden-import "PIL" `
    --hidden-import "PIL.Image" `
    --hidden-import "pytesseract" `
    main.py
```

这条命令生成 `dist/Lumina.exe`。打包前请确认 `config.json` 是当前要发布的干净配置：`db_path` 使用相对路径 `data/lumina.db`，且不包含本机的密匣密钥信封。若仓库里还没有 `config.json`，先运行一次 `.venv\Scripts\python.exe main.py`，程序会按内置默认配置生成它。

日常发布也可以使用仓库自带的 `Lumina.spec`（规格里的数据文件使用 `config.json`）：

```powershell
py.exe -m PyInstaller --clean --noconfirm Lumina.spec
```

产物在 `dist/Lumina.exe`。`Lumina.spec` 里固化的东西：

| 项 | 作用 |
|---|---|
| `icon='lumina-app.ico'` | exe 在资源管理器/任务栏的图标 |
| `version='version_info.txt'` | 文件版本号（0.1.0），属性面板可见 |
| `datas=[('config.json','.'), ('data/schema.sql','data')]` | 只带当前配置与建表脚本 |
| `hiddenimports=[..., 'pytesseract']` | 截图提取文字用；该导入在函数内部，PyInstaller 需要显式声明 |

> **内嵌的 `config.json` 只作为初始模板，exe 根目录不会再生成 `config.json`；运行期副本放在 exe 同级的 `data` 目录。**
> 完整命令与 `Lumina.spec` 都通过 `--add-data "config.json;."` / `datas` 把当前配置作为初始模板打进 exe。
> 首次启动时，`settings.load_config()` 会从包内读取初始模板，
> 并把可写的运行期配置写到 **exe 同级的 `data\config.json`**；之后闹钟、面板尺寸、
> 密匣密钥信封等修改都保存在这里。因此打包前必须确认打入的配置是干净的发布模板
> （`db_path` 为相对路径 `data/lumina.db`，且不含本机的 `salt` / `wrapped_key`）。
>
> 打包版的相对 `db_path` 固定按 exe 所在目录解析，因此数据库仍落在 **exe 同级的 `data` 目录**：
> `Lumina.exe` 旁边的 `data/lumina.db`。打包后请把 exe 放在可写目录（不要放进 `Program Files`）。

其余与构建相关的说明：

- `--clean` / `--noconfirm`：清临时缓存、覆盖旧产物，免交互。
- `--windowed`（等价 `--noconsole`）与 `--onefile` 已经固化在 spec 的
  `EXE(...)` 里（`console=False`、单文件）。不要在命令行再传一遍——两处同时
  决定会互相矛盾，而以 spec 为准。
- PyInstaller 是**打包期依赖**，不在 `requirements.txt` 里。
- 首次打包前确认 `data/schema.sql` 存在（spec 会把它带进 `data/`）。

# 运行测试

单元测试集中在 `tests/` 目录，全部基于标准库 `unittest`（不依赖 pytest）。

测试本身不装第三方包，但会被测代码在导入时就要 `PIL` / `mss`，而这两个依赖只装在
项目 `.venv` 里。**务必用虚拟环境的解释器跑，直接用系统 `python` 会 `ModuleNotFoundError`**：

```powershell
.venv\Scripts\python.exe -m unittest discover
```

在项目根目录执行（下方命令中的 `python` 均指 `.venv\Scripts\python.exe`）：

```bash
python -m unittest discover
```

也可显式指定起始目录与顶层目录：

```bash
python -m unittest discover -s tests -t .
```

或单独运行某个测试模块（包路径形式，需带 `tests.` 前缀）：

```bash
python -m unittest tests.test_storage_regressions
```

说明：

- `tests/__init__.py` 不可删除。`unittest discover` 只递归进入包含 `__init__.py`
  的子目录，移除后整个测试集会被静默跳过。
- 测试文件中通过 `Path(__file__).resolve().parent.parent` 定位项目根，新增测试
  文件时请沿用该写法。
- 当前用例数：1250 项。其中少数 UI 用例依赖「真实前台窗口」和「可写的临时目录」，
  在无头/远程/受限沙箱里会跳过或报环境错误，而不是代码问题；`main.py doctor`
  能区分这两类情况。

# Lumina Clipboard Manager - Database Documentation

## Overview

Lumina uses a single SQLite database (`data/lumina.db`) to store clipboard history items. The database is created automatically on first run and is located at the path specified in `settings.py` (`data/lumina.db` by default).

## Schema

### `clipboard` table

This is the only user-defined table in the database. It stores all clipboard entries (text and images).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | INTEGER | PRIMARY KEY, AUTOINCREMENT | Unique identifier for each entry |
| `kind` | TEXT | NOT NULL, CHECK(kind IN ('text','image')) | Type of content: 'text' or 'image' |
| `content` | TEXT | | Text content (for text entries) |
| `data` | BLOB | | Image or file binary data; NULL for disk-archived files |
| `file_path` | TEXT | DEFAULT '' | Relative path inside the database's `file_store` directory |
| `file_status` | TEXT | NOT NULL, DEFAULT 'none' | File archive state: `none`, `pending`, `ready`, or `failed` |
| `hash` | TEXT | NOT NULL | SHA256 hash of content/image, used for deduplication |
| `source` | TEXT | DEFAULT '' | Source filename or path where the clip was captured |
| `created_at` | TEXT | NOT NULL, DEFAULT `(datetime('now','localtime'))` | Creation timestamp |
| `pinned` | INTEGER | NOT NULL, DEFAULT 0 | Whether the entry is pinned (1) or not (0) |
| `tags` | TEXT | NOT NULL, DEFAULT '' | Comma-separated user tags for filtering |
| `category` | TEXT | NOT NULL, CHECK(non-empty) | Classification: `text`, `code`, `link`, `image`, or `file` |

### Current-format initialization

`init_schema()` initializes the current schema from `data/schema.sql`. There are no legacy column migrations, constraint migrations, or historical category backfills. Existing databases must already use the current schema; incompatible older databases are not automatically upgraded or cleared.

### FTS5 Full-Text Search tables

When search is available, SQLite FTS5 creates these internal tables automatically:

- `clipboard_fts` — Virtual FTS5 table with columns `content, tags, source`
- `clipboard_fts_data`, `clipboard_fts_idx`, `clipboard_fts_docsize`, `clipboard_fts_config` — Internal FTS index structures

These are **implementation details** managed by SQLite; users should not interact with them directly. They enable fast full-text search across clip content, tags, and source. If FTS initialization fails (uncommon), the app falls back to LIKE-based search.

### 数据库表

下表列出了数据库中全部 7 张表（含系统表和 FTS5 内部表），按表的使用角色分类：

| 表名 | 类别 | 主要用途 | 关键列 |
|------|------|----------|--------|
| `clipboard` | **业务表** | 存储所有剪贴记录（文本/图片），每条记录一行 | `id`, `kind`, `content`, `data`, `file_path`, `file_status`, `hash`, `source`, `created_at`, `pinned`, `tags`, `category` |
| `sqlite_sequence` | **系统表** | `AUTOINCREMENT` 计数器，记录 `clipboard.id` 的序列 | `name`, `seq`（内部使用，用户无需关注） |
| `clipboard_fts` | **FTS5 虚表** | 全文搜索索引表，全文检索的基础 | `content`, `tags`, `source`, `rowid`（映射到 `clipboard.id`） |
| `clipboard_fts_data` | **FTS5 内部** | 存储 FTS5 的文档数据、标记及位置信息 | 内部字段，由 SQLite 管理 |
| `clipboard_fts_idx` | **FTS5 内部** | FTS5 的倒排索引，加速文本匹配查询 | 内部字段，由 SQLite 管理 |
| `clipboard_fts_docsize` | **FTS5 内部** | 缓存每篇文档的大小，用于排名排序 | 内部字段，由 SQLite 管理 |
| `clipboard_fts_config` | **FTS5 内部** | 存储 FTS5 的分词器配置（tokenize 设置等） | 内部字段，由 SQLite 管理 |
| `vault_bank` | **业务表** | 密匣：银行主行 | `id`, `name`, `sort_index`, `created_at` |
| `vault_deposit` | **业务表** | 密匣：存单子行，`bank_id` 指向 `vault_bank.id` | `id`, `bank_id`, `name`, `principal`, `rate`, `months`, `end_date`, `sort_index`, `created_at` |

**说明**：

- `vault_bank` / `vault_deposit` 是**密匣专用的两张独立表**，与剪贴历史完全隔离——
  不复用 `clipboard`（否则会被保留策略清理、被 FTS 索引、被列表页查询扫到），
  也**不建外键约束**（本项目其余部分一律不用外键，sqlite 的 `foreign_keys` 默认就是关的）；
  删银行时在 `BEGIN IMMEDIATE` 事务里先删存单再删银行。
  索引 `idx_vault_deposit_bank` / `idx_vault_deposit_end` 分别服务分组与到期排序。
- 仅有 **`clipboard`** 与 **`vault_*`** 是应用程序直接读写的业务表；密匣的两张表
  只在用户主动打开密匣窗口时读写，不参与剪贴历史的任何流程。
- `sqlite_sequence` 是 SQLite 自动创建的系统表，用于支持 `AUTOINCREMENT`，通常不需要手动查询。
- `clipboard_fts` 及其内部表是全文搜索功能的组件。如果搜索可用（取决于 FTS5 编译情况），它们会在 `init_schema()` 中自动创建；否则应用会退回到 LIKE 方式模糊查询。
- 当前表和索引集中定义在 `data/schema.sql`，由 `init_schema()` 加载；不再支持旧表结构自动迁移。

## Data Operations

### Adding clips

- `add_text(text, source)` — Stores text content with automatic classification
- `add_image(png, source)` — Stores raw PNG image data
- `add_file_pending(path, source)` — Records one file's metadata for asynchronous archiving
- `complete_file(clip_id, data)` — Stores file data in `data` or an independent disk archive
- `complete_file_from_path(clip_id, path, max_bytes=0)` — Archives directly from a path; files larger than 10 MiB are streamed into the on-disk store without loading the whole file into memory
- `fail_file(clip_id, error)` — Marks a failed file archive

### Querying

- `list_recent(n=20)` — Returns newest clips ordered by creation time
- `search(query, n=20)` / `count(query)` — Share one FTS/LIKE query plan; short queries and `%` / `_` are matched literally
- `get(clip_id)` — Retrieve a specific clip by ID
- `get_text(clip_id)` — Lightweight read without the image BLOB

### Maintenance

- `cleanup(retention_days, max_rows)` — Deletes old/unpinned clips, then reclaims free pages with `incremental_vacuum` on fresh databases (`auto_vacuum=INCREMENTAL`)
- `set_pinned(clip_id, pinned)` — Toggle pin status
- `set_tags(clip_id, tags)` — Update tags for a clip
- `delete(clip_id)` — Remove a clip permanently

The background monitor owns a Windows named mutex (`Local\Lumina-ClipboardMonitor`). A second launch logs that Lumina is already running and exits instead of registering a duplicate clipboard listener.

## Current Format Only

Lumina is maintained as a new project. Legacy database fields (`image`, `file_data`, etc.), old file-list APIs, old annotation tuples missing style fields, and automatic discovery of historical configuration/database locations are not supported.

Removing compatibility code does not delete existing databases, configurations, or archives. To start fresh, explicitly configure a new database path; do not point the application at an incompatible old database.

## Path Configuration

Database path is configured by `db_path` in the active configuration and resolved by `lumina/settings.py`:

```json
{
    "db_path": "data/lumina.db"
}
```

For source runs, relative `db_path` values are resolved against the project `config.json` directory. For packaged runs, they are resolved against the exe directory (so the default `data/lumina.db` becomes `<exe directory>/data/lumina.db`). Lumina does not search other historical database locations.

In source runs, the default configuration is the project's `config.json`. In packaged runs, `config.json` stays embedded inside the exe as the initial defaults; mutable settings are written to `<exe directory>/data/config.json`, so no `config.json` is created at the exe root. With the template's relative `db_path`, the database is created at `<exe directory>/data/lumina.db`; the exe directory must be writable for the database and its `file_store`.

Screenshot annotations use only these complete tuples:

```python
("rect", start, end, width, color)  # also oval / arrow
("brush", points, width, color)
("mosaic", points, radius)
("text", position, text, font_size, color)
```

Missing or extra style fields are not interpreted as older formats.
