import os

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import config, model_manager
from .model_dialog import ModelDialog
from .pipeline import Options, run_pipeline, summarize


class DropList(QListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dropList")
        self.setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAlternatingRowColors(False)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            paths = [u.toLocalFile() for u in urls if u.toLocalFile()]
            win = self.window()
            if hasattr(win, "add_paths"):
                win.add_paths(paths)
            e.acceptProposedAction()
        else:
            super().dropEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count() == 0:
            p = QPainter(self.viewport())
            p.setPen(QColor("#8A8A8A"))
            p.setFont(QFont("Microsoft YaHei UI", 10))
            p.drawText(self.viewport().rect(), Qt.AlignCenter,
                       "将视频文件或文件夹拖到此处\n或点击下方“添加”按钮")
            p.end()


class Worker(QThread):
    log_sig = Signal(str)
    prog_sig = Signal(int, int, int, str, float)
    done_sig = Signal(object)

    def __init__(self, inputs, opt):
        super().__init__()
        self.inputs = inputs
        self.opt = opt
        self._stop = False

    def stop(self):
        self._stop = True

    def run(self):
        def on_log(m):
            self.log_sig.emit(str(m))

        def on_prog(stage, done, total, name, sub):
            self.prog_sig.emit(int(stage), int(done), int(total), str(name), float(sub))

        try:
            reps = run_pipeline(self.inputs, self.opt, on_log=on_log, on_progress=on_prog,
                                should_stop=lambda: self._stop)
            self.done_sig.emit(reps)
        except Exception as ex:
            import traceback
            self.log_sig.emit("ERR 未预期错误：%r" % ex)
            self.log_sig.emit(traceback.format_exc())
            self.done_sig.emit([])


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(config.APP_TITLE)
        self.base = config.app_base()
        ico = config.icon_path(self.base)
        if ico:
            self.setWindowIcon(QIcon(ico))
        self.resize(1040, 810)
        self.setMinimumSize(900, 720)
        self.paths = config.default_paths(self.base)
        self._inputs = []
        self._seen = set()
        self.worker = None
        self._close_when_done = False
        self._build_ui()
        self.refresh_models()
        self._log("就绪。语音识别与翻译模型可在“模型管理”中导入本地模型或自动下载；默认离线运行，自动判断日语 / 英语。")

    def _card(self):
        c = QFrame()
        c.setObjectName("card")
        return c

    def _build_ui(self):
        from .style import QSS

        central = QWidget(self)
        central.setObjectName("root")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(22, 18, 22, 14)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        ico = config.icon_path(self.base)
        badge = QLabel()
        badge.setObjectName("badgeIcon" if ico else "badge")
        badge.setFixedSize(42, 42)
        badge.setAlignment(Qt.AlignCenter)
        if ico:
            badge.setPixmap(QIcon(ico).pixmap(40, 40))
        else:
            badge.setText("译")
        head.addWidget(badge)
        tv = QVBoxLayout()
        tv.setSpacing(1)
        t1 = QLabel("AnimeSub")
        t1.setObjectName("appTitle")
        t2 = QLabel("日语 / 英语影视 AI 字幕生成器 · 自动检测语种 · 本地离线识别与翻译")
        t2.setObjectName("appSub")
        tv.addWidget(t1)
        tv.addWidget(t2)
        head.addLayout(tv)
        head.addStretch(1)
        ver = QLabel("v" + config.APP_VERSION)
        ver.setObjectName("version")
        head.addWidget(ver, 0, Qt.AlignTop)
        root.addLayout(head)

        c1 = self._card()
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(16, 12, 16, 14)
        l1.setSpacing(8)
        h1 = QHBoxLayout()
        tl = QLabel("视频列表")
        tl.setObjectName("cardTitle")
        h1.addWidget(tl)
        self.lbl_count = QLabel("已选 0 项")
        self.lbl_count.setObjectName("chip")
        h1.addWidget(self.lbl_count)
        h1.addStretch(1)
        tip = QLabel("支持 mkv / mp4 / avi / mov / rmvb / ts 等格式，可整文件夹批量处理")
        tip.setObjectName("hint")
        h1.addWidget(tip)
        l1.addLayout(h1)
        self.listw = DropList(self)
        self.listw.setMinimumHeight(140)
        l1.addWidget(self.listw)
        br = QHBoxLayout()
        br.setSpacing(8)
        self.btn_add_files = QPushButton("添加视频文件…")
        self.btn_add_files.clicked.connect(self.pick_files)
        self.btn_add_dir = QPushButton("添加文件夹…")
        self.btn_add_dir.clicked.connect(self.pick_dir)
        self.btn_remove = QPushButton("移除选中")
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_clear = QPushButton("清空列表")
        self.btn_clear.clicked.connect(self.clear_list)
        for b in (self.btn_add_files, self.btn_add_dir, self.btn_remove, self.btn_clear):
            br.addWidget(b)
        br.addStretch(1)
        l1.addLayout(br)
        root.addWidget(c1, 1)

        c2 = self._card()
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(16, 12, 16, 14)
        l2.setSpacing(8)
        t3 = QLabel("转写与翻译选项")
        t3.setObjectName("cardTitle")
        l2.addWidget(t3)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(10)
        g.addWidget(QLabel("识别语言"), 0, 0)
        self.cmb_lang = QComboBox()
        self.cmb_lang.addItem("自动检测（日语 / 英语）", "auto")
        self.cmb_lang.addItem("日语（强制）", "ja")
        self.cmb_lang.addItem("英语（强制）", "en")
        g.addWidget(self.cmb_lang, 0, 1)
        g.addWidget(QLabel("计算设备"), 0, 2)
        self.cmb_device = QComboBox()
        self.cmb_device.addItem("自动（优先 GPU）", "auto")
        self.cmb_device.addItem("NVIDIA CUDA GPU", "cuda")
        self.cmb_device.addItem("CPU（较慢）", "cpu")
        g.addWidget(self.cmb_device, 0, 3)
        g.addWidget(QLabel("翻译并发"), 0, 4)
        self.spn_workers = QSpinBox()
        self.spn_workers.setRange(1, 8)
        self.spn_workers.setValue(4)
        g.addWidget(self.spn_workers, 0, 5)
        self.chk_force = QCheckBox("覆盖已有 .zh.srt（重新生成）")
        self.chk_recursive = QCheckBox("包含子文件夹")
        self.chk_recursive.setChecked(True)
        g.addWidget(self.chk_force, 1, 0, 1, 3)
        g.addWidget(self.chk_recursive, 1, 3, 1, 3)
        self.btn_glossary = QPushButton("日语术语表 glossary.json")
        self.btn_glossary.clicked.connect(lambda: self.open_glossary("glossary.json"))
        g.addWidget(self.btn_glossary, 2, 0, 1, 2)
        self.btn_glossary_en = QPushButton("英语术语表 glossary_en.json")
        self.btn_glossary_en.clicked.connect(lambda: self.open_glossary("glossary_en.json"))
        g.addWidget(self.btn_glossary_en, 2, 2, 1, 2)
        hg = QLabel("补充作品人名与专名译名；保存后下次运行生效")
        hg.setObjectName("hint")
        g.addWidget(hg, 2, 4, 1, 2)
        self.btn_models = QPushButton("模型管理（导入 / 自动下载）")
        self.btn_models.setObjectName("accent")
        self.btn_models.clicked.connect(self.open_models)
        g.addWidget(self.btn_models, 3, 0, 1, 2)
        self.lbl_models = QLabel("")
        self.lbl_models.setObjectName("hint")
        self.lbl_models.setWordWrap(True)
        g.addWidget(self.lbl_models, 3, 2, 1, 4)
        l2.addLayout(g)
        root.addWidget(c2)

        act = QHBoxLayout()
        act.setSpacing(10)
        self.btn_start = QPushButton("开始生成字幕")
        self.btn_start.setObjectName("primary")
        self.btn_start.setMinimumHeight(42)
        self.btn_start.clicked.connect(self.start)
        self.btn_stop = QPushButton("停止")
        self.btn_stop.setObjectName("stop")
        self.btn_stop.setMinimumHeight(42)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop)
        act.addWidget(self.btn_start, 4)
        act.addWidget(self.btn_stop, 1)
        root.addLayout(act)

        self.pbar = QProgressBar()
        self.pbar.setRange(0, 1000)
        self.pbar.setValue(0)
        self.pbar.setFixedHeight(8)
        self.pbar.setTextVisible(False)
        root.addWidget(self.pbar)
        self.lbl_status = QLabel("就绪")
        self.lbl_status.setObjectName("status")
        root.addWidget(self.lbl_status)

        c3 = self._card()
        l3 = QVBoxLayout(c3)
        l3.setContentsMargins(16, 10, 16, 12)
        l3.setSpacing(6)
        h3 = QHBoxLayout()
        t4 = QLabel("运行日志")
        t4.setObjectName("cardTitle")
        h3.addWidget(t4)
        h3.addStretch(1)
        self.btn_clear_log = QPushButton("清空日志")
        self.btn_clear_log.clicked.connect(lambda: self.logv.clear())
        h3.addWidget(self.btn_clear_log)
        l3.addLayout(h3)
        self.logv = QPlainTextEdit()
        self.logv.setObjectName("logv")
        self.logv.setReadOnly(True)
        self.logv.setMaximumBlockCount(4000)
        self.logv.setMinimumHeight(110)
        l3.addWidget(self.logv)
        root.addWidget(c3, 2)

        foot = QLabel("日语 / 英语自动识别并翻译 · 默认模型随程序自带，可导入或自动下载 · 仅在视频同目录新增 .zh.srt，不改动原视频")
        foot.setObjectName("footer")
        foot.setAlignment(Qt.AlignCenter)
        root.addWidget(foot)
        self.setStyleSheet(QSS)

    def _log(self, msg):
        self.logv.appendPlainText(str(msg))
        sb = self.logv.verticalScrollBar()
        sb.setValue(sb.maximum())

    def add_paths(self, paths):
        added = 0
        for p in paths:
            if not p:
                continue
            ap = os.path.abspath(p)
            key = os.path.normcase(ap)
            if key in self._seen or not os.path.exists(ap):
                continue
            self._seen.add(key)
            self._inputs.append(ap)
            self.listw.addItem(ap + ("    （文件夹）" if os.path.isdir(ap) else ""))
            added += 1
        self.lbl_count.setText("已选 %d 项" % len(self._inputs))
        if added:
            self._log("已添加 %d 项。" % added)

    def pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "选择视频文件", "",
            "视频文件 (*.mkv *.mp4 *.avi *.mov *.wmv *.flv *.m4v *.ts *.webm *.rmvb *.rm *.mpg *.mpeg *.m2ts *.vob);;所有文件 (*.*)")
        if files:
            self.add_paths(files)

    def pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择视频所在文件夹", "")
        if d:
            self.add_paths([d])

    def remove_selected(self):
        if self.worker and self.worker.isRunning():
            return
        rows = sorted({i.row() for i in self.listw.selectedIndexes()}, reverse=True)
        for r in rows:
            self.listw.takeItem(r)
            p = self._inputs.pop(r)
            self._seen.discard(os.path.normcase(p))
        self.lbl_count.setText("已选 %d 项" % len(self._inputs))

    def clear_list(self):
        if self.worker and self.worker.isRunning():
            return
        self.listw.clear()
        self._inputs.clear()
        self._seen.clear()
        self.lbl_count.setText("已选 0 项")

    def refresh_models(self):
        self.paths = config.default_paths(self.base)
        st = model_manager.describe_active(self.base)
        def short(p):
            return os.path.basename(p) if p else "未设置"
        self.lbl_models.setText("当前模型：%s%s · %s%s" % (
            short(st["asr"]), "（自定义）" if st["asr_custom"] else "",
            short(st["llm"]), "（自定义）" if st["llm_custom"] else ""))

    def open_models(self):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "提示", "任务运行中，请完成后再管理模型。")
            return
        dlg = ModelDialog(self)
        dlg.changed.connect(self.refresh_models)
        dlg.exec()
        self.refresh_models()
        self._log("模型配置已刷新：识别=%s；翻译=%s" % (self.paths["whisper_model"], self.paths["llm_model"]))

    def open_glossary(self, name="glossary.json"):
        gp = os.path.join(self.base, name) if name == "glossary_en.json" else self.paths["glossary"]
        if not os.path.isfile(gp):
            try:
                with open(gp, "w", encoding="utf-8") as f:
                    f.write("{}\n")
            except Exception as ex:
                QMessageBox.warning(self, "术语表", str(ex))
                return
        try:
            if os.name == "nt":
                os.startfile(gp)
            else:
                import subprocess
                subprocess.Popen(["xdg-open", gp])
        except Exception as ex:
            QMessageBox.information(self, "术语表", "%s\n(%s)" % (gp, ex))

    def start(self):
        if self.worker and self.worker.isRunning():
            return
        if not self._inputs:
            QMessageBox.information(self, "提示", "请先添加视频文件或文件夹（可直接拖入列表）。")
            return
        self.refresh_models()
        wm, lm, le = self.paths["whisper_model"], self.paths["llm_model"], self.paths["llama_exe"]
        if not os.path.isdir(wm):
            QMessageBox.critical(self, "缺少模型", "找不到语音识别模型目录：\n%s\n\n可点击“模型管理”导入本地模型或自动下载。" % wm)
            return
        if not lm or not os.path.isfile(lm):
            QMessageBox.critical(self, "缺少模型", "找不到翻译模型（*.gguf）。\n\n可点击“模型管理”导入本地模型或自动下载。")
            return
        if not os.path.isfile(le):
            QMessageBox.critical(self, "缺少组件", "找不到翻译引擎：\n%s" % le)
            return
        opt = Options(base=self.base, lang=self.cmb_lang.currentData(), device=self.cmb_device.currentData(),
                      force=self.chk_force.isChecked(), recursive=self.chk_recursive.isChecked(),
                      llm_parallel=int(self.spn_workers.value()))
        self.logv.clear()
        self.pbar.setValue(0)
        self.lbl_status.setText("正在启动…")
        self._set_running(True)
        self.worker = Worker(list(self._inputs), opt)
        self.worker.log_sig.connect(self._log)
        self.worker.prog_sig.connect(self._on_prog)
        self.worker.done_sig.connect(self._on_done)
        self.worker.start()

    def stop(self):
        if self.worker and self.worker.isRunning():
            self.worker.stop()
            self.btn_stop.setEnabled(False)
            self.lbl_status.setText("正在停止（当前视频完成后结束）…")
            self._log("已请求停止，等待当前视频处理结束…")

    def _set_running(self, running):
        self.btn_start.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        for w in (self.chk_force, self.chk_recursive, self.cmb_lang, self.cmb_device,
                  self.spn_workers, self.btn_add_files, self.btn_add_dir, self.btn_remove, self.btn_clear,
                  self.btn_glossary, self.btn_glossary_en, self.btn_models):
            w.setEnabled(not running)

    def _on_prog(self, stage, done, total, name, sub):
        total = max(1, total)
        if stage == 1:
            v = 450.0 * (done + max(0.0, min(1.0, sub))) / total
            label, cur = "阶段 1/2 语音识别", min(done + (1 if sub < 1.0 else 0), total)
        else:
            v, cur, label = 450.0 + 550.0 * done / total, min(done, total), "阶段 2/2 AI 翻译"
        self.pbar.setValue(int(max(0, min(1000, v))))
        txt = "%s：%d/%d" % (label, cur, total)
        if name:
            txt += "  ·  " + name
        if stage == 1 and sub:
            txt += "  (%.0f%%)" % (sub * 100)
        self.lbl_status.setText(txt)

    def _on_done(self, reports):
        self._set_running(False)
        if self._close_when_done:
            self.close()
            return
        c = summarize(reports or [])
        if c.get("total"):
            self.pbar.setValue(1000)
        self.lbl_status.setText("完成：成功 %d，跳过 %d，失败 %d" % (c.get("ok", 0), c.get("skipped", 0), c.get("failed", 0)))
        msg = ("处理完成：\n\n成功生成字幕：%d 个（共 %d 行）\n已有字幕跳过：%d 个\n无对白跳过：%d 个\n"
               "非日语/英语未翻译：%d 个\n失败：%d 个\n已取消：%d 个\n\n字幕保存在各视频同目录，文件名 <视频名>.zh.srt。") % (
            c.get("ok", 0), c.get("lines", 0), c.get("skipped", 0), c.get("no_speech", 0),
            c.get("non_ja", 0), c.get("failed", 0), c.get("cancelled", 0))
        fails = [r for r in (reports or []) if r.get("status") == "failed"]
        if fails:
            msg += "\n\n失败明细：\n" + "\n".join("· %s：%s" % (os.path.basename(r.get("video", "")), str(r.get("note", ""))[:100]) for r in fails[:8])
        QMessageBox.information(self, "完成", msg)

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            r = QMessageBox.question(self, "退出", "任务仍在进行中，确定停止并退出吗？",
                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                e.ignore()
                return
            self._close_when_done = True
            self.worker.stop()
            self.lbl_status.setText("正在停止并清理，请稍候…")
            e.ignore()
            return
        e.accept()
