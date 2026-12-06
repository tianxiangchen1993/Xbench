# XBench 代码审阅报告 —— v0.6.0 → v0.7.2

> 2026-08-24 · 对 `XRD+XAS+PDF/xbench/` 全部 8,200 行做逐模块审阅
> 结果：修掉 **21 项缺陷**，测试 **345 → 393 项**，ruff 与 5 条 import 契约全绿
>
> ⚠️ 本文是 P4.5 与 P4.6 的进度记录。`UNIFIED_SUITE_PLAN.md` 的「执行进度」表还停在 v0.3.0，
> 以本文为准。

---

## 当前状态一览

| 阶段 | 状态 | 版本 |
|---|---|---|
| P0 止血（备份 / git 抢救 / TOPAS 裁决） | ✅ 完成（P0-2 版本控制按你的决定推迟） | — |
| P2 `xbench_core` | ✅ | v0.1.0 |
| P3 `xbench_origin` | ✅ | v0.2.0 |
| P3.5 Origin 建图逻辑接入 | ⏸ **未做** —— 按钮现已禁用并写明原因 | — |
| P4 统一 GUI | ✅ | v0.3.0 |
| P4.5 三张卡片直启旧工具 + 统一 Python 环境 | ✅ | v0.6.0 |
| **P4.6 全面审阅与修复** | ✅ | **v0.7.0** |
| P4.7 实机试用暴露的两个启动缺陷 | ✅ | **v0.7.2** |
| P6 跨技术关联视图 | ⏸ 未开始 —— 整合的核心科学价值所在 | — |

---

## 这次审阅查出的 19 项缺陷

它们的共同点是**都不报错**。没有一个会崩，每一个都返回看起来完全合理的答案 —— 这正是这个平台
存在的理由（「一张看起来对、其实不对的图」）所要防的那一类。

### A. 科学正确性（6 项）

**A1 — 样品名里的小数点被当成扩展名剥掉。**（最严重）
`_bare_stem` 循环剥后缀直到剥不动为止，于是：

| 文件名 | 旧结果 | 现在 |
|---|---|---|
| `Li1.2Ni0.8O2.nor` | `Li1` | `Li1.2Ni0.8O2` |
| `Na0.44MnO2_fresh.chik3` | `Na0` | `Na0.44MnO2_fresh` |
| `Li1.2Mn0.6Ni0.2O2-qmax20.gr` | `Li1` | `Li1.2Mn0.6Ni0.2O2` |

后果不是名字难看，是**静默合并**：`Li1.2Mn0.6Ni0.2O2` 与 `Li1.5Mn0.5O2` 都塌成 `Li1`，
被归为同一个样品，然后报告成「一个样品，多种技术测过」—— 正好毁掉跨技术关联的前提，
而且毫无症状。现在只剥一层**已注册**的数据后缀（`.lorch.gr` 这类复合后缀仍正确处理），
未注册的扩展名只有以字母开头才算扩展名。

**A2 — 中子被标成 X 射线。**
`parse_topas_name` 已经从 `Li130_ND_NCM111_hklm_d_Th2_Ip.txt` 里认出 `method="ND"`，
`FoundFile.method` 也存下了，但 `FoundFile.technique` 只问类型注册表 —— 而三种衍射类型都
硬写 `Technique.XRD`。结果：XRD/ND 筛选里中子那一半是死代码，中子图带着 X 射线的身份
（以及相应的波长，如果有人问的话）进入绘图。

**A3 — esd ≥ 100 时 `Value.format()` 抛异常。**
`Value(1520.3, 150.0).format()`（一个晶胞体积 `1520(150) Å³`）会把格式化精度算成 `-1`，
`f"{v:.{-1}f}"` → `ValueError`。任何含大误差参数的表格/图例整个崩掉。现在写成 `1520(150)`，
即把数值也舍到 esd 的同一位。

**A4 — 科学计数法的括号记法误差放大十倍。**
`parse_bracket_value("1.23e-4(5)")` 把指数部分当成小数位数，给出 esd = 5e-5；正确是 5e-6。
落点恰好是占据率、Uiso、PDF scale 这些「误差棒决定结论显著与否」的小参数。

**A5 — `2π/Q_max` 被当成实空间分辨率。**
实空间分辨率是 **Δr = π/Q_max**（Egami & Billinge，*Underneath the Bragg Peaks*）；
`2π/Q_max` 是**截断振荡的周期**。两者差一倍，而这条线是要画在 G(r) 图上的。
现已拆成两个函数，各自叫自己的名字：

```python
pdf_real_space_resolution(20.0)      # 0.157 Å  ← G(r) 图上画的是这条
pdf_termination_ripple_period(20.0)  # 0.314 Å
```

> **这一条请你确认**：课题组习惯在图上标哪一个？两种约定文献里都有人用，
> 我按 Egami & Billinge 的定义选了 π/Q_max。改回来是一行的事。

**A6 — 处理标记按裸子串匹配。**
`Final100` → `100`，`NeutronOxide` → `Oxide`，`LiFeMarkedX` → `LiFeX`。
另外 `run_qmax2026` 里的 `qmax2026` 会被剥掉，可 `extract_qmax` 又判定 2026 不是合理 Q_max ——
两个函数对同一个文件名各说各话。现已把标记锚定到 `_` `-` `.` 边界，Q_max 也只在数值合理时才剥。

### B. 静默丢数据（4 项）

**B1 — 数据中途遇到非数值行就停止读取，且什么都不说。**
读表器的自述规则是「绝不静默丢行」，行数不齐确实会报错 —— 但一个**非数值**的中间行只是
`break`，前面的行照常返回，没有错误、没有标记。两段式导出或带页脚的文件因此画成一条
「提前结束」的曲线，看上去完全正常。现在记录停在第几行并通过 `NumericTable.warnings` 报出来。
顺带：`nan` / `inf` 也能通过数值检查悄悄进数组，现在计数上报（绘图会出现断点，这是事实，
应该告诉用户）。

**B2 — `Provenance.is_stale()` 从不校验哈希**，尽管 docstring 明说「先比大小和 mtime，
两者都一致时才算哈希」。实际只比到 mtime 就返回了，`sha256` 记下来从没被用过。
同样字节数的改写（改一个数字）配上任何恢复 mtime 的操作（`rsync -t`、复制、压缩往返）
都测不出来 —— 图会继续声称自己来自它并非来自的那些字节。

**B3 — `Probe` 接受自相矛盾的能量与波长。**
`Probe(energy_ev=8000, wavelength_a=0.5)` 被照单全收（8000 eV 对应 1.5498 Å）。之后
Q/d 换算用波长、XAS 侧用能量，差三倍，且没有任何症状。现在两者都给时会校验一致性。

**B4 — `--inspect` 遇到列名不合约定的 `.fgr` 直接抛回溯**，而不是打印它本该打印的 `✗` 那一行。
`fgr_difference_convention` 的调用漏在 `try` 外面。

### C. GUI 状态（9 项）

**C1 — 关掉工作台再打开，是一个死窗口。**
`JobRunner.shutdown()` 是单向的，而启动器把关掉的那个实例缓存着又交回来。窗口看着完全正常，
一点「扫描」就在 Qt 槽里抛 `JobRunner 已关闭` —— 槽里的异常不进横幅、不进日志、不进状态栏，
只落在 stderr 上，GUI 用户永远看不到。此后每一个操作都静默失效。

**C2 — 空扫描之后「保存 PNG」仍可点，存下的是占位图。**
占位图直接在**从结果里接管过来的那张 figure** 上 `clear()`，而 `_result` 没清空。用户拿到
一张写着「扫描没有发现任何样品」的 3.4 KB 图片，日志还写着「已保存」，导出记录里也有它。

**C3 — 「扫描」按钮可能永久变灰。** 目录输入框根本没接到启用规则上：先动映射表（按钮变灰）
再填目录 —— 还是灰的，只有回去再碰一下映射表才恢复。而且没有任何文字说明原因。

**C4 — 手填的启动命令会被无关的忙碌状态清掉**：在另一张卡片上装依赖，这张卡片的文字还在、
按钮已经死了，不重打一遍不会恢复。

**C5 — 关窗时正在跑的作业不会停。** `shutdown(wait=False)` 既不取消队列也中断不了在跑的调用，
而 `concurrent.futures` 的 atexit 钩子会 **join** 工作线程：40 个样品的批量导出会在没有窗口的
情况下继续往目录里写文件，然后卡住整个进程退出。`pip install` 也没有超时，没有任何上界。

**C6 — 导出按钮在路径为空时静默什么都不做** —— 与卡死无法区分。现在禁用，并在旁边写明原因。

**C7 — 「PNG 导出完成：0 个文件」读起来像成功**，用户会去找根本没生成的图。
（触发条件：所有文件都读取失败，或当前筛选把数据排除了。）

**C8 — Origin 导出按钮是启用的，但只会回答「尚未接入」。**
这和「谎称 Origin 可用」是同一条原则的两面，只是把失望推迟了一次点击。现在按钮保持禁用，
把原因（P3.5，建图代码仍在三个旧仓库）写在按钮旁边。

**C9 — 批量导出忽略预览里设的 x 范围**（与「屏幕上是什么、论文里就是什么」的承诺相反）；
**保存时用的是下拉框当前的 profile，而不是出图时那个** —— publication 的线宽配 presentation 的
DPI，日志里看不出任何异常。

---

## 顺带修掉的一致性问题

- **Origin 可用性检测原先只是 `import originpro`**，却对用户宣称「导出会在唯一的后台会话中
  串行执行」—— 而 `OriginService`（那个真正持有单线程单会话的东西）从没被 GUI 实例化过。
  现在检测走的就是那个服务（新增 `ensure_service()` / `shutdown_service()`），
  这句话因此成立；程序退出时也会关掉会话，不再留一个游离的 Origin COM 实例挡住下次运行。
- **四个包各自的 `__version__` 收敛为一个**（`xbench_core` 出，其余 import）。
  四个必须一致的数字，迟早会不一致。
- **描述旧架构的文档已改正**：`launcher.py` 还写着三个工具「各自独立进程与 Python 环境」
  （v0.6.0 之后它们共用 XBench 的解释器）；`technique_window.py` 还写着「三个窗口，各管一种技术」
  （现在只有一个全技术窗口，`WORKBENCHES` 只剩「只看」筛选器的用途）。
- **`pyproject.toml` 增加 `legacy` extra**，对应三个旧工具的依赖，与启动器的「安装依赖」按钮
  装的是同一份清单。
- **删掉确认无用的死代码**：`detect_all()`、`ScanPane.inventory`、`Tokens.surface_canvas`。
  另外三处（`Role.TICKS`、`StyleProfile.font_family` / `png_width_px`）**保留但写明**为何目前
  没有调用者 —— 它们属于 Origin 导出路径和 P6 的多相叠图，不是遗留物。

---

## 实机试用暴露的两个缺陷（v0.7.1 / v0.7.2）

这两个都是 **v0.6.0「让旧工具跑在 XBench 自带 Python 上」这个决定的直接后果**，
在云端容器里跑不出来，一上真机就出来了。

**D1 —「依赖安装失败」：venv 里根本没有 pip。**
环境是 `_setup_env.cmd` 用 `uv venv` 建的，而 **uv 建的 venv 不含 pip**。
三个 `.cmd` 文件都知道这件事（都写了 `where uv` → `uv pip install`，pip 只作回退），
但「安装依赖」按钮背后的代码返回的是 `python -m pip install …` —— 第一行就
`No module named pip`。

现在按顺序尝试：`uv pip install --python <本解释器>` → `python -m pip` →
`ensurepip` 引导后重试。两条路径都在无 pip 的 uv venv 里实测通过。
另外，安装的完整记录会写到 `xbench/_logs/install_<tool>.log`，失败原因显示在窗口里
（此前只在 tooltip 里，等于没有）。

**D2 —「Origin 任务失败」：PEP 723 的依赖声明被绕过了。**
`origin_total_scattering_gui.py` 开头有 PEP 723 内联声明：

```python
# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["originpro>=1.1.13", "pillow>=11.0.0"]
# ///
```

它原本由 `运行Origin自动绘图.cmd` → `uv run --script` 启动，uv 据此建环境。
v0.6.0 改成用 XBench 的解释器直接跑这个 `.py`，**声明就被完全忽略了**：
GUI 能起来（tkinter 是标准库、PIL 装了），但 `origin_gui_jobs.py` 用
`sys.executable` 派生的 Origin 工作进程继承的正是这个没有 originpro 的解释器 ——
于是「界面正常 → 一导出就失败」。

修法按**文件自己声明的内容**决定，而不是一刀切：

| 入口 | 启动方式 | 依赖从哪来 |
|---|---|---|
| 带 PEP 723 头的 `.py`（Origin 全散射） | `uv run --script` | 脚本自带的声明，uv 按机器解析 |
| 普通 `.py`（XAFS、TOPAS） | XBench 自带的 Python | 「安装依赖」按钮装进本 venv |
| `.bat` / `.cmd` | 直接运行，独立控制台 | 该工具原本的环境 |

这样 v0.6.0 的目标（换电脑不用配环境）没有丢 —— uv 本来就是按机器解析的 ——
同时不再越过脚本自己写明的依赖。卡片上也会写明当前用的是哪一种。

顺带：`originpro` / `pywin32` 现在会作为**可选组件**在必需依赖装完后尽力安装，
失败只报告不影响启动；若本环境确实没有 originpro，卡片会直接写
「可用，但本环境没有 originpro —— 该工具的 Origin 导出会失败」，而不是等到点导出才说。

---

## 回归测试

新增 `tests/test_regressions.py`（35 项）+ `test_app_gui.py::TestReviewRegressions`（8 项）
+ `test_app_launcher.py::TestPep723ScriptsUseUv`（4 项）与安装候选命令的测试。
每个测试**以它防的那个错误答案命名**，而不是以被测函数命名 —— 例如
`test_two_compositions_do_not_collapse_into_one_sample`。

```
393 passed          ruff: All checks passed          Contracts: 5 kept, 0 broken
```

---

## 仍未做的事

| # | 事项 | 说明 |
|---|---|---|
| 1 | **P3.5 Origin 建图接入** | 三套 worksheet/graph 构建代码仍在旧仓库。会话、样式、事务保存、逐像素校验四块地基都已就位，缺的是把 `SheetSpec`/`GraphSpec` 建出来的那一层 |
| 2 | **P6 跨技术关联视图** | 整合唯一无法被「打开三个软件」替代的功能。方案文档 §4.1–4.2 已写清设计要求 |
| 3 | **确认 Δr 约定**（见 A5） | 一行代码的事，但要你拍板 |
| 4 | **把 xbench 移出 OneDrive 同步** | 这一路已经因为 OneDrive 出过三次问题：`.git` 损坏、venv 记录了另一台机器的解释器路径、`pyproject-LAPTOP-IR0G3RTU.toml` 冲突副本 |
| 5 | **`git init` + 首次提交** | 目录里已有空的 `master` 分支和 `.gitignore`，随时可提交 |
| 6 | **清空 `_to_delete/`** | 里面是 `main_window.py`、`pyproject-LAPTOP-IR0G3RTU.toml`、`xbench_v0.3.3.tar.gz`。我这边的桥接工具不能删文件，只能移动 |
| 7 | **在你的 Windows 3.12 环境上实测 v0.7.2** | 我只能在云端容器里跑 offscreen Qt —— 上面 D1/D2 两条正是这样才被发现的 |
