# ThinkBook Windows 风扇控制

通过联想 `ROOT\WMI` 接口控制内置风扇的 Windows 工具。界面使用 PySide6，
打包产物为单文件 `ThinkBookFanControl.exe`。

界面顶部提供“智能 / 安静 / 性能 / 极客”四个性能模式按钮，并高亮当前
Fn+Q 模式；下面的风扇卡片显示两个当前转速，以及“自动 / 手动”按钮、唯一
的目标滑条和目标 RPM。手动模式下拖动滑条会延迟提交，松开后立即提交。

已在 ThinkBook 14 G6+ IMH（21LD，BIOS NJCN59WW）验证：

- 固件声明 FAN1 为 2300–5500 RPM、FAN2 为 2400–5800 RPM；实测两路都可
  稳定运行到 6400 RPM
- 对该已验证的机型与 BIOS，程序把两路有效上限都设为 6400 RPM，滑条范围为
  2400–6400 RPM；目标值会原样写入两个通道
- 其他机型或 BIOS 仍采用各自固件报告的转速范围；固件原始上限保留在通道
  状态中用于诊断


## 安装

- 同步项目构建环境：
```bash
uv sync --group dev --group build
```
## 使用

调试启动：

```bash
python -m fan_control.app
```


调试日志：

```bash
FAN_CONTROL_LOG_LEVEL=DEBUG uv run python -m fan_control.app
```

源码未提权时会自动请求 UAC。提权进程无法继承原终端 stderr；需要同终端
实时输出时，请从管理员终端启动，或查看上面的日志文件。

## 测试与打包

```bash
QT_QPA_PLATFORM=offscreen uv run pytest
bash scripts/build.sh
```

打包输出为 `dist\ThinkBookFanControl.exe`，内嵌程序图标和
`requireAdministrator` 清单。未做代码签名，因此 SmartScreen 可能仍会提示。

## 代码结构

```text
src/fan_control/
├── __init__.py       # 公开接口
├── app.py            # 应用入口
├── core.py           # 通道模型与控制逻辑
├── performance.py    # Fn+Q 性能模式读取与切换
├── wmi.py            # 联想 WMI 后端
├── ui.py             # PySide6 界面
├── elevation.py      # UAC 提权
├── logging_setup.py  # 日志
└── resources.py      # 资源路径

scripts/
├── build.sh          # PyInstaller 构建
└── make_icon.py      # 生成图标
```

`LenovoFanService`、`LenovoWmiBackend`、`FanSnapshot` 和 `ChannelStatus` 可从
`fan_control` 包单独导入使用。

## Fn+Q 性能模式接口

ThinkBook 的 Fn+Q 状态来自联想 Dispatcher，而不是风扇 WMI。公开接口如下：

```python
from fan_control import LenovoPerformanceModeService, PerformanceMode

service = LenovoPerformanceModeService()

state = service.get_state()
print(state.mode, state.mode.display_name)

# 需要在管理员进程中执行
state = service.set_mode(PerformanceMode.QUIET)
print(state.mode)
```

支持 `INTELLIGENT`（智能）、`QUIET`（安静）、`PERFORMANCE`（性能）；固件
报告 `ITS_HW_Capability` 极客能力位时额外开放 `GEEK`（极客）。读取
注册表中的 `ITS_CurrentSettingV`；切换时向 `LenovoProcessManagement` 发送
对应的用户自定义控制消息，并在最多 3 秒内回读确认。当前机器已确认读到
“性能模式”；实际切换需要管理员权限。

GUI 顶部的四个模式按钮使用同一接口；成功切换后按回读结果更新高亮，按钮
状态也会跟随实体 Fn+Q 操作刷新。

## NVIDIA 翻页计时

针对“外置 NVIDIA GPU 渲染 → 内置屏幕显示”的混合显卡路径，Windows 有时会
周期性地错过垂直同步，表现为每隔几秒画面卡一下。开启 NVIDIA 驱动的
`NVIDIA-DD-External` 翻页计时 provider 后，驱动会进入带时间戳的翻页调度
路径，卡顿消失。

- 程序启动时自动以管理员权限启用 `NvFlipTiming` 会话（纯实时模式，不产生
  日志文件）。
- 界面底部卡片显示“NVIDIA 翻页计时”状态，并可手动停用/启用。
- 每 1.5 秒自动复查，会话被意外关闭时会自动重新开启。
- 会话只需启用一次，效果会保持到驱动重载（重启）；即使程序退出，会话仍会
  留在系统里，下次启动会继续确认其存在。

对应模块：`src/fan_control/flip_timing.py`。

## 安全限制

- 固件不提供当前手动/自动状态或目标值回读，程序只能通过实际转速验证。
- 手动模式会绕过固件温控曲线，必须自行监控温度。
- 不要同时使用联想电脑管家、Vantage、Legion Zone 或其他风扇工具。
- 程序异常退出时没有常驻看门狗；需要长期托管时应改用独立 Windows 服务。
