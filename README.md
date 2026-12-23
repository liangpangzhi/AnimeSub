# AnimeSub 影视 AI 字幕生成器

面向日语动画与英语影视的**全本地离线**中文字幕生成工具。自动检测语音语种，先做语音识别，再按语种切换翻译提示词与质检规则，在视频同目录生成简体中文 `.zh.srt`，**不改动原视频文件**。

- 语种自动检测：Whisper 零样本检测（日语 `ja` / 英语 `en`），可强制指定
- 语音识别：faster-whisper（CTranslate2），VAD + 词级时间戳断句
- 翻译：llama.cpp Vulkan / CUDA 运行 Qwen2.5-14B（优先）或 7B / 3B
- 质检：假名、韩文、西里尔、拉丁字母残留检测与自动重译
- 术语表：按作品名自动套用日语 / 英语专名译名
- 模型管理：自定义导入本地 Whisper（CT2）与 GGUF 模型；内置 ModelScope 预设一键多线程断点续传下载
- 界面：全中文 Win11 简洁风（PySide6），自带极简「译」字科技风格图标

## 目录结构

```
AnimeSub/
├── app/
│   ├── main.py                 入口（CLI / GUI）
│   ├── animesub/               核心模块
│   │   ├── config.py           路径、版本与运行环境
│   │   ├── asr.py              PyAV 解码 + Whisper 语种检测/识别
│   │   ├── llm.py              llama-server 生命周期管理
│   │   ├── translator.py       分语种翻译与异常字符重译
│   │   ├── pipeline.py         任务编排与质检统计
│   │   ├── model_manager.py    模型导入、下载、配置持久化
│   │   ├── model_dialog.py     模型管理对话框
│   │   ├── gui.py / style.py   主界面与 QSS 样式
│   ├── glossary.json           日语作品术语表
│   ├── glossary_en.json        英语作品术语表
│   └── app.ico / app_icon.svg / app_icon.png
├── build_app.py                PyInstaller 打包脚本
├── make_icon.py                由 SVG 生成多尺寸 ICO / PNG
├── 使用说明.txt                面向最终用户的中文说明
└── requirements.txt            源码运行依赖
```

## 快速使用

### 方式一：直接使用打包好的 exe（推荐）

从 [Releases](https://github.com/liangpangzhi/AnimeSub/releases) 下载全部 7 个分卷 `AnimeSub_v1.2.0_core.7z.001` ～ `.007`（合计约 1.3 GB，含 `AnimeSub.exe`、`_internal`、`cuda`、`llama`、双语术语表与图标；不含 15 GB 模型），放在同一目录后用 [7-Zip](https://www.7-zip.org/) 打开 `.001` 解压，双击 `AnimeSub.exe`：

1. 首次运行点击「模型管理（导入 / 自动下载）」，下载 `asr:whisper-turbo` 与 `llm:qwen2.5-14b`（或更快的 `llm:qwen2.5-7b`），也可导入本机已有的 CT2 / GGUF 模型；
2. 若需完全离线部署，将已有 `models/` 文件夹复制到 `AnimeSub.exe` 同目录即可；
3. 在主界面拖入视频或文件夹，点击「开始生成字幕」，输出 `<视频名>.zh.srt` 到视频同目录。

无需安装 Python；模型就绪后主流程完全离线。

### 方式二：从源码运行

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python app/main.py --gui
```

源码模式需要自行准备运行资源，放在仓库根目录（或由环境变量 `ANIMESUB_HOME` 指定）：

- `models/whisper-turbo/`：faster-whisper CTranslate2 格式模型目录
- `models/qwen2.5-14b/` 或 `models/qwen2.5-7b/`：GGUF 翻译模型（多分片需完整）
- `llama/llama-server.exe`：llama.cpp 服务端
- `cuda/`：Windows 下 ctranslate2 所需的 CUDA / cuBLAS / cuDNN DLL（可选，CPU 可回退）

可由界面「模型管理」或命令行自动下载预设模型，避免手动摆放。

### 命令行

```bash
python app/main.py <视频或文件夹> [--lang auto|ja|en] [--out 目录] [--force]
python app/main.py --list-models
python app/main.py --import-asr <Whisper模型目录>
python app/main.py --import-llm <模型.gguf>
python app/main.py --download-model llm:qwen2.5-7b
python app/main.py --reset-models
```

模型选择保存在 `model_config.json`，重启后仍生效。预设下载源为 ModelScope：`asr:whisper-turbo`、`asr:whisper-small`、`llm:qwen2.5-14b`、`llm:qwen2.5-7b`、`llm:qwen2.5-3b`。

## 打包

```powershell
pip install -r requirements.txt
python make_icon.py      # 可选：重新生成图标
python build_app.py      # 输出到 dist/AnimeSub/
```

打包后将 `models/`、`llama/`、`cuda/` 与术语表放入 `dist/AnimeSub/` 即构成完整离线包。

## 术语表格式

`glossary.json` / `glossary_en.json` 为 JSON 对象，键为作品名（匹配文件路径或界面「作品名提示」），值为「原名→中文译名」分号分隔的字符串：

```json
{
  "作品名": "原文专名→中文译名；Another Name→另一个译名"
}
```

## 已知限制

- 完整离线包约 17 GB（含 14B 与 7B 翻译模型、Whisper Turbo 与运行库），因此模型不作为仓库文件提交。
- 推荐 Windows 10/11 x64 与 8 GB 及以上显存；CPU 模式可用但速度显著下降。
- 检测到非日语 / 英语原声时仅输出原文识别字幕供参考，不做误译。
- 「自动下载」需联网访问 ModelScope；已有模型时主流程完全离线。

## 许可证

MIT，见 [LICENSE](LICENSE)。
