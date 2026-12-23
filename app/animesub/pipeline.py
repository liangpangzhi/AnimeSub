import gc
import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from . import asr, config, llm, translator

HALLU_RE = re.compile(
    r"^(ご視聴ありがとうございました|ご視聴いただきありがとうございました|チャンネル登録|高評価お願いします)[。！!]?$"
)
EN_HALLU_RE = re.compile(
    r"^(thank you( so much)? for watching[.!]?|thanks for watching[.!]?|please subscribe.*|subtitles? by .*)$", re.I
)


def _is_hallu(text, lang="ja"):
    t = str(text or "").strip()
    if HALLU_RE.match(t):
        return True
    if str(lang).lower().startswith("en") and EN_HALLU_RE.match(t):
        return True
    return False


@dataclass
class Options:
    base: str = ""
    lang: str = "auto"          # "auto" (detect Japanese/English), or force "ja" / "en"
    device: str = "auto"        # auto / cuda / cpu
    force: bool = False         # overwrite existing .zh.srt
    recursive: bool = True      # recurse into sub-folders
    out_dir: str = ""           # default: alongside each video
    work: str = ""              # work title hint (used for prompt + glossary match)
    glossary: str = ""          # default: <base>/glossary.json
    keep_cache: bool = False
    llm_parallel: int = 4
    llm_ngl: int = 99
    llm_ctx: int = 16384
    llm_threads: int = 0
    asr_prompt: str = ""
    whisper_model: str = ""
    llm_model: str = ""
    llama_exe: str = ""


def natural_key(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def collect_videos(inputs, recursive=True, on_log=None):
    log = on_log or (lambda m: None)
    out = []
    seen = set()

    def add(p):
        ap = os.path.abspath(p)
        key = os.path.normcase(ap)
        if key not in seen:
            seen.add(key)
            out.append(ap)

    for p in inputs:
        p = os.path.abspath(os.path.expanduser(p))
        if os.path.isdir(p):
            if recursive:
                for root, dirs, files in os.walk(p):
                    dirs[:] = sorted(
                        [d for d in dirs if not d.startswith(".") and d.lower() not in ("$recycle.bin", "system volume information")],
                        key=natural_key,
                    )
                    for f in sorted(files, key=natural_key):
                        if os.path.splitext(f)[1].lower() in config.VIDEO_EXTS:
                            add(os.path.join(root, f))
            else:
                for f in sorted(os.listdir(p), key=natural_key):
                    fp = os.path.join(p, f)
                    if os.path.isfile(fp) and os.path.splitext(f)[1].lower() in config.VIDEO_EXTS:
                        add(fp)
        elif os.path.isfile(p):
            if os.path.splitext(p)[1].lower() in config.VIDEO_EXTS:
                add(p)
            else:
                log("忽略非视频文件：%s" % p)
        else:
            log("路径不存在，已忽略：%s" % p)
    return out


def load_glossary(path, on_log=None):
    log = on_log or (lambda m: None)
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("JSON 顶层必须是 作品名 -> 术语对照 的对象")
        return {str(k): str(v) for k, v in d.items() if str(k).strip()}
    except Exception as ex:
        log("术语表读取失败（已忽略）：%s" % ex)
        return {}


def match_glossary(entries, video_path, work_hint=""):
    """Find glossary entries whose key appears in the work hint or video path."""
    hay = ((work_hint or "") + " " + video_path).lower()
    keys = []
    pairs = []
    for k, v in entries.items():
        if k.lower() in hay:
            keys.append(k)
            pairs.append("%s→%s" % (k, v))
    label = work_hint.strip() or (keys[0] if keys else "")
    return label, "；".join(pairs)


def _cache_key(video):
    st = os.stat(video)
    raw = "%s|%d|%d" % (os.path.normcase(os.path.abspath(video)), st.st_size, int(st.st_mtime))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _write_atomic(path, data_bytes):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    tmp = path + ".animesub.tmp"
    with open(tmp, "wb") as f:
        f.write(data_bytes)
    os.replace(tmp, path)


def _start_llm_server(exe, model, log_path, opt, log):
    ng0 = opt.llm_ngl
    if "14b" in os.path.basename(model or "").lower() and ng0 > 36:
        ng0 = 32  # larger model: keep some layers on CPU for 8 GB cards
    configs = [(opt.llm_ctx, opt.llm_parallel, ng0)]
    if configs[0] != (8192, 2, 0):
        configs.append((8192, 2, 0))
    last_err = None
    for i, (ctx, par, ng) in enumerate(configs):
        s = llm.LlamaServer(exe, model, log_path, threads=opt.llm_threads or 0,
                            ctx=ctx, parallel=par, ngpu=ng, log=log)
        try:
            port = s.start(timeout=300)
            if i > 0:
                log("翻译引擎已用低显存/CPU 配置启动（ctx=%d, parallel=%d, gpu_layers=%d）" % (ctx, par, ng))
            return s, port
        except Exception as ex:
            last_err = ex
            log("翻译引擎启动配置（ctx=%d, parallel=%d, gpu_layers=%d）失败：%s" % (ctx, par, ng, str(ex).splitlines()[0]))
            s.stop()
    raise RuntimeError(str(last_err))


def run_pipeline(inputs, opt=None, on_log=None, on_progress=None, should_stop=None):
    """Process videos: ASR (phase 1) then translation (phase 2). Returns list of report dicts."""
    opt = opt or Options()
    log = on_log or (lambda m: print(m, flush=True))
    _prog_lock = threading.Lock()

    def progress(stage, done, total, name="", sub=0.0):
        if on_progress:
            with _prog_lock:
                try:
                    on_progress(stage, done, total, name, sub)
                except Exception:
                    pass

    base = os.path.abspath(opt.base) if opt.base else config.app_base()
    config.setup_runtime_env(base)
    paths = config.default_paths(base)
    whisper_dir = opt.whisper_model or paths["whisper_model"]
    llm_model = opt.llm_model or paths["llm_model"]
    llama_exe = opt.llama_exe or paths["llama_exe"]
    glossary_path = opt.glossary or paths["glossary"]
    cdir = paths["cache"]

    reports = []
    videos = collect_videos(inputs, recursive=opt.recursive, on_log=log)
    if not videos:
        log("未找到可处理的视频文件（支持 mkv/mp4/avi/mov/rmvb/ts 等常见格式）。")
        return reports
    log("共发现 %d 个视频文件。" % len(videos))

    pending = []
    for v in videos:
        stem = os.path.splitext(os.path.basename(v))[0]
        if opt.out_dir:
            target = os.path.join(os.path.abspath(opt.out_dir), stem + ".zh.srt")
        else:
            target = os.path.join(os.path.dirname(v), stem + ".zh.srt")
        if os.path.isfile(target) and os.path.getsize(target) > 0 and not opt.force:
            reports.append({"video": v, "target": target, "status": "skipped", "lines": 0,
                            "no_cjk": 0, "kana": 0, "sec": 0.0, "note": "已存在字幕（未覆盖）"})
            log("跳过（已有字幕）：%s" % os.path.basename(target))
            continue
        pending.append({"video": v, "target": target, "asr": None,
                        "status": "pending", "lines": 0, "no_cjk": 0, "kana": 0,
                        "sec": 0.0, "note": ""})
    if not pending:
        log("所有视频都已有中文字幕，无需处理。如需重译请勾选“覆盖已有字幕”或加 --force。")
        return reports

    # ---------------- Phase 1: ASR ----------------
    log("阶段 1/2：语音识别（%d 个视频，语言=%s，设备=%s）…" % (len(pending), opt.lang, opt.device))
    progress(1, 0, len(pending), "", 0.0)
    engine = None
    try:
        engine = asr.AsrEngine(whisper_dir, device=opt.device, log=log)
    except Exception as ex:
        log("语音识别引擎初始化失败：%s" % ex)
        for it in pending:
            it["status"] = "failed"
            it["note"] = "语音识别引擎初始化失败：%s" % ex
        for it in pending:
            reports.append({k: it[k] for k in ("video", "target", "status", "lines", "no_cjk", "kana", "sec", "note")})
        return reports

    cancelled = False
    total = len(pending)
    for k, it in enumerate(pending):
        if should_stop and should_stop():
            cancelled = True
            log("已停止。")
            break
        v = it["video"]
        name = os.path.basename(v)
        t0 = time.time()
        cache_fp = os.path.join(cdir, _cache_key(v) + ".asr.json")
        rec = None
        if os.path.isfile(cache_fp):
            try:
                with open(cache_fp, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if d.get("video") == v and isinstance(d.get("lines"), list):
                    rec = d
                    log("使用缓存识别结果：%s" % name)
            except Exception:
                rec = None
        if rec is None:
            progress(1, k, total, name, 0.0)
            try:
                def sub(f, _k=k, _name=name):
                    progress(1, _k, total, _name, f)
                lines, detected, dur = engine.transcribe(v, language=opt.lang,
                                                         prompt=opt.asr_prompt or None, progress=sub)
                rec = {"video": v, "lines": lines, "lang": detected, "lang_forced": opt.lang,
                       "dur": round(dur, 1), "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
                _write_atomic(cache_fp, json.dumps(rec, ensure_ascii=False).encode("utf-8"))
            except Exception as ex:
                it["status"] = "failed"
                it["note"] = "语音识别失败：%s" % ex
                it["sec"] = round(time.time() - t0, 1)
                log("ERR 识别失败 [%d/%d] %s：%s" % (k + 1, total, name, ex))
                progress(1, k + 1, total, name, 1.0)
                continue
        it["asr"] = rec
        it["sec"] = round(time.time() - t0, 1)
        log("识别完成 [%d/%d] %s：%d 行，语言=%s，用时 %.0fs" % (k + 1, total, name, len(rec["lines"]), rec["lang"], time.time() - t0))
        progress(1, k + 1, total, name, 1.0)

    try:
        engine.close()
    except Exception:
        pass
    engine = None
    gc.collect()
    time.sleep(0.5)

    # ---------------- Phase 2: Translate ----------------
    todo = []
    for it in pending:
        if it["status"] == "failed":
            continue
        rec = it.get("asr")
        if rec is None:
            continue
        dlang = asr.norm_lang(rec.get("lang") or opt.lang)
        it["lang"] = dlang
        lines = [l for l in rec["lines"] if not _is_hallu(l.get("ja", ""), dlang)]
        it["lines_f"] = lines
        if not lines:
            it["status"] = "no_speech"
            it["note"] = "未识别到对白（纯音乐/无对白）"
            log("无对白，跳过翻译：%s" % os.path.basename(it["video"]))
            continue
        if dlang not in ("ja", "en"):
            # neither Japanese nor English: output original-language transcription for reference
            try:
                srt = translator.build_source_srt(lines)
                _write_atomic(it["target"], srt.encode("utf-8"))
                it["status"] = "non_ja"
                it["note"] = "检测到非日语/英语原声（%s），未翻译；已输出原文识别字幕" % dlang
                it["lines"] = len(lines)
                log("非日语/英语原声（%s），仅输出原文识别：%s" % (dlang, os.path.basename(it["target"])))
            except Exception as ex:
                it["status"] = "failed"
                it["note"] = "写入原文识别字幕失败：%s" % ex
            continue
        todo.append(it)

    glossary_ja = load_glossary(glossary_path, log)
    glossary_en_path = os.path.join(os.path.dirname(os.path.abspath(glossary_path)), "glossary_en.json")
    glossary_en = load_glossary(glossary_en_path, log)
    glossary = dict(glossary_ja)
    glossary.update(glossary_en)
    if glossary:
        log("已加载术语表：%s（%d 个作品）+ %s（%d 个作品）" % (
            os.path.basename(glossary_path), len(glossary_ja),
            os.path.basename(glossary_en_path), len(glossary_en)))

    t_all = time.time()
    if todo:
        log("阶段 2/2：AI 翻译（%d 个视频，并发 %d）…" % (len(todo), min(opt.llm_parallel, len(todo))))
        progress(2, 0, len(todo), "", 0.0)
        server = None
        try:
            server, port = _start_llm_server(llama_exe, llm_model, os.path.join(cdir, "llama_server.log"), opt, log)
            log("翻译引擎就绪（llama-server 端口 %d）" % port)

            counter = {"done": 0}
            counter_lock = threading.Lock()

            def work_one(it):
                if should_stop and should_stop():
                    return
                v = it["video"]
                name = os.path.basename(v)
                rec = it["asr"]
                lines = it.get("lines_f") or []
                t0 = time.time()
                try:
                    dlang = it.get("lang") or "ja"
                    work_label, gl_text = match_glossary(glossary, v, opt.work)
                    sys_p = translator.make_system_prompt(work_label, gl_text, lang=dlang)
                    trans = translator.translate_episode(port, sys_p, lines, log=log, tag="[" + name + "]", lang=dlang)
                    bad, kana = translator.count_stats(lines, trans, lang=dlang)
                    srt = translator.build_srt(lines, trans)
                    _write_atomic(it["target"], srt.encode("utf-8"))
                    it["lines"] = len(lines)
                    it["no_cjk"] = bad
                    it["kana"] = kana
                    it["status"] = "ok"
                    it["sec"] = round(time.time() - t0, 1)
                    model_tag = "14B" if "14b" in os.path.basename(llm_model).lower() else "7B"
                    note = "Whisper large-v3-turbo 语音识别（%s）+ Qwen2.5-%s 翻译" % (
                        "英语" if dlang == "en" else "日语", model_tag)
                    if bad:
                        note += "；%d 行无中文" % bad
                    if kana:
                        note += "；%d 行含未译假名" % kana
                    if gl_text:
                        note += "；已套用术语表《%s》" % work_label
                    it["note"] = note
                    if not opt.keep_cache:
                        try:
                            os.remove(os.path.join(cdir, _cache_key(v) + ".asr.json"))
                        except OSError:
                            pass
                except Exception as ex:
                    it["status"] = "failed"
                    it["note"] = "翻译失败：%s" % ex
                    it["sec"] = round(time.time() - t0, 1)
                    log("ERR 翻译失败 %s：%s" % (name, ex))
                    return
                with counter_lock:
                    counter["done"] += 1
                    d = counter["done"]
                log("完成 [%d/%d] %s：%d 行（无中文 %d，含假名 %d），用时 %.0fs → %s" % (
                    d, len(todo), name, it["lines"], it["no_cjk"], it["kana"], it["sec"], it["target"]))
                progress(2, d, len(todo), name, 1.0)

            workers = max(1, min(int(opt.llm_parallel or 1), len(todo)))
            with ThreadPoolExecutor(max_workers=workers) as ex_pool:
                futs = [ex_pool.submit(work_one, it) for it in todo]
                for f in as_completed(futs):
                    try:
                        f.result()
                    except Exception as ex:
                        log("ERR 翻译线程异常：%s" % ex)
            if should_stop and should_stop():
                for it in todo:
                    if it["status"] == "pending":
                        it["status"] = "cancelled"
                        it["note"] = "已取消"
            log("翻译阶段结束，用时 %.1f 分钟。" % ((time.time() - t_all) / 60.0))
        except Exception as ex:
            log("翻译引擎不可用：%s" % ex)
            for it in todo:
                if it["status"] in ("pending",):
                    it["status"] = "failed"
                    it["note"] = "翻译引擎不可用：%s" % str(ex).splitlines()[0]
        finally:
            if server is not None:
                server.stop()

    for it in pending:
        if should_stop and should_stop() and it["status"] == "pending":
            it["status"] = "cancelled"
            it["note"] = "已取消"
        if it["status"] == "pending":
            it["status"] = "failed"
            it["note"] = it["note"] or "未处理"
        reports.append({k2: it.get(k2, "") for k2 in ("video", "target", "status", "lines", "no_cjk", "kana", "sec", "note")})
    return reports


def summarize(reports):
    c = {"ok": 0, "skipped": 0, "no_speech": 0, "non_ja": 0, "failed": 0, "cancelled": 0}
    lines = 0
    for r in reports:
        c[r["status"]] = c.get(r["status"], 0) + 1
        if r["status"] == "ok":
            lines += r.get("lines", 0)
    c["total"] = len(reports)
    c["lines"] = lines
    return c
