QSS = """
QMainWindow, QWidget#root {
    background: #F3F3F3;
}
QFrame#card {
    background: #FFFFFF;
    border: 1px solid #E5E5E5;
    border-radius: 8px;
}
QLabel {
    background: transparent;
}
QLabel#badge {
    background: #0067C0;
    color: #FFFFFF;
    border-radius: 10px;
    font-size: 17pt;
    font-weight: 700;
}
QLabel#badgeIcon {
    background: transparent;
}
QLabel#appTitle {
    font-size: 19pt;
    font-weight: 700;
    color: #1A1A1A;
}
QLabel#appSub {
    color: #5C5C5C;
    font-size: 9.5pt;
}
QLabel#version {
    color: #8A8A8A;
    font-size: 9pt;
}
QLabel#cardTitle {
    font-size: 11pt;
    font-weight: 600;
    color: #1A1A1A;
}
QLabel#hint {
    color: #8A8A8A;
    font-size: 9pt;
}
QLabel#chip {
    background: #E5F1FB;
    color: #005A9E;
    border-radius: 10px;
    padding: 2px 10px;
    font-size: 9pt;
}
QLabel#status {
    color: #444444;
    font-size: 9.5pt;
}
QLabel#footer {
    color: #8A8A8A;
    font-size: 8.5pt;
}
QPushButton {
    background: #FFFFFF;
    border: 1px solid #D6D6D6;
    border-radius: 6px;
    padding: 6px 14px;
    min-height: 20px;
}
QPushButton:hover {
    background: #F5F5F5;
}
QPushButton:pressed {
    background: #EDEDED;
}
QPushButton:disabled {
    color: #A6A6A6;
    background: #F7F7F7;
    border-color: #E5E5E5;
}
QPushButton#primary {
    background: #0067C0;
    color: #FFFFFF;
    border: 1px solid #005FB8;
    border-radius: 6px;
    font-size: 11pt;
    font-weight: 600;
    padding: 8px 20px;
}
QPushButton#primary:hover {
    background: #1A75C4;
}
QPushButton#primary:pressed {
    background: #005A9E;
}
QPushButton#primary:disabled {
    background: #B3D2EE;
    border-color: #B3D2EE;
    color: #FFFFFF;
}
QPushButton#accent {
    background: #E5F1FB;
    color: #005A9E;
    border: 1px solid #BBD9F2;
    font-weight: 600;
}
QPushButton#accent:hover {
    background: #D4E9FA;
}
QPushButton#accent:pressed {
    background: #C2DFF6;
}
QPushButton#stop {
    color: #C42B1C;
}
QPushButton#stop:disabled {
    color: #C9C9C9;
}
QListWidget#dropList {
    background: #FFFFFF;
    border: 1px dashed #C8C8C8;
    border-radius: 6px;
    padding: 4px;
    outline: none;
}
QListWidget#dropList::item {
    padding: 5px 6px;
    border-radius: 4px;
}
QListWidget#dropList::item:hover {
    background: #F5F5F5;
}
QListWidget#dropList::item:selected {
    background: #E5F1FB;
    color: #1A1A1A;
}
QComboBox, QSpinBox {
    background: #FFFFFF;
    border: 1px solid #D6D6D6;
    border-radius: 6px;
    padding: 5px 10px;
    min-height: 22px;
    selection-background-color: #E5F1FB;
    selection-color: #1A1A1A;
}
QComboBox:hover, QSpinBox:hover {
    border-color: #B8B8B8;
}
QComboBox:focus, QSpinBox:focus {
    border-color: #0067C0;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background: #FFFFFF;
    border: 1px solid #D6D6D6;
    outline: none;
    selection-background-color: #E5F1FB;
    selection-color: #1A1A1A;
}
QSpinBox::up-button, QSpinBox::down-button {
    width: 16px;
    border: none;
    background: transparent;
}
QCheckBox {
    spacing: 8px;
    background: transparent;
}
QLineEdit {
    background: #FFFFFF;
    border: 1px solid #D6D6D6;
    border-radius: 6px;
    padding: 5px 10px;
    min-height: 22px;
    color: #333333;
}
QLineEdit:focus {
    border-color: #0067C0;
}
QTabWidget::pane {
    background: #FFFFFF;
    border: 1px solid #E5E5E5;
    border-radius: 8px;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    color: #5C5C5C;
    padding: 8px 16px;
    border: none;
    border-bottom: 2px solid transparent;
    font-size: 10pt;
}
QTabBar::tab:selected {
    color: #0067C0;
    border-bottom: 2px solid #0067C0;
    font-weight: 600;
}
QTabBar::tab:hover {
    color: #1A1A1A;
}
QProgressBar {
    background: #E6E6E6;
    border: none;
    border-radius: 4px;
}
QProgressBar::chunk {
    background: #0067C0;
    border-radius: 4px;
}
QPlainTextEdit#logv {
    font-family: "Consolas", "Microsoft YaHei UI";
    font-size: 9pt;
    background: #FAFAFA;
    border: 1px solid #ECECEC;
    border-radius: 6px;
    padding: 6px;
    color: #333333;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #C8C8C8;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #A8A8A8;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
"""
