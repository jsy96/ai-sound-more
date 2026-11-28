# ai-sound-more

让手机录制的清唱更好听：音频体检 → 修音准 → 自动编配伴奏 → AI 换声，全流程本地处理。

## 更新记录

- **2026-11-28（第三批补 8：`web/deploy.bat` 一键部署，真跑验证通过）**
  - 双击 `web/deploy.bat`：同步最新 index.html/dsp.js 到 `deploy/public/` → 带 token 跑 wrangler deploy → 成功/失败英文提示；token 与 wrangler 路径写在脚本顶部可改
  - 真机全流程验证：同步 → 部署成功（Cloudflare 返回 Version ID）→ 线上 HTTP 200
  - 修复两处 bat 坑：if 块内 echo 文本含右括号会提前闭合代码块；wrangler 入口实为 `bin/wrangler.js`（node 调用会自动补 .js，cmd if exist 不会）
- **2026-11-28（第三批补 7：部署到 bs.leige.online，网页 v1.0.261128-8）**
  - 新增 `web/deploy/`：Cloudflare Workers assets-only 静态部署（`wrangler.jsonc` + `public/`），自定义域 `bs.leige.online`（同账号 leige.online zone 自动建 DNS+证书）
  - 部署方法：先把 `web/index.html`、`web/dsp.js` 拷进 `web/deploy/public/`，再带 `CLOUDFLARE_API_TOKEN` 用 wrangler deploy（token 沿用 ai-mirror 项目的 `.cf-token`）
  - HTTPS 域名下浏览器麦克风录音权限可用（file:// 之外的最佳打开方式）
- **2026-11-28（第三批补 6：A-B 段两路共享，网页 v1.0.261128-7）**
  - 应老金要求：原声与变声**共用同一个 A-B 段**——在任意一块波形上拖选或打点，另一块立即同步为完全相同的区间，两路 ▶ 都只循环此段
  - 时长不同的效果（变速/混响尾巴）自动适配：B 超长截到该路末尾；A 点放不下的路回退正常播放（不硬截出迷你循环）；换效果**保留**共享段，换音频才清除
  - 自检 18 项全过（残留引用清零、共享写入路径、截断数学含 4 类边界用例、33 预设管线）
- **2026-11-28（第三批补 5：原声存文件 + A-B 段循环，网页 v1.0.261128-6）**
  - **💾 原声WAV**：工具栏新增按钮，随时把（掐头去尾后）原声录音导出下载，与成品导出共用采样率选项
  - **A-B 段循环播放**：波形上按住拖选即设 A-B 段（青色高亮 + A/B 标记），用 Web Audio 原生 `loopStart/loopEnd` 无缝循环；或播放中点「Ⓐ 设A / Ⓑ 设B」按当前进度打点（可只设一半再补）
  - 交互规则：设段后 ▶ 变「🔁 A-B循环」；点段内任意处从那里继续循环；点段外=清除选段恢复整曲；「✕ 清除」手动取消；未设段时仍保留暂停/续播记忆
  - 原声与效果两路各自独立 A-B；换音频/重新处理自动清段；进度线按取模公式在循环内正确显示（已单测）
- **2026-11-28（第三批补 4：微调面板嵌入主界面，网页 v1.0.261128-5）**
  - 应老金要求：中间大片空白区改为直接放置「🎛 手动微调实验室」面板（效果列表下方、波形上方），不再用弹层，页面无浪费空间
  - 滑杆分组 7 组并成 3 组（音高·速度·电音 / 音色·机器人·颤音 / 空间·和声·味道·输出），面板高度更紧凑；面板标题右侧显示当前效果名
  - 删除工具栏「🎛 微调」按钮与弹层；调性/音阶/载波/开关/存预设全部在面板底部；窗口过矮时仅面板内部滚动，主页面仍无滚动条
  - 自检：弹层残留引用 0、元素引用齐全、33 预设管线全过、语法通过
- **2026-11-28（第三批补 3：播放记忆进度，网页 v1.0.261128-4）**
  - ▶ 键改为播放/暂停两用：暂停记住位置，再点从断点继续（按钮显示「▶ 继续 mm:ss」，波形进度线停在断点处）
  - ⏹ 两用：播放中=暂停；已暂停=进度归零回到开头；自然播完自动归零
  - 原声/效果两路各自独立记进度，切换音源互不影响；换音频、重新处理效果时进度自动重置
  - 自检：旧 stopPlay 引用清零、新函数定义/调用齐全、元素引用无缺失、语法通过
- **2026-11-28（第三批补 2：单屏布局重构，网页 v1.0.261128-3）**
  - 应老金要求重排为**单屏工具型布局**：整页 `100vh` 固定，**无页面滚动条**
  - 33 个效果拍平成**一个列表**（小卡片流式排布，色点区分分组：🟣搞怪 / 🟦配音 / 🟨音乐 / 🟩我的），全部一眼可见；描述移入悬停提示
  - 录音 / 导入 / 微调 / 播放 / 导出全部收进顶部工具栏；原声+效果双波形并排在底部
  - 22 个滑杆的「微调实验室」与帮助改为弹层（浮层内部自身滚动，主页面永不滚）；手机窄屏自动放宽为可滚动
  - 自检：内联脚本语法过、39 个 JS 元素引用全部存在、`node test_dsp.cjs` 全过
- **2026-11-28（第三批补：`web/start.bat` 一键启动，网页 v1.0.261128-2）**
  - 双击 `web/start.bat` 即可：uv 起本地 HTTP 服务（端口 8000）并自动打开浏览器访问 `/web/`，无需手敲命令；实测 index.html / dsp.js / start.bat 均 HTTP 200
  - 新增长效规则（已写入全局 CLAUDE.md）：凡需启动服务的项目一律提供 start.bat
- **2026-11-28（第三批：唱歌变声网页 `web/`，v1.0.261128-1）**
  - 纯浏览器本地处理的变声网页（`web/index.html` + `web/dsp.js`），录音 / 拖入音频 → 33 个预设一键变声 → 试听对比 → 导出 16-bit WAV，音频不上传
  - **搞怪变声 14 种**：花栗鼠 / 吸氦气 / 大魔王 / 萌娃 / 变男女声（近似）/ 机器人 / 外星人 / 幽灵 / 魔鬼倒放等；**配音道具 10 种**：旧电话 / 复古电台 / 大喇叭 / 老唱片 / 水下 / 隧道 / 空谷 / 体育场 / 恐怖片等；**音乐玩法 9 种**：电音歌王（音高吸附，可选调性/大小调）/ 八度和声 / 唱诗班 / 风琴人 / 快慢速 / 8-bit 等
  - **手动微调实验室**：22 个滑杆（音高/速度/电音/EQ/机器人载波/颤音颤幅/回声混响合唱/失真噪声气声/声场）+ 调性选择 + 倒放/爆点/归一开关，预设点完可继续任意调，拖动自动重处理；🎲 随机搞怪 + 💾 自定义预设存档（localStorage）
  - DSP 核心（`web/dsp.js`）零依赖纯 JS：双读头交叉淡化变调（保时长）、自相关基频检测 + 音阶吸附电音、RBJ biquad、Schroeder 混响、阻尼回声、合唱 / 环形调制 / 气声 / 抖晃 / 水波滤波 / 压缩 / Haas 声场
  - 自测：`node web/test_dsp.cjs`（变调过零率、biquad 直流增益、444Hz 吸附比、全管线无 NaN 等）全过；33 个预设 × 合成人声 + 真实 25s 人声全跑通，单效果 <1s
- **2026-11-28（第二批：修音准 + 自动伴奏 + AI 换声）**
  - **① 修音准**（`autotune_vocal.py` v1.1.261128-1）：WORLD 声码器音符级吸附，F# 小调音阶模式，音符中心偏差中位数 23.8c→8.0c，超 20c 音符 22→6 个，保留颤音与共振峰
  - **② 自动伴奏**（`auto_accompaniment.py` v1.1.261128-1）：自由清唱无歌词无节拍，改为**跟唱式编配**——Krumhansl-Schmuckler 调性检测（F# 小调）→ 乐句分割 → 功能和声 DP 配和弦（i-VII-iv-i-V-iv-V-i）→ 弦乐铺底+贝斯+八音盒拨弦合成（纯 numpy），成品 -14.3 LUFS
  - **③ AI 换声**（seed-vc，`mix_final.py` v1.1.261128-2）：零样本歌声转换，参考音色取自 ACE-Opencpop 开源数据集（专业女声），f0 条件保持旋律 + 升八度（半音移位 12），中位基频 219.7→424.0 Hz 验证通过；AI 人声再过增强链并与伴奏混音，-14.0 LUFS
  - 踩坑与修复（重要）：
    - 本机 torch **2.4.0 多线程 BLAS 数值损坏**（≥2 线程即输出全 NaN，1 线程正常，numpy/OpenBLAS 正常 → 非硬件问题）；升级 **torch 2.7.1 修复**，且推理速度 2599s/步 → 63s/步（快 41 倍）
    - pedalboard `Limiter` 内置自动增益会破坏响度目标（改用按需衰减+`Clipping` 兜底）
    - 线上 ai-mirror Worker（v1.0.261117-6）未回传 `x-repo-commit` 头，huggingface_hub ≥0.28 校验失败 → 用 `fetch_models.sh` 预填 HF 缓存布局 + `HF_HUB_OFFLINE=1` 绕过（**建议按新模板重新部署 Worker**）
    - PyPI 直连极慢 → 大 wheel 走 ai-mirror（`pythonhosted.org` 在白名单），小包走阿里云 `--index-url`
  - 最终成品 5 个，见 `final/` 目录
- **2026-11-28（第一批：分析与增强）**
  - 完成原始录音分析与两版增强成品；实测复核：原始 -25.8 LUFS → 成品 -15.3 LUFS（ffmpeg EBU R128 独立验证）
  - `enhance_vocal.py`（v1.0.261128-3，支持单声道输入）：EQ/压缩/响度全链；`analyze_audio.py` 频段体检
  - 项目上传至 github.com/jsy96/ai-sound-more

## 最终成品（`final/`）

| 文件 | 内容 | 响度 |
|---|---|---|
| `v1_autotuned_original_voice_with_accompaniment.m4a` | 本人声：修音准 + 增强链 + 自动伴奏 | -14.3 LUFS |
| `v2_ai_female_voice_with_accompaniment.m4a` | AI 女声（保留旋律，升八度）+ 增强链 + 自动伴奏 | -14.0 LUFS |
| `v3_ai_female_voice_solo_enhanced.m4a` | AI 女声独唱，增强链（无伴奏） | -16.1 LUFS |
| `v3b_ai_female_voice_solo_stage_reverb.m4a` | 同上 + 板式混响 | -16.1 LUFS |
| `accompaniment_only.wav` | 纯伴奏（弦乐铺底 + 贝斯 + 八音盒拨弦） | -21 LUFS |

## 全流程管线

```
20261128_084751.m4a（原始干唱 25s，AAC 48k，实测 -25.8 LUFS）
  ├─ analyze_audio.py          频段体检 → 低频过重/高频偏暗/动态大
  ├─ autotune_vocal.py         WORLD 修音准（chromatic 或 --scale F#:min）
  │    └─ tuned_mono.wav
  ├─ auto_accompaniment.py     调性检测 + 和声 DP + 跟唱式合成 + 混音
  │    ├─ accompaniment_only（纯伴奏）
  │    └─ v1 成品（本人声+伴奏）
  └─ seed-vc（CPU）            零样本歌声转换 → AI 女声
       └─ mix_final.py         AI 人声增强 + 与伴奏混音 → v2/v3 成品
```

## 目录结构

```
ai-sound-more/
├── 20261128_084751.m4a     # 原始录音
├── web/                     # 唱歌变声网页（浏览器本地处理）
│   ├── index.html           # 单屏布局界面 + 33 个预设（v1.0.261128-7）
│   ├── dsp.js               # 纯 JS DSP 核心（Node 可单测）
│   ├── start.bat            # 一键启动：起服务 + 自动开浏览器
│   ├── deploy.bat           # 一键部署到 bs.leige.online（同步+wrangler deploy）
│   ├── deploy/              # Cloudflare Workers 部署配置（wrangler.jsonc + public/）
│   └── test_dsp.cjs         # DSP 冒烟测试（node test_dsp.cjs）
├── final/                   # 5 个最终成品（上表）
├── accomp/                  # 中间成品（增强人声、混音、伴奏）
├── assets/
│   ├── opencpop_ref5.wav    # 换声参考音色（ACE-Opencpop 单段 5.7s，开源数据集）
│   └── ace_opencpop.parquet # 参考数据来源（gitignore，280MB）
├── analyze_audio.py         # 频段能量体检
├── enhance_vocal.py         # 增强链（EQ/压缩/响度，v1.0.261128-3）
├── autotune_vocal.py        # 音符级修音准（v1.1.261128-1）
├── auto_accompaniment.py    # 自动编配伴奏（v1.1.261128-1）
├── mix_accompaniment.py     # 外部伴奏对齐混音（DTW，备用工具）
├── mix_final.py             # 换声后最终混音（v1.1.261128-2）
├── fetch_models.sh          # 经 ai-mirror 预填 HF 模型缓存
├── seed-vc/                 # 歌声转换引擎（gitignore，git clone）
├── models/                  # SVC 权重与配置（gitignore，820MB）
├── .venv-seedvc/            # seed-vc 独立 venv（gitignore，torch 2.7.1 CPU）
├── spectrogram.png          # 原始录音声谱图
└── README.md
```

## 使用方式

本机 Python 用 uv 管理；`seed-vc` 用独立 venv（`.venv-seedvc`，Python 3.10 + torch 2.7.1+cpu，多线程正常）。

### 0. 变声网页（最简单，双击即用）

```
双击 web/start.bat      # 起本地服务并自动开浏览器（http://localhost:8000/web/）
在线版：https://bs.leige.online   （Cloudflare Workers 静态部署，见 web/deploy/）
```

录音 / 拖入音频 → 点效果卡片（自动处理）→ 波形上点选试听 → ⬇ 导出 WAV。推荐 Chrome / Edge。

### 1. 体检 + 增强 + 修音准 + 自动伴奏

```bash
# 频段体检（需 wav）
uv run --no-project --with numpy --with soundfile analyze_audio.py <input.wav>

# 增强（任意 ffmpeg 可解码格式，输出 <名>_enhanced / <名>_enhanced_stage）
uv run --no-project --with pedalboard --with numpy --with soundfile --with pyloudnorm \
    enhance_vocal.py <input> <outdir>

# 修音准（chromatic 或指定调式音阶）
uv run --no-project --with numpy --with soundfile --with pyworld \
    autotune_vocal.py <in.wav> <out.wav> [--scale "F#:min"]

# 自动伴奏 + 混音（输入单声道 48k wav，输出成品与纯伴奏）
uv run --no-project --with numpy --with soundfile --with scipy --with pyworld \
    --with pedalboard --with pyloudnorm auto_accompaniment.py <mono_48k.wav> <outdir>
```

### 2. AI 换声（seed-vc，CPU 约 25 分钟）

```bash
# 一次性准备：克隆仓库、建 venv、下载模型（经 ai-mirror 预填缓存）
git clone --depth 1 https://github.com/Plachtaa/seed-vc.git seed-vc
uv venv .venv-seedvc --python 3.10
uv pip install --python .venv-seedvc/Scripts/python.exe --index-url https://mirrors.aliyun.com/pypi/simple/ \
    torch==2.7.1 torchaudio==2.7.1 numpy==1.26.4 librosa==0.10.2 pyyaml munch einops \
    transformers==4.46.3 "huggingface-hub>=0.28.1" scipy soundfile descript-audio-codec
cd seed-vc && bash ../fetch_models.sh && cp ../models/DiT_svc_v2.pth{,.bak}  # 权重经镜像另存 models/

# 转换（22 线程 + fp32 + 本地化模型）
cd seed-vc && OMP_NUM_THREADS=22 MKL_NUM_THREADS=22 HF_HUB_OFFLINE=1 \
  ../.venv-seedvc/Scripts/python.exe -c "
import torch; torch.set_num_threads(22)
import runpy, sys
sys.argv = ['inference.py', '--source', '../tuned_mono.wav', '--target', '../assets/opencpop_ref5.wav',
            '--output', '../vc_out', '--diffusion-steps', '20', '--f0-condition', 'True',
            '--auto-f0-adjust', 'False', '--semi-tone-shift', '12', '--fp16', 'False',
            '--checkpoint', '../models/DiT_svc_v2.pth', '--config', '../models/config_svc_local.yml']
runpy.run_path('inference.py', run_name='__main__')"

# 最终混音（AI 人声 + 伴奏）
cd .. && uv run --no-project --with numpy --with soundfile --with scipy \
    --with pedalboard --with pyloudnorm mix_final.py <converted.wav> <accompaniment.wav> <out.m4a>
```

## 处理链细节

**修音准**：WORLD harvest 基频 → 音符分段（静音间隙 + 音高跳变）→ 每音符恒定比例移调吸附到目标音阶 → cheaptrick/d4c 保持共振峰与噪声成分 → 重合成。恒定比例缩放保留颤音深度（音分值不变）。

**自动伴奏**：不做节拍网格，直接贴着歌者音符走——每个和弦段在歌者起音瞬间触发弦乐铺底（加性锯波+低通+ADSR）与贝斯根音，歌者每个起音点触发低八度最近和弦音的八音盒拨弦。和弦选择 = 时值加权旋律匹配 + 功能和声转移先验（V→i 等）的 DP，结尾强制收主和弦。

**增强链**：高通 80Hz → 低架 250Hz(-3dB) → 峰值 3.5kHz(+3.5dB) → 高架 8kHz(+3dB) → 压缩(3:1) → 响度归一 -15 LUFS（成品混音母带 -14）→ 峰值保护 -1dBTP。

## 本机环境备忘（踩坑记录）

- **torch 2.4.0 多线程 BLAS 在本机输出 NaN**（≥2 线程必现，whisper/DiT 全炸），已锁定用 2.7.1
- ai-mirror 线上 Worker 版本落后于模板（缺 `x-repo-commit` 回传），hf_hub ≥0.28 无法直接走镜像下载 → `fetch_models.sh` 预填缓存 + `HF_HUB_OFFLINE=1` 离线运行；建议重新部署 Worker
- 大文件下载：HF 模型走 `https://dl.leige.online`（curl 断点续传），PyPI 大 wheel 走镜像 `?__host=files.pythonhosted.org`，小包走 `--index-url https://mirrors.aliyun.com/pypi/simple/`
- ffmpeg 已装（`D:/Download/ffmpeg-7.1-full_build/bin`）；本机 `python` 是商店占位符，一律走 uv

## 环境

- Windows 11，uv 管理 Python（分析/处理脚本 CPython 3.12/3.13，seed-vc 用 3.10 venv）
- 依赖：numpy / scipy / soundfile / pyworld / pedalboard / pyloudnorm / librosa（仅 seed-vc）/ torch 2.7.1+cpu（seed-vc）
- 无 NVIDIA GPU，歌声转换为 CPU 推理（RTF ≈ 50）
