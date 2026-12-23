import json
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class LlamaServer:
    """Manages a bundled llama-server.exe (llama.cpp) subprocess."""

    def __init__(self, exe, model, log_path, threads=8, ctx=16384, parallel=4, ngpu=99, log=None):
        self.exe = exe
        self.model = model
        self.log_path = log_path
        self.threads = threads
        self.ctx = ctx
        self.parallel = parallel
        self.ngpu = ngpu
        self.log = log or (lambda m: None)
        self.proc = None
        self.port = None
        self._logf = None

    def start(self, timeout=300):
        if not os.path.isfile(self.exe):
            raise RuntimeError("找不到翻译引擎程序：%s" % self.exe)
        if not os.path.isfile(self.model):
            raise RuntimeError("找不到翻译模型：%s" % self.model)
        self.port = free_port()
        cmd = [
            self.exe, "-m", self.model,
            "-c", str(self.ctx), "-np", str(self.parallel),
            "-ngl", str(self.ngpu), "-t", str(self.threads),
            "--port", str(self.port), "--host", "127.0.0.1",
            "-fa", "on",
        ]
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        self._logf = open(self.log_path, "w", encoding="utf-8", errors="replace")
        self._logf.write("CMD " + " ".join(cmd) + "\n")
        self._logf.flush()
        self.proc = subprocess.Popen(
            cmd, stdout=self._logf, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, cwd=os.path.dirname(self.exe),
            creationflags=CREATE_NO_WINDOW,
        )
        url = "http://127.0.0.1:%d/health" % self.port
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                msg = self._tail("翻译引擎启动失败（退出码 %s）" % self.proc.returncode)
                self._close_log()
                raise RuntimeError(msg)
            try:
                with urllib.request.urlopen(url, timeout=2) as r:
                    if r.status == 200:
                        return self.port
            except Exception:
                time.sleep(0.4)
        self.stop()
        raise RuntimeError(self._tail("翻译引擎启动超时（%ds）" % timeout))

    def _tail(self, title, n=1200):
        txt = ""
        try:
            self._logf.flush()
        except Exception:
            pass
        try:
            with open(self.log_path, "r", encoding="utf-8", errors="replace") as f:
                txt = f.read()[-n:]
        except Exception:
            pass
        return "%s\n---- llama-server 日志尾部 ----\n%s" % (title, txt)

    def _close_log(self):
        if self._logf:
            try:
                self._logf.close()
            except Exception:
                pass
            self._logf = None

    def stop(self):
        if self.proc is not None:
            if self.proc.poll() is None:
                try:
                    self.proc.terminate()
                except Exception:
                    pass
                try:
                    self.proc.wait(timeout=10)
                except Exception:
                    try:
                        self.proc.kill()
                    except Exception:
                        pass
            self.proc = None
        self._close_log()


def chat(port, messages, max_tokens, timeout=300):
    body = {
        "model": "qwen",
        "messages": messages,
        "temperature": 0.2,
        "top_p": 0.8,
        "max_tokens": int(max_tokens),
        "repeat_penalty": 1.05,
    }
    url = "http://127.0.0.1:%d/v1/chat/completions" % port
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode("utf-8"))
    return d["choices"][0]["message"]["content"], d.get("usage", {})
