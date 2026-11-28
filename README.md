# ai-sound-more

让手机录制的清唱更好听：音频体检 + 自动化增强处理链。

## 更新记录

- **2026-11-28（v1.0.261128-2）**
  - 完成原始录音分析与两版增强成品：`enhanced/20261128_084751_enhanced.m4a`（干净增强版）、`enhanced/20261128_084751_enhanced_stage.m4a`（舞台混响版）
  - 实测复核（ffmpeg EBU R128 独立验证）：原始 -25.8 LUFS / -13.1 dBTP → 成品 -15.3 LUFS / -3.2 dBTP
  - `enhance_vocal.py`：支持任意 ffmpeg 可解码输入（m4a/mp3 自动预解码），中间 wav 自动清理；修复 pedalboard `Limiter` 自动增益导致响度超标的问题（改用按需衰减 + `Clipping` 兜底）
  - `analyze_audio.py`：分频段能量分析（定位"低频过重、高频偏暗"问题）
  - 项目上传至 github.com/jsy96/ai-sound-more

## 项目用途

对手机/麦克风干录的人声清唱做自动化后期，解决干录常见四问题：

| 问题（实测） | 处理手段 |
|---|---|
| 低频过重：80–250 Hz 比中频高 17 dB（手机近讲效应，声音闷） | 低架滤波 250 Hz -3 dB |
| 高频偏暗：2–6 kHz 比中频低 11 dB，缺乏穿透力 | 峰值滤波 3.5 kHz +3.5 dB、高架 8 kHz +3 dB |
| 整体太轻：-25.8 LUFS（成品标准 -14 ~ -16），动态起伏大（LRA 7.8） | 压缩器 3:1 + 响度归一化 -15 LUFS |
| 干录无空间感 | 板式混响（仅 stage 版，湿声 18%） |

另外做了 80 Hz 高通清掉隆隆声（该频段信噪比仅 15 dB）。录音本身很干净（信噪比约 55 dB），**无需降噪**。

## 目录结构

```
ai-sound-more/
├── 20261128_084751.m4a        # 原始录音（AAC 48kHz 立体声，25 秒，手机录音笔）
├── enhanced/                   # 增强成品
│   ├── 20261128_084751_enhanced.m4a        # 干净增强版：EQ+压缩+响度
│   └── 20261128_084751_enhanced_stage.m4a  # 舞台混响版：再加板式混响
├── analyze_audio.py            # 频段能量体检脚本
├── enhance_vocal.py            # 增强主脚本（v1.0.261128-2）
├── spectrogram.png             # 原始录音声谱图（分析用）
└── README.md
```

## 使用方式

本机 Python 用 uv 管理（无系统 Python），依赖全部通过 `--with` 即时引入。

### 1. 增强一段清唱（任意 ffmpeg 可解码格式）

```bash
uv run --no-project --with pedalboard --with numpy --with soundfile --with pyloudnorm \
    enhance_vocal.py <输入音频> <输出目录>
# 例：
uv run --no-project --with pedalboard --with numpy --with soundfile --with pyloudnorm \
    enhance_vocal.py 20261128_084751.m4a enhanced
```

输出 `<文件名>_enhanced.m4a`（干净版）与 `<文件名>_enhanced_stage.m4a`（混响版）。
处理链参数集中在脚本顶部常量（`TARGET_LUFS`、EQ/压缩/混响参数），可按需调。

### 2. 频段体检（需要 wav 输入，可用 `ffmpeg -i xx.m4a xx.wav` 先转）

```bash
uv run --no-project --with numpy --with soundfile analyze_audio.py <输入.wav>
```

输出各频段人声/底噪能量差，用于判断是否需要降噪、EQ 往哪个方向调。

## 处理链细节

```
高通 80Hz → 低架 250Hz(-3dB) → 峰值 3.5kHz(+3.5dB, Q1.0) → 高架 8kHz(+3dB)
→ 压缩(-24dB, 3:1, 5ms/120ms) → [仅stage: 板式混响 room0.40/wet0.18]
→ 响度归一化 -15 LUFS → 峰值保护 -1dBTP
```

注意事项（踩过的坑）：pedalboard 的 `Limiter` 基于 JUCE 实现，内置自动补偿增益，会把输出硬抬到阈值附近（实测 +4.5 dB，导致 -15 LUFS 目标变成 -10.5），所以本脚本用"按需衰减 + `Clipping` 兜底"代替。

## 进一步可做（本项目未包含）

- **修音准**：跑调修正需 Melodyne / Auto-Tune 类工具，或开源方案（如 librosa + PSOLA 手动移调），按句处理效果最好
- **加伴奏**：找同名伴奏（卡拉 OK 版）对齐混音，人声按上述成品响度再和伴奏平衡（约 -18 LUFS 埋进混音）
- **AI 音色转换**：RVC / so-vits-svc 把音色换成更专业的歌手（改变了"某人"本人声音，属于另一种玩法）

## 环境

- Windows 11 + uv（CPython 3.12），`pedalboard` / `pyloudnorm` / `numpy` / `soundfile` 经 `uv run --with` 引入
- ffmpeg 用于解码 m4a 与回编码 AAC 256k（本机已装，`PATH` 可用）
