import gc
import itertools
import os
import time

import numpy as np

SENT_END = "。！？!?…"
SOFT_BREAK = "、，,；;：:"
EN_SENT_END = ".!?…"
EN_SOFT_BREAK = ",;:"
EN_ABBREV = {"mr.", "mrs.", "ms.", "dr.", "prof.", "st.", "jr.", "sr.", "vs.", "etc.", "e.g.", "i.e.", "u.s.", "a.m.", "p.m.", "no."}

DEFAULT_PROMPTS = {
    "ja": "アニメの日本語字幕。",
    "en": "Movie dialogue in English.",
}
DEFAULT_PROMPT = DEFAULT_PROMPTS["ja"]

LANG_ALIASES = {
    "ja": "ja", "jpn": "ja", "jp": "ja", "japanese": "ja",
    "en": "en", "eng": "en", "english": "en",
    "zh": "zh", "zho": "zh", "chi": "zh", "chinese": "zh",
}


def norm_lang(code):
    c = str(code or "").strip().lower()
    return LANG_ALIASES.get(c, c[:2] if c[:2] in ("ja", "en", "zh") else c)


def decode_audio(path, sampling_rate=16000, prefer_langs=("jpn", "ja", "jp", "japanese", "eng", "en", "english")):
    """Decode a media file to mono float32 PCM at sampling_rate using bundled PyAV (FFmpeg libs).

    Prefers an audio track tagged as Japanese, then English, when the container has multiple tracks.
    """
    import av

    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=sampling_rate)
    raw = bytearray()
    dtype = [None]

    with av.open(path, mode="r") as container:
        streams = list(container.streams.audio)
        if not streams:
            raise RuntimeError("文件中没有音频轨道")
        pick = None
        for s in streams:
            lang = str((s.metadata or {}).get("language", "")).lower()
            if lang in prefer_langs:
                pick = s
                break
        if pick is None:
            pick = streams[0]

        fifo = av.audio.fifo.AudioFifo()

        def frames():
            it = iter(container.decode(pick))
            while True:
                try:
                    frame = next(it)
                except StopIteration:
                    break
                except av.error.InvalidDataError:
                    continue
                frame.pts = None
                fifo.write(frame)
                if fifo.samples >= 500000:
                    yield fifo.read()
            if fifo.samples > 0:
                yield fifo.read()

        for frame in itertools.chain(frames(), [None]):
            for out in resampler.resample(frame):
                arr = out.to_ndarray()
                dtype[0] = arr.dtype
                raw += arr.tobytes()

    del resampler
    gc.collect()
    if dtype[0] is None or not raw:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(bytes(raw), dtype=dtype[0]).astype(np.float32) / 32768.0


def _emit(out, bs, be, text):
    t = (text or "").strip()
    if t:
        out.append({"s": round(float(bs), 2), "e": round(float(be), 2), "ja": t})


def _ends_abbrev(cur):
    if not cur or not cur.endswith("."):
        return False
    tok = cur.split()[-1].lower() if cur.split() else ""
    return tok in EN_ABBREV


def _words_to_lines_ja(segs):
    lines = []
    for seg in segs:
        words = [(w.start, w.end, w.word) for w in (seg.words or []) if w.word]
        if not words:
            t = (seg.text or "").strip()
            if t:
                lines.append({"s": float(seg.start), "e": float(seg.end), "ja": t})
            continue
        buf = []
        bs = be = None
        for (ws, we, wt) in words:
            if not buf:
                bs = ws
            elif ws - be >= 1.2 and len("".join(x[2] for x in buf).strip()) >= 2:
                _emit(lines, bs, be, "".join(x[2] for x in buf))
                buf = []
                bs = ws
            buf.append((ws, we, wt))
            be = we
            cur = "".join(x[2] for x in buf).strip()
            flush = False
            if cur and cur[-1] in SENT_END and len(cur) >= 2:
                flush = True
            elif cur and cur[-1] in SOFT_BREAK and len(cur) >= 12:
                flush = True
            elif len(cur) >= 30:
                flush = True
            if flush:
                _emit(lines, bs, be, cur)
                buf = []
        if buf:
            _emit(lines, bs, be, "".join(x[2] for x in buf))
    return lines


def _words_to_lines_en(segs):
    lines = []
    for seg in segs:
        words = [(w.start, w.end, w.word) for w in (seg.words or []) if w.word]
        if not words:
            t = (seg.text or "").strip()
            if t:
                lines.append({"s": float(seg.start), "e": float(seg.end), "ja": t})
            continue
        buf = []
        bs = be = None
        for (ws, we, wt) in words:
            if not buf:
                bs = ws
            elif ws - be >= 1.5 and len("".join(x[2] for x in buf).strip()) >= 2:
                _emit(lines, bs, be, "".join(x[2] for x in buf))
                buf = []
                bs = ws
            buf.append((ws, we, wt))
            be = we
            cur = "".join(x[2] for x in buf).strip()
            flush = False
            tail = cur.rstrip('"”’\'')[-1:] if cur else ""
            if cur and tail in EN_SENT_END and len(cur) >= 2 and not _ends_abbrev(cur):
                flush = True
            elif cur and cur[-1] in EN_SOFT_BREAK and len(cur) >= 42:
                flush = True
            elif len(cur) >= 72:
                flush = True
            if flush:
                _emit(lines, bs, be, cur)
                buf = []
        if buf:
            _emit(lines, bs, be, "".join(x[2] for x in buf))
    return lines


def words_to_lines(segs, lang="ja"):
    lines = _words_to_lines_en(segs) if norm_lang(lang) == "en" else _words_to_lines_ja(segs)
    out = []
    for l in lines:
        t = l["ja"].strip()
        if not t:
            continue
        if all(ch in SENT_END + SOFT_BREAK + " 　♪〜~・-—「」『』()（）.," for ch in t):
            continue
        out.append({"s": round(float(l["s"]), 2), "e": round(float(l["e"]), 2), "ja": t})
    out.sort(key=lambda x: x["s"])
    is_en = norm_lang(lang) == "en"
    for i, l in enumerate(out):
        if l["e"] <= l["s"] + 0.05:
            l["e"] = l["s"] + 0.6
        if l["e"] - l["s"] < 0.6:
            l["e"] = l["s"] + 0.6
        if is_en:
            maxdur = max(2.2, len(l["ja"]) * 0.085 + 1.0)
        else:
            maxdur = max(2.5, len(l["ja"]) * 0.32 + 1.2)
        if l["e"] - l["s"] > maxdur:
            l["e"] = l["s"] + maxdur
        if i + 1 < len(out) and l["e"] > out[i + 1]["s"] - 0.02:
            l["e"] = max(l["s"] + 0.05, out[i + 1]["s"] - 0.02)
        l["s"] = round(l["s"], 2)
        l["e"] = round(l["e"], 2)
    return out


class AsrEngine:
    """faster-whisper based recognizer; GPU (CUDA) if available, otherwise CPU int8."""

    def __init__(self, model_dir, device="auto", log=None):
        self.log = log or (lambda m: None)
        self.model_dir = model_dir
        self.model = None
        if not os.path.isdir(model_dir):
            raise RuntimeError("找不到语音识别模型目录：%s" % model_dir)
        from faster_whisper import WhisperModel

        self.device = self._select_device(device)
        if self.device == "cuda":
            try:
                self.model = WhisperModel(model_dir, device="cuda", compute_type="float16")
            except Exception as ex:
                self.log("CUDA 初始化失败，自动改用 CPU：%s" % ex)
                self.device = "cpu"
                self.model = None
        if self.model is None:
            self.model = WhisperModel(model_dir, device="cpu", compute_type="int8")
        self.log("语音识别引擎就绪：%s（%s）" % (os.path.basename(model_dir), self.device.upper()))

    @staticmethod
    def _select_device(pref):
        pref = (pref or "auto").lower()
        if pref == "cpu":
            return "cpu"
        try:
            import ctranslate2
            n = int(ctranslate2.get_cuda_device_count())
        except Exception:
            n = 0
        if n > 0:
            return "cuda"
        if pref == "cuda":
            raise RuntimeError("未检测到可用的 NVIDIA GPU/CUDA 环境，请改用自动或 CPU 模式")
        return "cpu"

    def detect_language(self, audio):
        """Detect the spoken language on a short leading sample (up to 60 s)."""
        dur = len(audio) / 16000.0
        if dur <= 0:
            return "ja", 0.0
        sample = audio[: int(16000 * min(dur, 60.0))]
        try:
            segs, info = self.model.transcribe(
                sample,
                language=None,
                beam_size=1,
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=300),
                condition_on_previous_text=False,
                without_timestamps=True,
            )
            for _ in segs:
                break
        except Exception as ex:
            self.log("语言检测失败，默认按日语处理：%s" % ex)
            return "ja", 0.0
        code = norm_lang(getattr(info, "language", "ja") or "ja")
        prob = float(getattr(info, "language_probability", 0.0) or 0.0)
        return code, prob

    def transcribe(self, media_path, language="auto", prompt=None, progress=None):
        """Returns (lines, detected_lang, duration_seconds).

        language: "auto" detects Japanese/English/other on a leading sample and then
        transcribes with the matching model settings; "ja"/"en" force the language.
        """
        audio = decode_audio(media_path)
        dur = len(audio) / 16000.0
        auto_req = (not language) or str(language).lower() in ("auto", "detect")
        if auto_req:
            detected, prob = self.detect_language(audio)
            self.log("语音语言检测：%s（置信度 %.0f%%）" % ({"ja": "日语", "en": "英语", "zh": "中文"}.get(detected, detected), prob * 100))
        else:
            detected = norm_lang(language)
        if dur < 0.3:
            return [], detected, dur
        eff = detected if detected in ("ja", "en", "zh") else None
        use_prompt = prompt or DEFAULT_PROMPTS.get(detected, "")
        segments, info = self.model.transcribe(
            audio,
            language=eff,
            beam_size=5,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=400),
            condition_on_previous_text=False,
            word_timestamps=True,
            initial_prompt=use_prompt or None,
        )
        segs = []
        for s in segments:
            segs.append(s)
            if progress and dur > 0:
                try:
                    progress(min(1.0, max(0.0, float(s.end) / dur)))
                except Exception:
                    pass
        lines = words_to_lines(segs, detected)
        out_lang = norm_lang(getattr(info, "language", detected) or detected)
        if detected in ("ja", "en") and out_lang != detected:
            out_lang = detected
        return lines, out_lang, dur

    def close(self):
        try:
            self.model = None
        finally:
            gc.collect()
            try:
                import ctranslate2  # noqa: F401
            except Exception:
                pass
            gc.collect()
