# XBench

XRD / XAS / PDF / 电化学（Electrochemistry）/ 连续波 EPR（cw-EPR）/ OriginPro 统一科学数据平台。

**当前状态：总入口 + 三个原有工具 + 一个 XBench 预览工作台。**

三张技术卡片**直接启动你原有的三个程序** —— 功能与原先完全一致，因为它们就是原先那三个。
这样 23,000 行成熟功能（LCF、小波、INP 解析、多相 HKL、事务保存、像素校验）一行都不用重写。

**它们跑在 XBench 自己那个 3.12 环境上**，不是各自去找机器上的 Conda 或 PATH Python。
旧工具的 `.bat` 各自硬编码了不同机器的环境（TOPAS 那个写死 `C:\Users\<name>\.conda\envs\topas_gui`），
换台电脑就报 “No working Python 3.10+ was found”。改用同一个自动创建的环境后，
每台机器只需要装一次，OneDrive 同步到哪台都能跑。

第四张卡片打开 XBench 预览工作台 —— 做三个旧工具都做不到的事：**一次扫描认全三种技术，
用同一套调色板和线宽出图**。不需要 OriginPro。

## 产品边界（不要越线）

XBench **不重新实现** Athena / Artemis / TOPAS / PDFgui 的科学计算。
它接管这些软件**之后、论文之前**的全部工作：发现、解析、汇总、绘图、报告、追溯。

一旦有人提议"我们自己写个 EXAFS 拟合引擎"，项目就死了。

## 启动 GUI（Windows）

双击 **`运行XBench.cmd`**。首次运行会自动建 `.venv`（Python 3.12）并装依赖，之后直接启动。

需要 OriginPro 导出时，再双击 **`安装OriginPro支持.cmd`** —— 单独一步，是为了让没有 Origin
授权的机器不被安装失败卡住。**没有 Origin 时，扫描、预览、PNG 导出全部照常工作。**

### 总入口

| 卡片 | 点了会怎样 |
|---|---|
| XAS 工作台 | 启动 **XAFS-Plotter**（原程序，独立进程） |
| XRD / TOPAS 工作台 | 启动 **TOPAS Lab Console**（原程序，独立进程） |
| PDF / 全散射工作台 | 启动 **Origin 全散射绘图**（原程序，独立进程） |
| XBench 预览工作台 | 打开新窗口：跨技术扫描 · 统一风格预览 · PNG 批量导出 |

路径自动探测（优先找 `.py` 入口，其次 `.bat`/`.cmd`），探测失败时命令框可手填。
卡片会检查这个环境里有没有该工具需要的库；缺了就显示「缺少依赖：customtkinter」
并给出**安装依赖**按钮，装完自动重新检测。`originpro` 算可选 ——
没有 Origin 授权的机器照样能用扫描与绘图。

启动的进程独立于 XBench，关掉 XBench 不会打断正在跑的精修。

### XBench 预览工作台里的三步

| 步骤 | 做什么 | 要不要 Origin |
|---|---|---|
| ① 扫描数据 | 选目录 → 样品树、技术、Q_max、相、问题清单；可编辑样品身份映射 | 否 |
| ② 预览曲线 | 选样品与数据类型 → 出版风格的图；可切 publication / presentation，可手动设 x 范围 | 否 |
| ③ 导出 | PNG 批量导出；检测 OriginPro 并报告真实结果 | PNG 否 |

扫描只跑一次。「只看」下拉可以在全部 / XAS / 衍射 / 全散射之间切换视角，
**不会重新扫描目录**，只是换一个切片看同一份结果。被过滤掉的文件不会凭空消失 ——
活动记录里会写「另有 N 个文件不在当前筛选范围内」。

从源码启动：

```powershell
uv venv --python 3.12
uv pip install -e ".[gui,plot,dev]"
python -m xbench_app
```

## 命令行

扫描一个数据目录，看 XBench 识别到什么：

```powershell
python -m xbench_core "D:\data\Group GJJ"
python -m xbench_core "D:\data\Group GJJ" --inspect      # 逐文件读取并检查
python -m xbench_core "D:\data" --identity samples.txt   # 应用样品身份映射
```

`--inspect` 的真实输出：

```
扫描根目录：Group GJJ
识别 11 个数据文件，2 个样品，1 个未识别文件
  FePtO-260  [XRD/TotalScattering]  9 个文件：xye、fq、gr、iq、lorch.gr、sq、fgr  Qmax=30, 20, 15  ⚠ mixed_techniques
  Li100      [XRD]                  2 个文件：hkl、xy  相=Li2MnO3

逐文件检查：
  ✓ FePtO-260-qmax15.gr   20001 行 × 2 列  [r, gr]
      Qmax=15 → Δr=π/Qmax=0.209 Å，截断振荡周期 2π/Qmax=0.419 Å
  ✓ FePtO-260-qmax20_x-ray_pdf_fit.fgr  1901 行 × 4 列  [r, Gcalc, Gobs, Gdiff]
      Qmax=20 → Δr=π/Qmax=0.157 Å，截断振荡周期 2π/Qmax=0.314 Å
      差值约定=calc_minus_obs，显示偏移=-7.9645
```

## 模块

| 模块 | 职责 | 取代 |
|---|---|---|
| `units` | 2θ ↔ d ↔ Q ↔ E ↔ k 换算，λ 永远显式 | 三处散落的换算 |
| `quantity` | `Value(value, esd, unit, fixed)`，TOPAS 与晶体学两种记法 | 三套工具都在解析后丢掉 esd |
| `kinds` | **开放的**数据类型注册表：扩展名/文件名/内容嗅探 → 轴标签、列契约、参考线 | `_kind_for` / `detect_axis_kind` / 九类文件角色 |
| `builtin_kinds` | XAS / XRD / 全散射三种技术，按插件的方式注册 | 原先写死在 `kinds` 里的枚举 |
| `plugins` | 加载 `xbench.plugins` 入口点；坏插件只报告、不阻止启动 | 无（新增） |
| `naming` | 样品名、Q_max、Lorch、TOPAS 的 样品/辐射/相 三段名 | Origin-draw 映射表 + TOPAS `extract_sample` |
| `readers` | 统一数值表读取；`.fgr` 差值符号约定的**实测**判定 | `read_table` / `_load_numeric` / `read_dataset` |
| `provenance` | 源文件 + mtime + sha256 + 生成参数 | 无（新增） |
| `models` | Project → Sample → Measurement → Dataset + Derivation | `SampleResult` / `RefinementCandidate` / `Dataset` |
| `discovery` | 递归扫描 → 样品分组 + 问题清单 | `topas_folder_discovery` 的状态机，推广到全技术 |

### `xbench_plot` —— 预览

`figures` 用 `StyleProfile` 画 matplotlib 图；`fonts` 挑一个装了的中文字体放到字体栈最前，
否则中文轴标题会变成方框。密集符号自动抽稀到约 180 个点，r 轴自动裁到信号衰减处（界面可关）。

### `xbench_app` —— 外壳

`launcher`（总入口：三张启动卡 + 一张 XBench 卡）、`external`（探测并启动旧工具）、
`technique_window`（XBench 工作台，`WorkbenchSpec` 决定技术范围）、
`theme`（Lab Console 色板与 QSS）、`jobs`（单线程后台作业，界面永不冻结）、
`panes/`（扫描 / 预览 / 导出）。

启动旧工具时，**探测到的命令按参数列表原样传递，不经过"显示成字符串再切回来"这一步** ——
Windows 路径里的反斜杠经不起这种往返，那正是 `Windows 找不到 '\' 文件` 的成因。
只有用户手动编辑过的命令才交给 shell 自己去处理引号。

三个工具的依赖装在同一个 venv 里不冲突：PyQt6 与 PySide6 只是并存的库，
永远不会在同一个进程里被 import —— 旧工具是子进程。

**这是唯一允许 import GUI 框架的包** —— 其余四个包一旦 import PySide6，CI 的 import 契约就会失败。

### `xbench_origin` —— 平台的心脏

四份 Origin 实现（约 2,070 行）收敛到这里。

| 模块 | 职责 |
|---|---|
| `style` | **唯一样式来源**：调色板、线宽、字号、参考线；同时驱动 matplotlib 预览与 Origin 输出 |
| `session` | 单个 Origin 应用的所有权 + 事务性保存（`.partial-<job>.opju` → 校验 → 原子改名） |
| `service` | 单线程单会话的作业队列；第二个服务直接拒绝，因为 Origin COM 是单实例 |
| `verify` | 保存 → 关闭 → 重开 → 重新导出 → 无容差逐像素比对 |

```python
from xbench_origin import OriginService, PUBLICATION, Role

with OriginService() as service:            # 全进程唯一会话
    service.run_sync(lambda s: s.new_project())

PUBLICATION.line_for(Role.OBSERVED)         # 空心圈 #1F5A94
PUBLICATION.line_for(Role.SERIES, index=2)  # 第 3 个样品的调色板颜色
PUBLICATION.axis_labels(DataKind.GR)        # ('r (Å)', 'G(r) (Å⁻²)')
```

同一个 `LineStyle` 既能 `.matplotlib_kwargs()` 喂给预览，也由 Origin 后端消费 ——
"预览和最终图长得一样"因此是设计，不是巧合。

## 新增一种技术（插件）

XPS、UV-vis、IR、NMR、EPR 等新技术**不需要改 `xbench_core`**。写一个包，在它的
`pyproject.toml` 里声明入口点，再提供一个 `register()`：

```toml
[project.entry-points."xbench.plugins"]
uvvis = "xbench_uvvis:register"
```

```python
from xbench_core import register_axis, register_kind, register_sniffer, register_technique

def register() -> None:
    register_axis("wavelength_nm", "λ", "nm")
    uvvis = register_technique("UVVIS", "UV-vis")
    kind = register_kind(
        name="UVVIS_ABS", value="uvvis.abs", technique=uvvis,
        x_axis="wavelength_nm", y_label="Absorbance", min_columns=2,
        suffixes=(".uvabs",),
    )
    # .csv / .txt 这类通用扩展名靠内容判断；只有注册了嗅探器的扩展名才会被打开读取
    register_sniffer(kind, (".csv",), lambda path, head: 0.9 if "wavelength" in head.lower() else 0.0)
```

装好后，扫描、读取、预览出图都会自动认识它；`x_reversed=True` 让 ppm、结合能、波数轴从高到低画。
同一扩展名不能被两个类型认领，已有的轴不能被改写 —— 冲突会在注册时直接报错。
完整示例见 `tests/test_plugins.py`。XAS / XRD / 全散射本身就是这样注册的（`builtin_kinds.py`）。

已知限制：Origin 导出目前还不处理 `x_reversed`，反向轴只在 matplotlib 预览中生效。

### 已内置的一方技术插件（`xbench.plugins`）

| 插件包 | 支持技术与格式 | 可回放 `Signal` 步骤与核心能力 |
|---|---|---|
| `xbench_echem` | CHI760E 等电化学工作站 CV / LSV / CP（目录或 `.zip` 扫描、`.bin` 配对与确定性 QC 标签） | `echem_to_rhe`（能斯特 RHE 电位换算）、`echem_ir_compensate`（欧姆 $iR$ 补偿）、`echem_current_density`（电极面积归一化）、CV 自动转向分段与 LSV 零外推插值 |
| `xbench_epr` | Bruker BES3T 1D/2D 连续波 EPR（`.DTA`/`.DSC`/`.YGF`）与 Xepr ASCII 导出 | `epr_prep`（无信号区基线 + 平坦区 $\sigma$ 估计 + 裁剪归一化）、`epr_double_integral`（双积分自旋定量）、`epr_field_to_g`（磁场转反向 $g$ 轴）、纯 `numpy` 刚性极限 $S=1/2$ 粉末谱模拟（含天然丰度 $^{63}\text{Cu}/^{65}\text{Cu}$）与非负多物种组分拟合 |

## Signal 与处理配方（recipe）

`Signal` 是 N 维数据：带名字和单位的坐标轴、σ、掩膜、元数据和**处理历史**。
一维 `Signal` 与原来的 `Dataset` 可无损互转，所以现有读取、出图、导出都不受影响；
二维 NMR、operando 时间序列（`Signal.stack`）则第一次有了容器。

每个处理步骤都有名字和版本，执行时写进历史；任何结果都能反推出生成它的配方，并在原始文件上重放：

```python
from xbench_core import Recipe, apply_step, load_signal

s = load_signal("S1-qmax20.gr")
s = apply_step(s, "crop", start=1.0, stop=20.0)
s = apply_step(s, "mask_range", start=7.0, stop=7.5)     # 去掉毛刺，不删数据
s = apply_step(s, "normalize", method="area")

recipe = Recipe.from_history(s)       # 这条曲线是怎么来的
recipe.save("S1_gr.json")             # 或 .yaml（需要 PyYAML）
Recipe.load("S1_gr.json").run_file("S2-qmax20.gr")      # 同样的处理用到另一个样品
```

内置通用步骤：`crop`、`mask_range`、`normalize`、`scale`、`offset`、`derivative`、`interpolate`、`average`。
插件用 `register_step` 以同样方式添加自己的步骤（如 XPS 的 Shirley 背景）。
σ 能传递时就传递；不能传递时（如求导）会写进该步的历史注释，而不是悄悄丢掉。
步骤版本变了的配方默认拒绝重放 —— 结果会不同，宁可报错也不给一条看起来对的错曲线。

`xbench_core.nexus.save_nexus()` / `load_nexus()` 把 `Signal` 存成标准 NeXus/HDF5（`NXentry`/`NXdata`），
NeXpy、silx、h5web 都能直接打开；处理历史一并存入，文件本身就带着配方。需要 `h5py`
（`pip install h5py` 或 `xbench[nexus]`）—— 只在真正存取 NeXus 时才导入，没装也不影响启动。

## 三条设计规则

1. **`sample_id` 是唯一锚点。** 三个技术的命名习惯不同，必须有一层用户可编辑的身份表把它们绑到同一个样品 —— 这是跨技术关联的前提。
2. **不确定度是一等公民。** TOPAS 的 esd、Artemis 的 error bar、PDFgui 的 uncertainty 全部进 `(value, esd, unit, fixed)` 四元组，一路带到误差棒。
3. **不静默丢数据。** 行数不齐 → 报错并指出行号，不跳过。差值符号约定 → 实测，不假设。
   缺 Q_max → 标记问题，不猜。数据中途出现非数值行、或含 NaN/Inf → 读到哪里报到哪里
   （`NumericTable.warnings`），不假装读完了整个文件。
4. **样品名里的小数点属于化学式。** `Li1.2Ni0.8O2.nor` 的样品是 `Li1.2Ni0.8O2`，不是 `Li1` ——
   只剥一层已注册的数据后缀，否则不同组成会被静默合并成同一个样品。

## 领域约束（重构时不得破坏）

- `.chik3` 已是 k³ 加权 —— 追加 k-weight 默认 0
- `.fgr` 恰好四列 `r Gcalc Gobs Gdiff`；**符号约定逐文件实测**（见下）
- Q_max 是一等元数据，G(r) 图上必须标实空间分辨率 `Δr = π/Q_max`
  （`2π/Q_max` 是**截断振荡的周期**，不是分辨率 —— 两者差一倍，旧版把名字用反了，
  见 `units.pdf_real_space_resolution` / `units.pdf_termination_ripple_period`）
- Lorch 修正开关必须显示在图例，不能只留在文件后缀里
- 本软件**只生成和检视文件，绝不启动 TOPAS 进程**（继承自 TOPAS `DESIGN.md`）

### 一条实测发现

课题组自己的 `FePtO-260-qmax20_x-ray_pdf_fit.fgr` 里，差值列是 **`Gcalc − Gobs` + 常数偏移**，
不是通常以为的 `Gobs − Gcalc`。用错符号会把残差曲线沿偏移线镜像 —— 看起来完全合理，但是错的。
所以 `fgr_difference_convention()` 逐文件测量该约定，测不出常数偏移时返回 `UNKNOWN` 而不是猜一个。

## 开发

```powershell
python -m pytest              # 329 项，含 GUI 端到端与真实数据验收
ruff check src tests
lint-imports                  # 5 条契约，含 app > plot > origin > core 的单向分层
```

GUI 测试用 Qt 的 offscreen 平台跑，无需显示器：

```powershell
$env:QT_QPA_PLATFORM="offscreen"; python -m pytest tests/test_app_gui.py
```

真实数据验收用 `XBENCH_REAL_DATA` 指向一份数据副本：

```powershell
$env:XBENCH_REAL_DATA="D:\data\Group GJJ"; python -m pytest tests/test_real_data.py
```

`lint-imports` 的两条契约是这个架构的地基：`xbench_core` 一旦 import `PySide6` 或 `originpro`，
GUI 就不再可替换、逻辑就不再可脚本化。CI 让它 fail。

## Origin 相关的三条硬规则

1. **绝不关闭不是自己开的 Origin。** `OriginSession` 追踪所有权；检测不到时用
   `adopt_existing=True` 强制"永不退出"（真实 originpro 在新进程里无法区分
   "附着到已打开的 Origin"和"自己启动了 Origin"，这条限制写在 docstring 里）。
2. **绝不覆盖已有工程。** 目标存在就自动编号 `_1`、`_2`；任务崩溃时临时文件被清掉，
   上周那份好工程原封不动。
3. **Origin 说成功不算数，文件存在且非空才算。** Origin 会在没写出任何东西的情况下
   返回成功。

## 分工：什么在哪里做

| 要做的事 | 在哪里 |
|---|---|
| LCF、小波变换、Word 报告 | XAFS-Plotter（原程序） |
| INP 解析、多相 HKL、批量精修、Excel 报告 | TOPAS Lab Console（原程序） |
| 七类全散射数据、Origin 工程、事务保存、逐像素校验 | Origin 全散射绘图（原程序） |
| 跨技术扫描、统一风格预览、PNG 批量导出 | XBench 预览工作台 |

XBench 工作台里的「导出 Origin 工程」**已接通（P3.5）** —— `pdf_project` /
`xrd_project` / `xas_project` / `composite_project` 经 `OriginService` 建 worksheet 与
graph；可选「保存后重开工程并逐像素校验」。XRD 导出时会把同一样品的
`hklm_d_Th2_Ip` 反射表画成 HKL tick 行。

**跨技术关联视图**（同一样品的 EXAFS 配位数 ↔ Rietveld 晶胞参数 ↔ PDF 峰面积，
画在同一根时间轴上）还没有 —— 这是整合最终的价值所在。

## 下一步（按 UNIFIED_SUITE_PLAN.md）

- **P3.5** ~~把三套建图逻辑接到 `OriginService` 上，打通 Origin 工程导出~~ —— 已完成（含像素校验开关、XRD HKL tick、组合导出）
- **P5** ~~TOPAS 模块 PyQt6 → PySide6~~ —— 改用跨进程启动后不再需要，省下约 6 周
- **P6** `xbench_correlate`：跨技术关联视图 —— 整合唯一无法被"打开三个软件"替代的能力
