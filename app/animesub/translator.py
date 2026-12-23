import re
import time

from .llm import chat

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
KANA_RE = re.compile(r"[\u3040-\u30ff]")
HANG_RE = re.compile(r"[\uac00-\ud7af]")
CYR_RE = re.compile(r"[\u0400-\u04ff]")
LAT_RE = re.compile(r"[A-Za-z]{2,}")
LAT_ALLOW_RE = re.compile(
    r"(DNA|RNA|OVA|OAD|TV|CG|3D|2D|No\.?\d*|OK|AI|IT|ID|CEO|CFO|FBI|CIA|NASA|VIP|SOS|DVD|CD|USB|GPS|PC|"
    r"Mr|Mrs|Ms|Dr|Jr|Sr|U\.S\.|NBA|NYPD|UFO|DJ|PK|MV)"
)
NUM_RE = re.compile(r"^\s*[-*•]?\s*(\d{1,3})\s*[|｜:：.、]\s*(.*?)\s*$")

SYS_JA = (
    "你是资深日本动画/影视字幕翻译。把用户给出的带序号日文字幕逐行译成简体中文，只输出“序号|译文”，行数与序号必须和输入严格一致。"
    "要求：忠实原意，口语自然，符合角色身份与语气；不添加原文没有的信息、解释或注释，不用括号补充；"
    "人名、地名等专有名词用通行中文译名并全篇统一，不确定时按日文读音音译，不保留假名；不合并、不拆行；不输出 markdown。"
    "识别稿是语音识别结果，可能有同音错字，若明显不合语境请按最合理语义翻译。"
)
SYS_EN = (
    "你是资深影视字幕翻译。把用户给出的带序号英文字幕逐行译成简体中文，只输出“序号|译文”，行数与序号必须和输入严格一致。"
    "要求：忠实原意，口语自然，符合角色身份、语气与语境；不添加原文没有的信息、解释或注释，不用括号补充；"
    "人名、地名等专有名词用通行中文译名并全篇统一，不确定时按英语读音音译，不保留英文单词（常见缩写如 FBI、DNA、OK 可用）；不合并、不拆行；不输出 markdown。"
    "识别稿是语音识别结果，可能有听写错误、标点或断句问题，若明显不合语境请按最合理语义翻译。"
)


def clean_trans(t):
    t = t.strip()
    t = re.sub(r"^```.*$", "", t).strip("` \n")
    t = re.sub(r"^(译文|翻译)\s*[:：]\s*", "", t)
    t = t.strip().strip('"“”')
    t = re.sub(r"[ \t]+", " ", t)
    return t.strip()


def parse_batch(text, n):
    got = {}
    for ln in (text or "").splitlines():
        m = NUM_RE.match(ln.strip())
        if m:
            k = int(m.group(1))
            if 1 <= k <= n and k not in got:
                got[k] = clean_trans(m.group(2))
    return got


def make_system_prompt(work="", glossary_text="", extra="", lang="ja"):
    base = SYS_EN if str(lang).lower().startswith("en") else SYS_JA
    p = base + "\n作品：《%s》。" % (work or "未指定，请根据台词内容判断风格")
    if extra:
        p += "\n" + extra.strip()
    if glossary_text:
        p += "\n专有名词译名对照（原文→中文，必须采用）：" + glossary_text + "。"
    return p


def _batch_request(port, sys_p, src_lines, timeout=300, lang="ja"):
    n = len(src_lines)
    usr = "\n".join("%d|%s" % (i + 1, l) for i, l in enumerate(src_lines))
    chars = sum(len(x) for x in src_lines)
    if str(lang).lower().startswith("en"):
        max_tokens = min(2600, max(300, int(chars * 1.2) + 200))
    else:
        max_tokens = min(2200, max(256, int(chars * 2.8) + 100))
    try:
        txt, _ = chat(
            port,
            [{"role": "system", "content": sys_p}, {"role": "user", "content": usr}],
            max_tokens,
            timeout=timeout,
        )
        return parse_batch(txt or "", n), None
    except Exception as ex:
        return None, ex


def _src(l):
    return l.get("ja", "")


def needs_qa(zh, src, lang="ja"):
    """True if the Chinese line has untranslated kana/Korean/Cyrillic/Latin or is suspiciously un-Chinese."""
    zh = zh or ""
    if KANA_RE.search(zh) or HANG_RE.search(zh) or CYR_RE.search(zh):
        return True
    is_en = str(lang).lower().startswith("en")
    if not CJK_RE.search(zh):
        if is_en:
            return bool(LAT_RE.search(src or ""))
        if KANA_RE.search(src or "") and len((src or "").strip()) > 2:
            return True
    if is_en and LAT_RE.search(LAT_ALLOW_RE.sub("", zh)):
        return True
    return False


def _valid_candidate(t, src, old, lang="ja"):
    if not t or needs_qa(t, src, lang):
        return False
    if LAT_RE.search(LAT_ALLOW_RE.sub("", t)):
        return False
    return 0 < len(t) <= max(44, len(old or "") * 3 + 12)


def translate_episode(port, sys_p, lines, log=None, tag="", lang="ja"):
    """Translate subtitle lines (list of dicts; source text in 'ja'). Returns dict index->Chinese text."""
    log = log or (lambda m: None)
    is_en = str(lang).lower().startswith("en")
    out = {}
    batches = []
    batch = []
    chars = 0
    max_lines = 24 if is_en else 18
    max_chars = 700 if is_en else 380
    for i, l in enumerate(lines):
        src = _src(l)
        if batch and (len(batch) >= max_lines or chars + len(src) > max_chars):
            batches.append(batch)
            batch = []
            chars = 0
        batch.append(i)
        chars += len(src)
    if batch:
        batches.append(batch)

    for bi, idxs in enumerate(batches):
        pending = list(idxs)
        for attempt in range(2):
            alines = [_src(lines[i]) for i in pending]
            got, err = _batch_request(port, sys_p, alines, timeout=300, lang=lang)
            if err is not None:
                log("LLM 请求异常%s 批次%d 尝试%d：%r" % (tag, bi + 1, attempt + 1, err))
                time.sleep(1.5)
                continue
            for k, v in got.items():
                if v and v.strip() != _src(lines[pending[k - 1]]).strip():
                    out[pending[k - 1]] = v
            pending = [i for i in pending if i not in out]
            if not pending:
                break
        for i in pending:
            src = _src(lines[i])
            ok = False
            for attempt in range(2):
                try:
                    txt, _ = chat(
                        port,
                        [{"role": "system", "content": sys_p},
                         {"role": "user", "content": "1|%s" % src}],
                        300,
                        timeout=120,
                    )
                    g = parse_batch(txt or "", 1)
                    if g.get(1) and g[1].strip() != src.strip():
                        out[i] = g[1]
                        ok = True
                        break
                except Exception:
                    time.sleep(0.8)
            if not ok:
                out[i] = src
                log("WARN 单行未译，保留原文%s：%s" % (tag, src[:36]))

    # Japanese: lines whose translation still contains kana -> single-line retry
    if not is_en:
        for i, l in enumerate(lines):
            zh = out.get(i)
            if not zh:
                continue
            if len(KANA_RE.findall(zh)) >= 2:
                for attempt in range(2):
                    try:
                        txt, _ = chat(
                            port,
                            [
                                {"role": "system", "content": sys_p},
                                {"role": "user", "content": "把下面这句日文翻译成自然流畅的简体中文，只输出译文，不要保留任何日文假名，不要编号、不要解释：\n" + _src(l)},
                            ],
                            220,
                            timeout=120,
                        )
                        t2 = (txt or "").splitlines()[0].strip() if (txt or "").strip() else ""
                        t2 = re.sub(r"^\s*(译文|翻译)\s*[:：]\s*", "", t2)
                        t2 = re.sub(r"^\s*\d+\s*[|｜]\s*", "", t2).strip().strip('"“”')
                        if t2 and len(KANA_RE.findall(t2)) < len(KANA_RE.findall(zh)):
                            out[i] = t2
                            break
                    except Exception:
                        time.sleep(0.5)

    # QA pass: residual kana / Korean / Cyrillic / English / untranslated -> retry with context
    for i, l in enumerate(lines):
        zh = out.get(i) or ""
        src = _src(l)
        if not needs_qa(zh, src, lang):
            continue
        if not is_en and KANA_RE.search(src) and not CJK_RE.search(src) and len(src.strip()) <= 3:
            continue
        pj = _src(lines[i - 1]) if i > 0 else ""
        nj = _src(lines[i + 1]) if i + 1 < len(lines) else ""
        for attempt in range(2):
            try:
                if is_en:
                    usr = ("下面这句英文台词（可能是语音识别稿）的现有译文有问题（残留英文单词/未翻译/字符异常等）。"
                           "请结合上下文重译成自然流畅的简体中文，只输出译文本身，不要序号、不要解释，不要保留英文单词（常见缩写除外），人名用中文音译。\n"
                           "上一句：%s\n本句：%s\n下一句：%s\n现有译文：%s" % (
                               pj or "（无）", src, nj or "（无）", zh or "（无）"))
                else:
                    usr = ("下面这句日文台词的现有译文有问题（残留假名/韩文/未翻译等）。请结合上下文重译成自然流畅的简体中文，"
                           "只输出译文本身，不要序号、不要解释，禁止出现日文假名、韩文或俄文字母。\n"
                           "上一句：%s\n本句：%s\n下一句：%s\n现有译文：%s" % (
                               pj or "（无）", src, nj or "（无）", zh or "（无）"))
                if attempt:
                    usr += "\n注意：回答中不得出现任何拉丁字母单词、假名、韩文或俄文字母，全部使用简体中文。"
                txt, _ = chat(port, [{"role": "system", "content": sys_p}, {"role": "user", "content": usr}], 260, timeout=120)
                t2 = (txt or "").strip().splitlines()
                t2 = clean_trans(t2[0]) if t2 else ""
                if _valid_candidate(t2, src, zh, lang):
                    out[i] = t2
                    break
            except Exception:
                time.sleep(0.5)
    return out


def fmt_ts(t):
    t = max(0.0, float(t))
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def wrap_zh(s, maxw=34):
    """If a subtitle line is wider than maxw (CJK=2, ASCII=1), split once at punctuation."""
    s = s.replace("\n", " ").strip()

    def w(ch):
        return 2 if ord(ch) > 0x2E80 else 1

    total = sum(w(c) for c in s)
    if total <= maxw:
        return s
    best = None
    for i, ch in enumerate(s[:-1]):
        if ch in "，,、。！？!?；;：:—…":
            left = sum(w(c) for c in s[: i + 1])
            right = total - left
            if left <= maxw and right <= maxw:
                score = abs(left - right)
                if best is None or score < best[0]:
                    best = (score, i + 1)
    if best:
        return s[: best[1]].rstrip() + "\n" + s[best[1] :].lstrip()
    return s


def build_srt(lines, trans):
    parts = []
    for n, l in enumerate(lines, 1):
        zh = trans.get(n - 1, l.get("ja", "")).strip()
        zh = wrap_zh(zh)
        parts.append("%d\n%s --> %s\n%s\n" % (n, fmt_ts(l["s"]), fmt_ts(l["e"]), zh))
    return "\n".join(parts)


def build_source_srt(lines):
    """SRT with the original recognition text (used when detected language is not ja/en)."""
    parts = []
    for n, l in enumerate(lines, 1):
        parts.append("%d\n%s --> %s\n%s\n" % (n, fmt_ts(l["s"]), fmt_ts(l["e"]), l.get("ja", "")))
    return "\n".join(parts)


def count_stats(lines, trans, lang="ja"):
    """Return (no_cjk_lines, kana_lines) for quality reporting."""
    bad = 0
    kana = 0
    for i, l in enumerate(lines):
        zh = trans.get(i, "")
        if not zh or not CJK_RE.search(zh):
            bad += 1
        if len(KANA_RE.findall(zh)) >= 4:
            kana += 1
    return bad, kana
