"""Local model import / auto-download / activation management.

Configuration is persisted in <base>/model_config.json:
    {"asr_dir": "...", "llm_model": "...", "llama_exe": "..."}
`config.default_paths()` merges these overrides so every entry point (GUI, CLI,
pipeline) automatically uses the active models without extra wiring.
"""

import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request

from . import config

MS_REPO = "https://www.modelscope.cn/models/%s/resolve/master/%s"
MS_FILES_API = "https://www.modelscope.cn/api/v1/models/%s/repo/files?Revision=master"

# Curated, verified ModelScope presets. sizes are fetched from the API at download time.
PRESETS = {
    "asr": [
        {
            "id": "whisper-turbo",
            "name": "Whisper large-v3-turbo（CT2，推荐）",
            "repo": "pengzhendong/faster-whisper-large-v3-turbo",
            "files": ["config.json", "model.bin", "preprocessor_config.json", "tokenizer.json", "vocabulary.json"],
            "dest": "whisper-turbo",
            "approx": "约 1.6 GB",
        },
        {
            "id": "whisper-small",
            "name": "Whisper small（CT2，低显存/CPU 快）",
            "repo": "pengzhendong/faster-whisper-small",
            "files": ["config.json", "model.bin", "tokenizer.json"],
            "dest": "whisper-small",
            "approx": "约 0.5 GB",
        },
    ],
    "llm": [
        {
            "id": "qwen2.5-14b",
            "name": "Qwen2.5-14B-Instruct Q4_K_M（质量最佳）",
            "repo": "Qwen/Qwen2.5-14B-Instruct-GGUF",
            "files": [
                "qwen2.5-14b-instruct-q4_k_m-00001-of-00003.gguf",
                "qwen2.5-14b-instruct-q4_k_m-00002-of-00003.gguf",
                "qwen2.5-14b-instruct-q4_k_m-00003-of-00003.gguf",
            ],
            "dest": "qwen2.5-14b",
            "approx": "约 9.0 GB",
        },
        {
            "id": "qwen2.5-7b",
            "name": "Qwen2.5-7B-Instruct Q4_K_M（均衡）",
            "repo": "Qwen/Qwen2.5-7B-Instruct-GGUF",
            "files": [
                "qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf",
                "qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf",
            ],
            "dest": "qwen2.5-7b",
            "approx": "约 4.4 GB",
        },
        {
            "id": "qwen2.5-3b",
            "name": "Qwen2.5-3B-Instruct Q4_K_M（轻量/低显存）",
            "repo": "Qwen/Qwen2.5-3B-Instruct-GGUF",
            "files": ["qwen2.5-3b-instruct-q4_k_m.gguf"],
            "dest": "qwen2.5-3b",
            "approx": "约 2.1 GB",
        },
    ],
}

SHARD_RE = re.compile(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$", re.I)


def config_path(base=None):
    return os.path.join(config.app_base() if base is None else base, "model_config.json")


def load_config(base=None):
    p = config_path(base)
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        return {k: str(v) for k, v in d.items() if str(v or "").strip()} if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_config(cfg, base=None):
    p = config_path(base)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)
    return p


def set_active(kind, path, base=None):
    """kind: 'asr' (directory) or 'llm' (gguf file path)."""
    cfg = load_config(base)
    cfg["asr_dir" if kind == "asr" else "llm_model"] = os.path.abspath(path)
    save_config(cfg, base)
    return cfg


def reset_defaults(base=None):
    p = config_path(base)
    if os.path.isfile(p):
        os.remove(p)
    return load_config(base)


def validate_asr_dir(path):
    if not path or not os.path.isdir(path):
        return False, "目录不存在"
    if not (os.path.isfile(os.path.join(path, "model.bin")) or os.path.isfile(os.path.join(path, "model.safetensors"))):
        return False, "缺少 CTranslate2 权重文件（model.bin / model.safetensors）"
    if not os.path.isfile(os.path.join(path, "config.json")):
        return False, "缺少 config.json"
    if not any(os.path.isfile(os.path.join(path, n)) for n in ("tokenizer.json", "vocabulary.json", "vocabulary.txt")):
        return False, "缺少词表文件（tokenizer.json / vocabulary.json / vocabulary.txt）"
    return True, "有效"


def validate_llm_file(path):
    if not path or not os.path.isfile(path):
        return False, "文件不存在"
    if not path.lower().endswith(".gguf"):
        return False, "不是 .gguf 格式的模型文件"
    try:
        with open(path, "rb") as f:
            if f.read(4) != b"GGUF":
                return False, "文件头不是 GGUF 格式"
    except Exception as ex:
        return False, "读取失败：%s" % ex
    if os.path.getsize(path) < 100 * 1024 * 1024:
        return False, "文件过小，可能不是完整模型"
    d = os.path.dirname(path)
    m = SHARD_RE.match(os.path.basename(path))
    if m:
        prefix, n, total = m.group(1), int(m.group(2)), int(m.group(3))
        missing = []
        for i in range(1, total + 1):
            name = "%s-%05d-of-%05d.gguf" % (prefix, i, total)
            if not os.path.isfile(os.path.join(d, name)):
                missing.append(name)
        if missing:
            return False, "缺少分片：%s" % "、".join(missing[:3])
    return True, "有效"


def find_llm_in_dir(d):
    """Pick the first shard (or single GGUF) from a directory, preferring complete sets."""
    if not d or not os.path.isdir(d):
        return ""
    ggufs = [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.lower().endswith(".gguf")]
    if not ggufs:
        return ""
    for p in ggufs:
        ok, _ = validate_llm_file(p)
        if ok:
            return p
    return ggufs[0]


def _safe_name(s):
    s = re.sub(r"[^\w\u4e00-\u9fff\-]+", "_", s).strip("_")
    return s[:64] or "model"


def _unique_dir(parent, name):
    base = os.path.join(parent, name)
    if not os.path.exists(base):
        return base
    for i in range(2, 100):
        p = "%s_%d" % (base, i)
        if not os.path.exists(p):
            return p
    return base


def _copy_progress(src, dst, on_progress=None):
    total = os.path.getsize(src)
    done = 0
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        while True:
            b = fi.read(4 * 1024 * 1024)
            if not b:
                break
            fo.write(b)
            done += len(b)
            if on_progress:
                on_progress(done, total, os.path.basename(dst))
    return total


def import_asr(folder, base=None, copy=True, on_log=None, on_progress=None):
    """Import a local CTranslate2 Whisper model directory and activate it."""
    log = on_log or (lambda m: None)
    base = base or config.app_base()
    ok, why = validate_asr_dir(folder)
    if not ok:
        raise ValueError("语音识别模型校验失败：%s" % why)
    folder = os.path.abspath(folder)
    if copy:
        dest = _unique_dir(os.path.join(base, "models", "imported"), _safe_name(os.path.basename(folder)))
        os.makedirs(dest, exist_ok=True)
        log("正在导入语音识别模型到 %s …" % dest)
        for name in sorted(os.listdir(folder)):
            sp = os.path.join(folder, name)
            if os.path.isfile(sp):
                _copy_progress(sp, os.path.join(dest, name), on_progress)
        folder = dest
    set_active("asr", folder, base)
    log("已启用语音识别模型：%s" % folder)
    return folder


def import_llm(file_path, base=None, copy=True, on_log=None, on_progress=None):
    """Import a local GGUF file (plus all its shards) and activate it."""
    log = on_log or (lambda m: None)
    base = base or config.app_base()
    ok, why = validate_llm_file(file_path)
    if not ok:
        raise ValueError("翻译模型校验失败：%s" % why)
    file_path = os.path.abspath(file_path)
    if copy:
        d = os.path.dirname(file_path)
        m = SHARD_RE.match(os.path.basename(file_path))
        shards = []
        if m:
            prefix, total = m.group(1), int(m.group(3))
            for i in range(1, total + 1):
                shards.append("%s-%05d-of-%05d.gguf" % (prefix, i, total))
        else:
            shards = [os.path.basename(file_path)]
        dest = _unique_dir(os.path.join(base, "models", "imported_llm"), _safe_name(os.path.splitext(shards[0])[0]))
        os.makedirs(dest, exist_ok=True)
        log("正在导入翻译模型（%d 个文件）到 %s …" % (len(shards), dest))
        for name in shards:
            sp = os.path.join(d, name)
            if os.path.isfile(sp):
                _copy_progress(sp, os.path.join(dest, name), on_progress)
        file_path = os.path.join(dest, shards[0])
    set_active("llm", file_path, base)
    log("已启用翻译模型：%s" % file_path)
    return file_path


def _http_get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def remote_files(preset):
    """Return {filename: size} for a preset via the ModelScope files API."""
    try:
        d = _http_get_json(MS_FILES_API % preset["repo"])
        entries = (d.get("Data") or {}).get("Files") or []
        sizes = {str(f.get("Path") or f.get("Name")): int(f.get("Size") or 0) for f in entries}
        return {fn: sizes.get(fn, 0) for fn in preset["files"]}
    except Exception:
        return {}


def remote_size(url):
    req = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        cr = r.headers.get("Content-Range") or ""
        if "/" in cr:
            return int(cr.split("/")[-1])
        return int(r.headers.get("Content-Length") or 0)


def _download_file(url, out, expected_size, on_progress, should_stop, threads=6, chunk=16 * 1024 * 1024):
    """Multi-threaded chunked download with resume; progress is (done_bytes, total_bytes, filename)."""
    if expected_size <= 0:
        expected_size = remote_size(url)
    if expected_size <= 0:
        raise RuntimeError("无法获取文件大小：%s" % url)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    final = url
    try:
        req = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            final = r.geturl()
            cr = r.headers.get("Content-Range") or ""
            if "/" in cr:
                expected_size = int(cr.split("/")[-1])
    except Exception:
        pass
    if os.path.isfile(out) and os.path.getsize(out) == expected_size:
        if on_progress:
            on_progress(expected_size, expected_size, os.path.basename(out))
        return
    parts = [(s, min(s + chunk - 1, expected_size - 1)) for s in range(0, expected_size, chunk)]
    part_paths = ["%s.p%05d" % (out, i) for i in range(len(parts))]
    done_bytes = [0]
    lock = threading.Lock()
    stop_flag = [False]
    errs = []

    def worker(i):
        s, e = parts[i]
        want = e - s + 1
        pp = part_paths[i]
        if os.path.isfile(pp) and os.path.getsize(pp) == want:
            with lock:
                done_bytes[0] += want
                if on_progress:
                    on_progress(done_bytes[0], expected_size, os.path.basename(out))
            return
        for attempt in range(6):
            if (should_stop and should_stop()) or stop_flag[0]:
                return
            try:
                rq = urllib.request.Request(final, headers={"Range": "bytes=%d-%d" % (s, e), "User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(rq, timeout=60) as r:
                    buf = bytearray()
                    while len(buf) < want:
                        if should_stop and should_stop():
                            return
                        b = r.read(262144)
                        if not b:
                            break
                        buf.extend(b)
                if len(buf) != want:
                    raise IOError("短读取 %d/%d" % (len(buf), want))
                tmp = pp + ".tmp"
                with open(tmp, "wb") as f:
                    f.write(buf)
                os.replace(tmp, pp)
                with lock:
                    done_bytes[0] += want
                    if on_progress:
                        on_progress(done_bytes[0], expected_size, os.path.basename(out))
                return
            except Exception as ex:
                if attempt == 5:
                    with lock:
                        errs.append("%s 分片 %d/%d 下载失败：%s" % (os.path.basename(out), i + 1, len(parts), ex))
                    stop_flag[0] = True
                else:
                    time.sleep(2 + attempt)
        if should_stop and should_stop():
            return

    ths = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(len(parts))]
    for t in ths:
        t.start()
    for t in ths:
        t.join()
    if errs:
        raise RuntimeError(errs[0])
    if should_stop and should_stop():
        raise InterruptedError("下载已取消")
    tmp = out + ".assembling"
    with open(tmp, "wb") as fo:
        for pp in part_paths:
            with open(pp, "rb") as fi:
                shutil.copyfileobj(fi, fo, 4 * 1024 * 1024)
    if expected_size and os.path.getsize(tmp) != expected_size:
        os.remove(tmp)
        raise RuntimeError("合并后文件大小不符：%s" % out)
    os.replace(tmp, out)
    for pp in part_paths:
        try:
            os.remove(pp)
        except OSError:
            pass


def download_preset(kind, preset_id, base=None, on_log=None, on_progress=None, should_stop=None, threads=6):
    """Download a preset model and activate it. on_progress(done, total, label)."""
    log = on_log or (lambda m: None)
    base = base or config.app_base()
    presets = PRESETS.get(kind, [])
    p = next((x for x in presets if x["id"] == preset_id), None)
    if p is None:
        raise ValueError("未知模型预设：%s / %s" % (kind, preset_id))
    dest = os.path.join(base, "models", p["dest"])
    os.makedirs(dest, exist_ok=True)
    sizes = remote_files(p)
    log("开始下载模型：%s → %s" % (p["name"], dest))
    for idx, fn in enumerate(p["files"], 1):
        if should_stop and should_stop():
            raise InterruptedError("下载已取消")
        url = MS_REPO % (p["repo"], fn)
        out = os.path.join(dest, fn)
        label = "%s (%d/%d)" % (p["name"], idx, len(p["files"]))

        def prog(done, total, _fn, _label=label):
            if on_progress:
                on_progress(done, total, _label)

        _download_file(url, out, sizes.get(fn, 0), prog, should_stop, threads=threads)
    if kind == "asr":
        ok, why = validate_asr_dir(dest)
        if not ok:
            raise RuntimeError("下载后模型校验失败：%s" % why)
        set_active("asr", dest, base)
        log("模型下载完成并已启用：%s" % dest)
        return dest
    first = find_llm_in_dir(dest)
    ok, why = validate_llm_file(first)
    if not ok:
        raise RuntimeError("下载后模型校验失败：%s" % why)
    set_active("llm", first, base)
    log("模型下载完成并已启用：%s" % first)
    return first


def describe_active(base=None):
    """Return status dict for the active ASR / LLM models."""
    base = base or config.app_base()
    paths = config.default_paths(base)
    cfg = load_config(base)
    aw, aw_why = validate_asr_dir(paths["whisper_model"])
    lw, lw_why = validate_llm_file(paths["llm_model"]) if paths["llm_model"] else (False, "未找到翻译模型")
    return {
        "asr": paths["whisper_model"],
        "asr_ok": aw,
        "asr_note": aw_why,
        "asr_custom": bool(cfg.get("asr_dir")),
        "llm": paths["llm_model"],
        "llm_ok": lw,
        "llm_note": lw_why,
        "llm_custom": bool(cfg.get("llm_model")),
        "llama_exe": paths["llama_exe"],
    }
