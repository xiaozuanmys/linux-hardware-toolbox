"""版本与署名信息（关于页的唯一数据源）。

改版本只动这里：VERSION / RELEASES 顶部那条。CHANGELOG.md 由 tools/mk_changelog.py 生成。
"""
from __future__ import annotations

VERSION = "0.3.0"
RELEASE_DATE = "2026-12-01"
NAME_CN = "Linux 硬件工具箱"
NAME_EN = "Linux Hardware Toolbox"
TAGLINE = "硬件检测 · 基准测试 · 压力测试 · 工具依赖，一页看全"

# ------------------------------------------------------------------ 署名与链接
# 关于页只读这三行；改名/换仓库只动这里。
REPO_URL = "https://github.com/xiaozuanmys/linux-hardware-toolbox"
REPO_PLACEHOLDER = False            # 仓库已创建（2026-12-01 上线 github.com/xiaozuanmys/linux-hardware-toolbox），关于页显示为可点击链接
BILI_NAME = "一只小钻"               # 钻的 B 站昵称（关于页显示 + 点击跳主页）
BILI_URL = "https://space.bilibili.com/15674763"

AUTHORS = [
    {"role": "产品 / 设计 / 需求 / 实机测试", "name": "钻", "via": "bilibili"},
    {"role": "代码 / 交互实现 / 文档", "name": "QWEN", "via": "agent", "note": "qwen3.8 flash next"},
]

# 上游依赖工具清单：数据保留，当前界面不显示。
UPSTREAM = [
    ("stress-ng", "CPU / FPU / 内存压力负载", "https://github.com/ColinIanKing/stress-ng"),
    ("sysbench", "CPU、内存基准测试", "https://github.com/akopytov/sysbench"),
    ("fio", "磁盘顺序/随机吞吐与 IOPS", "https://github.com/axboe/fio"),
    ("glmark2", "OpenGL / Mesa 显卡负载（A 卡、I 卡）", "https://github.com/glmark2/glmark2"),
    ("gpu-burn", "CUDA 多卡压力负载", "https://github.com/wilicc/gpu-burn"),
    ("smartmontools", "SMART 健康度与寿命", "https://smartmontools.sourceforge.net/"),
    ("nvme-cli", "NVMe 型号、温度、读写量", "https://github.com/linux-nvme/nvme-cli"),
    ("lm-sensors", "温度/电压/风扇读数兜底", "https://github.com/lm-sensors/lm-sensors"),
    ("dmidecode", "主板、内存条 SPD、插槽信息", "https://www.nongnu.org/dmidecode/"),
]

# 版本更新记录（最新在上）。notes 一条一句话，写做了什么、为什么。
RELEASES = [
    {"v": "0.3.0", "date": RELEASE_DATE, "notes": [
        "烤机页过热保护去掉阈值调节旋钮：固定 92℃（传感器 crit-2 更严时取更严者），只留开关——钻 12-01 拍板：可调旋钮改了体感无差别，纯困惑源",
        "新增 hip-burn：自带 HIP 烤机核（tools/hip_burn.cu，首用 hipcc 自动编译），补上 AMD 计算卡（MI210 这类无显示管线的卡）没有烤机负载器的空白；默认 hgemm 档经 rocBLAS 走 MFMA 矩阵核心（33.8 TFLOPS，实测封装功耗平台 277W），-m sgemm 为 fp32 正确性档",
        "hip-burn 边烤边校验：启动时与 CPU fp64 参考核对，运行中每轮抽查角块，算错立即报错退出——烤机同时是显存/算力正确性测试",
        "GPU 负载按厂商选型：非 NVIDIA 机器上 gpu-burn 一律不可选（MI210 实测踩过：PATH 里残留的 CUDA gpu-burn 一跑就崩）；AMD 计算卡自动选 hip-burn",
        "修复 detect_gpu_backends 返回的字典丢了 all/one 命令构造器，导致真机点「开始烤机」直接 KeyError（GPU 烤机通道此前从未在真机跑通过）",
        "MI210 实测：hgemm 15 秒占用 100%、277W 平台；60 秒长烤 30 秒内结温 49→88°C 触发人工熔断。对照 torch 116 TF 可到 299W 墙但 20 秒结温冲到 95°C——本机箱散热撑不住持续 300W，烤机页过热保护（默认 92°C 结温）是唯一安全阀","ROCm 7 适配：hip_wmma.h 已删、rocBLAS 枚换代际切换（operation none=111/transpose=112，旧值 1/2 报 invalid_value）、GemmEx 返回 not_implemented——hgemm 用 dlopen 纯 rocblas_hgemm 绕开全部坑",
    ]},
    {"v": "0.2.1", "date": RELEASE_DATE, "notes": [
        "MI210 直通 Hyper-V VM（Ubuntu 24.04 · GNOME Wayland）全功能真机验收通过："
        "硬件信息、九项基准、CPU/综合烤机、桌面图标启动、报告导出全部实测。",
        "修复虚拟机合成显示设备（hyperv_drm 等无 PCI_ID 的 card）导致的显卡段崩溃，"
        "此类设备自动过滤；修复直通设备 PCIe 链路信息读空时的越界崩溃；"
        "CPU 调速器、NVMe 健康字段同步加空值防御。",
        "显卡型号表补 1002:740F＝Instinct MI210/250（真机实测 ID），原 66A1 更正为 MI50/60。",
        "修复安装命令永远为空的问题：探测给包管理器名 apt-get 而安装命令按 apt 匹配"
        "（启动检查弹窗与工具探测页同时受影响）。",
        "启动检查按显卡厂商过滤：纯 AMD 机器不再提示安装 NVIDIA 专用的 gpu-burn。",
        "烤机停止加固：停止过程中屏蔽 SIGINT、Windows 无 killpg 时回退单进程终止，"
        "Ctrl-C 连按不再泄漏 stress-ng/fio 孤儿进程；新增跨平台回归用例。",
        "snapshot 子命令落地：借 full_report 录制全部探针后干净重采成离线快照目录，"
        "任何 Linux 机采一份即可拿回别的系统离线回归；新增 MI210 真机快照进回归套件。",
        "重建回归套件 tests_core.py（11 例，Windows/MI210 两端全过）：真机踩到的坑逐条锁死。",
        "一键启动脚本自动补全 Wayland/dbus 会话环境，修复无桌面变量环境下拉不起 GUI；"
        "样式表移除 Qt 不识别的 font-feature-settings，消除启动告警刷屏。",
    ]},
    {"v": "0.2.0", "date": "2026-11-28", "notes": [
        "全站设计语言统一：五页共用页头与页边距，内容区扩展至剩余全部宽度，"
        "硬件总览改为 3/2/1 列自适应 Bento 布局，窗口最小宽度由 1139px 降至 617px，支持窄屏显示；"
        "基准测试与工具探测归入 HiCard 分区。",
        "烤机负载改为可勾选：提供 CPU 全核、FPU 极限、内存、磁盘四项负载，显卡支持逐卡勾选"
        "（NVIDIA 显卡使用 gpu-burn -i N，AMD/Intel 显卡使用 glmark2 并设置 DRI_PRIME）；"
        "工具缺失时选项保持可用，并注明对应的安装命令。",
        "新增过热保护，默认开启，可关闭并可调整阈值：生效阈值取探头 crit−2℃、用户设定值、"
        "类别默认值（硬盘 70℃）三者最小值，连续 3 秒超过阈值即立即终止全部负载。",
        "PCIe 关键链路按 class 分类：过滤桥接口与显卡自带音频，链路状态区分为满速、"
        "空闲降速（正常）、宽度降级（需检查插槽）；V620 快照实测中正确识别 W5100 运行于 Gen2 ×1。",
        "硬件总览各卡片均可打开详情；详情弹窗优化排版：移除表内嵌套滚动条，"
        "基本信息改为标签与值分行显示，32 核频率以多列 chip 展示。",
        "窗口自适应尺寸范围修正：最小宽度由 1139px 降至 672px，最小高度由 804px 降至 707px，"
        "支持 1366×768 分辨率；工具清单表改为用途列自适应并允许换行，避免文字被截断。",
        "传感器实时区逐条标注数据含义：中文名称（CPU 封装温度、GPU 结温、GPU 显存、"
        "NVMe 复合温度、封装功耗、风扇转速、核心利用率）、hwmon 原始探头名，悬停显示数据来源。",
        "跑分页更名为「基准测试」并完善专业性：测试方法列注明工具与参数口径，新增依赖检测列，"
        "测试结果回填表格，日志区分已完成、未完成、无结果；修复 STREAM 缺少参数导致的崩溃。",
        "CPU 频率统一按取整显示，去除多余的 .0000 小数位；CPU 占用、温度等指标改为紧凑进度条。",
        "新增关于页（版本、开发、更新记录）；左侧导航固定高度，取消滚动。",
        "字号收敛为六级（34/20/17/13/12/11），单位统一比数字小两级并使用等宽数字，避免实时刷新时数值宽度跳动。",
        "按数据重要性分配层级：运行状态、CPU 占用、最高温度、GPU 最高占用为一级；内存与磁盘容量、频率、吞吐、PCIe 速率为二级；"
        "设备路径、驱动名、原始探头名、内核与 BIOS 版本、采集时间为次要；链路宽度降级等异常行提升为醒目字号。",
        "界面文案统一改为书面语，覆盖按钮、表头、提示、日志与启动检查弹窗。",
    ]},
    {"v": "0.1.0", "date": "2026-11-28", "notes": [
        "首个可用版本：包含硬件总览（Bento 卡片）、烤机实时曲线、基准测试页（当时名为跑分页）、"
        "工具探测四个页面。",
        "核心解析层全部使用 Python 标准库解析 /sys 与命令输出，同一套解析同时支持在线采集与离线快照（--fixtures）。",
        "启动前执行工具探测：检测到缺失工具时，弹窗显示当前发行版对应的安装命令。",
        "支持报告导出：结构化 JSON 与自包含 HTML。",
    ]},
]


def release_by_version(v: str) -> dict:
    for r in RELEASES:
        if r["v"] == v:
            return r
    return RELEASES[0]
