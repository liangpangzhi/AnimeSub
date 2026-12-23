"""Model management dialog: local import + auto-download + activation."""
import os

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import config, model_manager
from .style import QSS


def _fmt_size(n):
    try:
        n = float(n)
    except Exception:
        return "-"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return "%.1f %s" % (n, unit)
        n /= 1024
    return "-"


class ModelTask(QThread):
    log_sig = Signal(str)
    prog_sig = Signal(int, int, str)
    done_sig = Signal(object, object)  # (result_path_or_None, error_or_None)

    def __init__(self, action, kwargs):
        super().__init__()
        self.action = action
        self.kwargs = kwargs
        self._stop = False

    def cancel(self):
        self._stop = True

    def run(self):
        def log(m):
            self.log_sig.emit(str(m))

        def prog(done, total, label):
            self.prog_sig.emit(int(done), int(total), str(label))

        try:
            if self.action == "download":
                res = model_manager.download_preset(
                    self.kwargs["kind"], self.kwargs["preset_id"],
                    base=self.kwargs.get("base"), on_log=log, on_progress=prog,
                    should_stop=lambda: self._stop)
            elif self.action == "import_asr":
                res = model_manager.import_asr(
                    self.kwargs["path"], base=self.kwargs.get("base"),
                    copy=self.kwargs.get("copy", True), on_log=log, on_progress=prog)
            elif self.action == "import_llm":
                res = model_manager.import_llm(
                    self.kwargs["path"], base=self.kwargs.get("base"),
                    copy=self.kwargs.get("copy", True), on_log=log, on_progress=prog)
            else:
                raise ValueError("未知操作：" + str(self.action))
            self.done_sig.emit(res, None)
        except InterruptedError:
            self.done_sig.emit(None, "已取消")
        except Exception as ex:
            self.done_sig.emit(None, str(ex))


class ModelDialog(QDialog):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.base = config.app_base()
        self.task = None
        self.setWindowTitle("模型管理 · 导入与自动下载")
        ico = config.icon_path(self.base)
        if ico:
            self.setWindowIcon(QIcon(ico))
        self.resize(780, 660)
        self.setMinimumSize(680, 580)
        self.setStyleSheet(QSS)
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(10)

        head = QHBoxLayout()
        t1 = QLabel("模型管理")
        t1.setObjectName("appTitle")
        head.addWidget(t1)
        t2 = QLabel("导入本地模型  ·  自动下载  ·  一键切换")
        t2.setObjectName("appSub")
        head.addWidget(t2)
        head.addStretch(1)
        root.addLayout(head)

        # current status card
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 10, 14, 12)
        cl.setSpacing(6)
        ct = QLabel("当前生效模型")
        ct.setObjectName("cardTitle")
        cl.addWidget(ct)
        self.lbl_asr = QLabel("-")
        self.lbl_asr.setWordWrap(True)
        self.lbl_llm = QLabel("-")
        self.lbl_llm.setWordWrap(True)
        cl.addWidget(self.lbl_asr)
        cl.addWidget(self.lbl_llm)
        root.addWidget(card)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._make_tab("asr"), "语音识别模型（Whisper）")
        self.tabs.addTab(self._make_tab("llm"), "翻译模型（Qwen GGUF）")
        root.addWidget(self.tabs, 1)

        # progress row
        pl = QHBoxLayout()
        self.pbar = QProgressBar()
        self.pbar.setRange(0, 1000)
        self.pbar.setValue(0)
        self.pbar.setFixedHeight(8)
        self.pbar.setTextVisible(False)
        pl.addWidget(self.pbar, 1)
        self.btn_cancel = QPushButton("取消任务")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_task)
        pl.addWidget(self.btn_cancel)
        root.addLayout(pl)
        self.lbl_task = QLabel("就绪")
        self.lbl_task.setObjectName("status")
        root.addWidget(self.lbl_task)

        # footer actions
        foot = QHBoxLayout()
        self.btn_open_dir = QPushButton("打开模型目录")
        self.btn_open_dir.clicked.connect(self.open_models_dir)
        self.btn_reset = QPushButton("恢复默认模型")
        self.btn_reset.clicked.connect(self.reset_defaults)
        foot.addWidget(self.btn_open_dir)
        foot.addWidget(self.btn_reset)
        foot.addStretch(1)
        self.btn_close = QPushButton("关闭")
        self.btn_close.setObjectName("primary")
        self.btn_close.clicked.connect(self.close)
        foot.addWidget(self.btn_close)
        root.addLayout(foot)

    def _make_tab(self, kind):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(10)

        g1 = QLabel("① 自定义导入本地模型")
        g1.setObjectName("cardTitle")
        v.addWidget(g1)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        ed = QLineEdit()
        ed.setReadOnly(True)
        ed.setPlaceholderText("尚未选择" if kind == "asr" else "尚未选择 .gguf 文件")
        btn_pick = QPushButton("选择文件夹…" if kind == "asr" else "选择 .gguf 文件…")
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(ed, 1)
        row.addWidget(btn_pick)
        form.addRow("本地路径", row)
        chk = QCheckBox("复制文件到程序目录（不勾选则仅引用原路径）")
        chk.setChecked(True)
        form.addRow("", chk)
        btn_import = QPushButton("导入并启用")
        btn_import.setObjectName("primary")
        btn_import.setMinimumHeight(34)
        form.addRow("", btn_import)
        v.addLayout(form)

        if kind == "asr":
            btn_pick.clicked.connect(lambda: self.pick_local("asr", ed))
            btn_import.clicked.connect(lambda: self.do_import("asr", ed, chk))
        else:
            btn_pick.clicked.connect(lambda: self.pick_local("llm", ed))
            btn_import.clicked.connect(lambda: self.do_import("llm", ed, chk))
        setattr(self, "ed_" + kind, ed)
        setattr(self, "chk_" + kind, chk)
        setattr(self, "btn_import_" + kind, btn_import)

        sep = QLabel("② 程序自动下载（ModelScope 模型库，需联网）")
        sep.setObjectName("cardTitle")
        v.addWidget(sep)
        presets = model_manager.PRESETS[kind]
        for p in presets:
            row = QHBoxLayout()
            row.setSpacing(8)
            lbl = QLabel("%s\n来源：%s  ·  %s" % (p["name"], p["repo"], p["approx"]))
            lbl.setWordWrap(True)
            status = QLabel("")
            status.setObjectName("chip")
            btn = QPushButton("下载并启用")
            btn.clicked.connect(lambda _=False, k=kind, pid=p["id"]: self.do_download(k, pid))
            row.addWidget(lbl, 1)
            row.addWidget(status)
            row.addWidget(btn)
            v.addLayout(row)
            setattr(self, "preset_%s_%s" % (kind, p["id"]), (status, btn))
        v.addStretch(1)
        return w

    def _set_busy(self, busy):
        for kind in ("asr", "llm"):
            getattr(self, "btn_import_" + kind).setEnabled(not busy)
            for p in model_manager.PRESETS[kind]:
                getattr(self, "preset_%s_%s" % (kind, p["id"]))[1].setEnabled(not busy)
        self.btn_cancel.setEnabled(busy)
        self.btn_reset.setEnabled(not busy)
        self.btn_close.setEnabled(not busy)

    def _progress(self, done, total, label):
        pct = int(1000 * done / max(1, total))
        self.pbar.setValue(min(1000, max(0, pct)))
        self.lbl_task.setText("%s：%s / %s（%.1f%%）" % (
            label, _fmt_size(done), _fmt_size(total), 100.0 * done / max(1, total)))

    def refresh(self):
        st = model_manager.describe_active(self.base)
        a = "已就绪" if st["asr_ok"] else "缺失"
        l = "已就绪" if st["llm_ok"] else "缺失"
        ta = "（自定义）" if st["asr_custom"] else "（默认）"
        tl = "（自定义）" if st["llm_custom"] else "（默认）"
        self.lbl_asr.setText("语音识别模型 %s%s：%s%s" % (a, ta, st["asr"], (" — " + st["asr_note"]) if not st["asr_ok"] else ""))
        self.lbl_llm.setText("翻译模型 %s%s：%s%s" % (l, tl, st["llm"], (" — " + st["llm_note"]) if not st["llm_ok"] else ""))
        for kind in ("asr", "llm"):
            p = model_manager.PRESETS[kind]
            for item in p:
                st_lbl, btn = getattr(self, "preset_%s_%s" % (kind, item["id"]))
                dest = os.path.join(self.base, "models", item["dest"])
                check = model_manager.validate_asr_dir(dest) if kind == "asr" else model_manager.validate_llm_file(model_manager.find_llm_in_dir(dest))
                st_lbl.setText("已安装" if check[0] else "未下载")
                btn.setText("切换启用" if check[0] else "下载并启用")
        self.changed.emit()

    def pick_local(self, kind, ed):
        if kind == "asr":
            d = QFileDialog.getExistingDirectory(self, "选择 Whisper（CT2）模型目录", "")
            if d:
                ed.setText(d)
        else:
            f, _ = QFileDialog.getOpenFileName(self, "选择 GGUF 翻译模型", "", "GGUF 模型 (*.gguf);;所有文件 (*.*)")
            if f:
                ed.setText(f)

    def _start_task(self, action, kwargs, ok_msg):
        if self.task and self.task.isRunning():
            return
        self.pbar.setValue(0)
        self.lbl_task.setText("准备中…")
        self._set_busy(True)
        self.task = ModelTask(action, kwargs)
        self.task.log_sig.connect(self.lbl_task.setText)
        self.task.prog_sig.connect(self._progress)
        self.task.done_sig.connect(lambda res, err: self._on_done(res, err, ok_msg))
        self.task.start()

    def do_import(self, kind, ed, chk):
        p = ed.text().strip()
        if not p:
            QMessageBox.information(self, "提示", "请先选择本地模型路径。")
            return
        self._start_task("import_" + kind, {"path": p, "base": self.base, "copy": chk.isChecked()},
                         "导入完成并已启用")

    def do_download(self, kind, preset_id):
        self._start_task("download", {"kind": kind, "preset_id": preset_id, "base": self.base},
                         "下载完成并已启用")

    def cancel_task(self):
        if self.task and self.task.isRunning():
            self.task.cancel()
            self.lbl_task.setText("正在取消…")
            self.btn_cancel.setEnabled(False)

    def _on_done(self, res, err, ok_msg):
        self._set_busy(False)
        if err:
            self.lbl_task.setText("任务结束：" + err)
            if err != "已取消":
                QMessageBox.warning(self, "模型管理", err)
            return
        self.pbar.setValue(1000)
        self.lbl_task.setText("%s：%s" % (ok_msg, res))
        self.refresh()

    def reset_defaults(self):
        model_manager.reset_defaults(self.base)
        self.lbl_task.setText("已恢复默认模型配置")
        self.refresh()

    def open_models_dir(self):
        d = os.path.join(self.base, "models")
        os.makedirs(d, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(d)
            else:
                import subprocess
                subprocess.Popen(["xdg-open", d])
        except Exception as ex:
            QMessageBox.information(self, "模型目录", "%s\n(%s)" % (d, ex))

    def closeEvent(self, e):
        if self.task and self.task.isRunning():
            self.task.cancel()
            self.task.wait(3000)
        e.accept()
