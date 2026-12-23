"""将 AnimeSub 源码打包为 Windows 独立可执行程序（onedir）。

打包完成后，请把模型目录（models/、llama/、cuda/）放入输出目录，
或直接运行 AnimeSub.exe 的“模型管理”自动下载所需模型。
"""
import os
import shutil
import PyInstaller.__main__

WORK = os.path.dirname(os.path.abspath(__file__))
os.chdir(WORK)

DIST = os.environ.get("ANIMESUB_DISTPATH", os.path.join(WORK, "dist"))
args = [
    "--noconfirm",
    "--clean",
    "--name", "AnimeSub",
    "--console",
    "--distpath", DIST,
    "--workpath", os.path.join(WORK, "build_pyi"),
    "--specpath", os.path.join(WORK, "build_pyi"),
    "--icon", os.path.join(WORK, "app", "app.ico"),
    "--add-data", os.path.join(WORK, "app", "app.ico") + os.pathsep + ".",
    "--paths", os.path.join(WORK, "app"),
    "--collect-all", "ctranslate2",
    "--collect-all", "faster_whisper",
    "--collect-all", "av",
    "--hidden-import", "onnxruntime",
    "--hidden-import", "tokenizers",
    "--hidden-import", "av.audio.resampler",
    "--hidden-import", "av.audio.fifo",
    os.path.join(WORK, "app", "main.py"),
]
PyInstaller.__main__.run(args)

out_dir = os.path.join(DIST, "AnimeSub")
for name in ("app.ico", "app_icon.png", "glossary.json", "glossary_en.json", "使用说明.txt"):
    src = os.path.join(WORK, "app", name) if name.startswith("app.") or name.startswith("glossary") else os.path.join(WORK, name)
    if os.path.isfile(src):
        shutil.copy2(src, os.path.join(out_dir, name))
print("构建完成：", out_dir)
