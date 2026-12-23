import argparse
import os
import sys
import time


def _hide_console():
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        try:
            import ctypes
            hwnd = ctypes.windll.kernel32.GetConsoleWindow()
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 0)
        except Exception:
            pass


def run_gui():
    _hide_console()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtGui import QFont, QIcon
    from animesub import config
    from animesub.gui import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("AnimeSub")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    ico = config.icon_path()
    if ico:
        app.setWindowIcon(QIcon(ico))
    win = MainWindow()
    win.show()
    return app.exec()


def build_parser():
    from animesub import config

    p = argparse.ArgumentParser(
        prog="AnimeSub",
        description="AnimeSub 影视 AI 字幕生成器（日语 / 英语）：自动检测语种，本地离线生成简体中文 .zh.srt。不带参数启动图形界面。",
    )
    p.add_argument("inputs", nargs="*", help="视频文件或文件夹")
    p.add_argument("--gui", action="store_true", help="强制打开图形界面")
    p.add_argument("--version", action="version", version="AnimeSub " + config.APP_VERSION)
    p.add_argument("--lang", choices=["auto", "ja", "en"], default="auto", help="语音语种：auto 自动检测（默认）/ ja 日语 / en 英语")
    p.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto", help="识别计算设备：auto / cuda / cpu")
    p.add_argument("--force", action="store_true", help="覆盖已有 .zh.srt")
    p.add_argument("--out", default="", help="输出目录（默认写在视频同目录）")
    p.add_argument("--work", default="", help="作品名提示（用于匹配术语表）")
    p.add_argument("--glossary", default="", help="自定义术语表 JSON 路径")
    p.add_argument("--workers", type=int, default=4, help="翻译并发数（1-8，默认 4）")
    p.add_argument("--keep-cache", action="store_true", help="保留语音识别缓存")
    p.add_argument("--asr-prompt", default="", help="覆盖语音识别初始提示词")
    p.add_argument("--no-recursive", action="store_true", help="不递归处理子文件夹")
    p.add_argument("--no-pause", action="store_true", help="结束后不等待回车")

    g = p.add_argument_group("模型管理（不传视频文件亦可单独使用）")
    g.add_argument("--whisper-model", default="", help="临时指定 Whisper（CT2）模型目录")
    g.add_argument("--llm-model", default="", help="临时指定 GGUF 翻译模型文件")
    g.add_argument("--llama-exe", default="", help="临时指定 llama-server 程序路径")
    g.add_argument("--import-asr", default="", help="导入并启用本地 Whisper 模型目录")
    g.add_argument("--import-llm", default="", help="导入并启用本地 GGUF 模型文件")
    g.add_argument("--download-model", default="", help="自动下载预设，如 asr:whisper-turbo、llm:qwen2.5-7b")
    g.add_argument("--list-models", action="store_true", help="列出可下载预设及当前模型状态")
    g.add_argument("--reset-models", action="store_true", help="恢复默认模型配置")
    return p


def _model_commands(args):
    from animesub import config, model_manager

    if args.list_models:
        st = model_manager.describe_active()
        print("当前生效模型：")
        print("  语音识别：%s [%s]" % (st["asr"], "已就绪" if st["asr_ok"] else "缺失：" + st["asr_note"]))
        print("  翻译模型：%s [%s]" % (st["llm"], "已就绪" if st["llm_ok"] else "缺失：" + st["llm_note"]))
        print("\n可自动下载预设（ModelScope）：")
        for kind, label in (("asr", "语音识别"), ("llm", "翻译")):
            for x in model_manager.PRESETS[kind]:
                print("  %s:%s  %s  %s" % (kind, x["id"], x["name"], x["approx"]))
        return 0
    if args.reset_models:
        model_manager.reset_defaults()
        print("已恢复默认模型配置。")
        return 0
    if args.import_asr:
        p = model_manager.import_asr(args.import_asr, copy=True, on_log=print)
        print("已导入并启用语音识别模型：%s" % p)
        return 0
    if args.import_llm:
        p = model_manager.import_llm(args.import_llm, copy=True, on_log=print)
        print("已导入并启用翻译模型：%s" % p)
        return 0
    if args.download_model:
        if ":" not in args.download_model:
            print("格式错误，应为 <asr|llm>:<预设ID>，例如 llm:qwen2.5-7b")
            return 2
        kind, pid = args.download_model.split(":", 1)
        p = model_manager.download_preset(kind.strip(), pid.strip(), on_log=print,
                                          on_progress=lambda d, t, label: None)
        print("已下载并启用：%s" % p)
        return 0
    return None


def main():
    argv = sys.argv[1:]
    if not argv or "--gui" in argv:
        return run_gui()

    parser = build_parser()
    args = parser.parse_args(argv)

    rc = _model_commands(args)
    if rc is not None:
        return rc
    if not args.inputs:
        parser.print_help()
        return 2

    from animesub.pipeline import Options, run_pipeline, summarize

    opt = Options(
        lang=args.lang,
        device=args.device,
        force=args.force,
        recursive=not args.no_recursive,
        out_dir=args.out,
        work=args.work,
        glossary=args.glossary,
        keep_cache=args.keep_cache,
        llm_parallel=max(1, min(8, args.workers)),
        asr_prompt=args.asr_prompt,
        whisper_model=args.whisper_model,
        llm_model=args.llm_model,
        llama_exe=args.llama_exe,
    )
    t0 = time.time()
    reports = run_pipeline(args.inputs, opt, on_log=lambda m: print(m, flush=True))
    c = summarize(reports)
    print("")
    print("==== 处理汇总 ====")
    print("成功=%d  字幕行=%d  跳过=%d  无对白=%d  非日/英未译=%d  失败=%d  已取消=%d  用时=%.1fs" % (
        c.get("ok", 0), c.get("lines", 0), c.get("skipped", 0), c.get("no_speech", 0),
        c.get("non_ja", 0), c.get("failed", 0), c.get("cancelled", 0), time.time() - t0))
    for r in reports:
        if r.get("status") in ("failed", "non_ja", "no_speech"):
            print("  [%s] %s : %s" % (r.get("status"), os.path.basename(r.get("video", "")), r.get("note", "")))

    rc = 0 if c.get("failed", 0) == 0 else 1
    if getattr(sys, "frozen", False) and not args.no_pause:
        try:
            if sys.stdin and sys.stdin.isatty():
                input("按回车键退出...")
        except Exception:
            pass
    return rc


if __name__ == "__main__":
    sys.exit(main())
