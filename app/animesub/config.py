import os
import sys
import glob
import tempfile


APP_NAME = "AnimeSub"
APP_TITLE = "AnimeSub 影视 AI 字幕生成器（日语 / 英语）"
APP_VERSION = "1.2.0"

VIDEO_EXTS = {
    ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".m4v", ".ts", ".webm",
    ".rmvb", ".rm", ".mpg", ".mpeg", ".vob", ".m2ts", ".divx", ".3gp",
    ".f4v", ".asf", ".ogm", ".ogv", ".dat", ".mts",
}


def app_base():
    """Directory that holds models/, llama/, cuda/, glossary.json next to the exe."""
    env = os.environ.get("ANIMESUB_HOME")
    if env:
        return os.path.abspath(env)
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # dev layout: <work>/app/animesub/config.py -> <work>
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def icon_path(base=None):
    base = base or app_base()
    for p in (os.path.join(base, "app.ico"), os.path.join(base, "app", "app.ico")):
        if os.path.isfile(p):
            return p
    return ""


def cache_dir():
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    d = os.path.join(root, APP_NAME, "cache")
    os.makedirs(d, exist_ok=True)
    return d


def cuda_dll_dirs(base):
    """Return directories with cuBLAS / cuDNN / CUDA runtime DLLs (bundled 'cuda' folder, or dev venv)."""
    dirs = []
    cuda_root = os.path.join(base, "cuda")
    for sub in ("cublas", "cudnn", "cuda_runtime"):
        d = os.path.join(cuda_root, sub)
        if os.path.isdir(d):
            dirs.append(d)
    if not dirs and not getattr(sys, "frozen", False):
        # development fallback: nvidia wheels inside asr_venv
        work = base
        for sub in ("cublas", "cudnn", "cuda_runtime"):
            d = os.path.join(work, "asr_venv", "Lib", "site-packages", "nvidia", sub, "bin")
            if os.path.isdir(d):
                dirs.append(d)
    return dirs


def setup_runtime_env(base):
    """Make bundled CUDA DLLs discoverable before ctranslate2 / faster_whisper are imported."""
    dirs = cuda_dll_dirs(base)
    for d in dirs:
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
        try:
            os.add_dll_directory(d)
        except Exception:
            pass
    return dirs


def find_llm_model(base):
    """Pick the GGUF model file (first shard) for llama-server."""
    mdir = os.path.join(base, "models")
    preferred = ("qwen2.5-14b", "qwen2.5-7b", "qwen2.5-3b", "qwen3-4b")
    for name in preferred:
        d = os.path.join(mdir, name)
        for g in sorted(glob.glob(os.path.join(d, "*.gguf"))):
            if "00002-of-" in os.path.basename(g):
                continue
            return g
    for g in sorted(glob.glob(os.path.join(mdir, "*", "*.gguf"))):
        if "00002-of-" in os.path.basename(g):
            continue
        return g
    return ""


def default_paths(base=None):
    """Resolve bundled defaults, overlaid by user selections in model_config.json."""
    base = base or app_base()
    paths = {
        "base": base,
        "whisper_model": os.path.join(base, "models", "whisper-turbo"),
        "llm_model": find_llm_model(base),
        "llama_exe": os.path.join(base, "llama", "llama-server.exe"),
        "glossary": os.path.join(base, "glossary.json"),
        "glossary_en": os.path.join(base, "glossary_en.json"),
        "cache": cache_dir(),
    }
    try:
        from . import model_manager
        cfg = model_manager.load_config(base)
        if cfg.get("asr_dir") and os.path.isdir(cfg["asr_dir"]):
            paths["whisper_model"] = cfg["asr_dir"]
        if cfg.get("llm_model") and os.path.isfile(cfg["llm_model"]):
            paths["llm_model"] = cfg["llm_model"]
        if cfg.get("llama_exe") and os.path.isfile(cfg["llama_exe"]):
            paths["llama_exe"] = cfg["llama_exe"]
    except Exception:
        pass
    return paths
