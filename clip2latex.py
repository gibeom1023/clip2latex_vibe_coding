import base64
import io
import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import requests
from PIL import Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QStyle,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "Clip2LaTeX"
DB_PATH = os.path.join(os.path.dirname(__file__), "clip2latex_history.db")
OPENAI_API_URL = "https://api.openai.com/v1/responses"
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")


@dataclass
class InputPayload:
    input_type: str  # text | image | none
    text: Optional[str] = None
    image: Optional[Image.Image] = None


class HistoryManager:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_db()

    def _init_db(self) -> None:
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                input_type TEXT NOT NULL,
                source_text TEXT,
                latex_text TEXT NOT NULL
            )
            """
        )
        conn.commit()
        conn.close()

    def add(self, input_type: str, source_text: str, latex_text: str) -> None:
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO history (created_at, input_type, source_text, latex_text) VALUES (?, ?, ?, ?)",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), input_type, source_text, latex_text),
        )
        conn.commit()
        conn.close()

    def list_recent(self, limit: int = 20):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute(
            "SELECT id, created_at, input_type, source_text, latex_text FROM history ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = cur.fetchall()
        conn.close()
        return rows

    def get_by_id(self, record_id: int):
        conn = sqlite3.connect(self.db_path)
        cur = conn.cursor()
        cur.execute(
            "SELECT id, created_at, input_type, source_text, latex_text FROM history WHERE id = ?",
            (record_id,),
        )
        row = cur.fetchone()
        conn.close()
        return row


class TextLatexConverter:
    GREEK = {
        "alpha": r"\alpha",
        "beta": r"\beta",
        "gamma": r"\gamma",
        "delta": r"\delta",
        "epsilon": r"\epsilon",
        "theta": r"\theta",
        "lambda": r"\lambda",
        "mu": r"\mu",
        "pi": r"\pi",
        "sigma": r"\sigma",
        "phi": r"\phi",
        "omega": r"\omega",
    }

    def convert(self, text: str) -> str:
        s = text.strip()
        if not s:
            return ""

        s = self._replace_phrases(s)
        s = self._replace_functions(s)
        s = self._replace_sum_and_integral_tokens(s)
        s = self._replace_greek(s)
        s = self._replace_frac_simple(s)
        s = self._replace_sub_sup(s)
        s = self._cleanup(s)
        return s

    def _replace_phrases(self, s: str) -> str:
        integral_pattern = re.compile(
            r"integral\s+from\s+(.+?)\s+to\s+(.+?)\s+of\s+(.+?)\s+d([a-zA-Z])$",
            re.IGNORECASE,
        )
        m = integral_pattern.match(s)
        if m:
            lower, upper, expr, var = m.groups()
            return rf"\int_{{{lower.strip()}}}^{{{upper.strip()}}} {expr.strip()} \, d{var}"

        derivative_pattern = re.compile(
            r"d/d([a-zA-Z])\s+(.+)$",
            re.IGNORECASE,
        )
        m = derivative_pattern.match(s)
        if m:
            var, expr = m.groups()
            return rf"\frac{{d}}{{d{var}}} {expr.strip()}"

        return s

    def _replace_functions(self, s: str) -> str:
        patterns = {
            r"sqrt\((.*?)\)": r"\\sqrt{\1}",
            r"sin\((.*?)\)": r"\\sin\left(\1\right)",
            r"cos\((.*?)\)": r"\\cos\left(\1\right)",
            r"tan\((.*?)\)": r"\\tan\left(\1\right)",
            r"log\((.*?)\)": r"\\log\left(\1\right)",
            r"ln\((.*?)\)": r"\\ln\left(\1\right)",
        }
        for pattern, repl in patterns.items():
            s = re.sub(pattern, repl, s)
        return s

    def _replace_sum_and_integral_tokens(self, s: str) -> str:
        s = re.sub(
            r"sum_\((.*?)\)\^\((.*?)\)",
            lambda m: rf"\sum_{{{m.group(1)}}}^{{{m.group(2)}}}",
            s,
        )
        s = re.sub(
            r"sum_\((.*?)\)\^([^\s]+)",
            lambda m: rf"\sum_{{{m.group(1)}}}^{{{m.group(2)}}}",
            s,
        )
        s = re.sub(
            r"int_\((.*?)\)\^\((.*?)\)",
            lambda m: rf"\int_{{{m.group(1)}}}^{{{m.group(2)}}}",
            s,
        )
        s = re.sub(
            r"int_([^\s]+)\^([^\s]+)",
            lambda m: rf"\int_{{{m.group(1)}}}^{{{m.group(2)}}}",
            s,
        )
        return s

    def _replace_greek(self, s: str) -> str:
        for name, latex in self.GREEK.items():
            s = re.sub(rf"\b{name}\b", latex, s)
        return s

    def _replace_frac_simple(self, s: str) -> str:
        # Conservative replacement: plain token/plain token only
        return re.sub(
            r"\b([A-Za-z0-9]+)\s*/\s*([A-Za-z0-9]+)\b",
            lambda m: rf"\frac{{{m.group(1)}}}{{{m.group(2)}}}",
            s,
        )

    def _replace_sub_sup(self, s: str) -> str:
        s = re.sub(
            r"([A-Za-z0-9\)\]])_\((.*?)\)",
            lambda m: rf"{m.group(1)}_{{{m.group(2)}}}",
            s,
        )
        s = re.sub(
            r"([A-Za-z0-9\)\]])\^\((.*?)\)",
            lambda m: rf"{m.group(1)}^{{{m.group(2)}}}",
            s,
        )
        s = re.sub(
            r"([A-Za-z0-9\}])_([A-Za-z0-9+-]+)",
            lambda m: rf"{m.group(1)}_{{{m.group(2)}}}",
            s,
        )
        s = re.sub(
            r"([A-Za-z0-9\}\]])\^([A-Za-z0-9+-]+)",
            lambda m: rf"{m.group(1)}^{{{m.group(2)}}}",
            s,
        )
        return s

    def _cleanup(self, s: str) -> str:
        s = re.sub(r"\s+", " ", s).strip()
        s = s.replace("\\ ", "\\")
        return s


class OpenAIImageToLatex:
    def __init__(self, api_key: str, model: str = OPENAI_MODEL):
        self.api_key = api_key
        self.model = model

    def available(self) -> bool:
        return bool(self.api_key.strip())

    def convert(self, image: Image.Image) -> str:
        if not self.available():
            raise RuntimeError("OPENAI_API_KEY 환경변수가 없습니다.")

        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        b64 = base64.b64encode(buffer.getvalue()).decode("utf-8")

        prompt = (
            "You are an OCR-to-LaTeX engine for mathematical expressions. "
            "Read the image and return only valid LaTeX for the main equation or expression. "
            "Do not include markdown fences, explanations, or surrounding text. "
            "If there are multiple expressions, return the most prominent one."
        )

        payload = {
            "model": self.model,
            "input": [
                {
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": prompt},
                        {
                            "type": "input_image",
                            "image_url": f"data:image/png;base64,{b64}",
                        },
                    ],
                }
            ],
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        response = requests.post(OPENAI_API_URL, headers=headers, json=payload, timeout=90)
        if response.status_code >= 400:
            raise RuntimeError(f"API 오류 {response.status_code}: {response.text}")

        data = response.json()
        text = self._extract_text(data)
        return self._cleanup_latex(text)

    def _extract_text(self, data: dict) -> str:
        if isinstance(data.get("output_text"), str) and data.get("output_text").strip():
            return data["output_text"].strip()

        output = data.get("output", [])
        texts = []
        for item in output:
            for content in item.get("content", []):
                if content.get("type") in {"output_text", "text"}:
                    value = content.get("text", "")
                    if value:
                        texts.append(value)
        joined = "\n".join(texts).strip()
        if not joined:
            raise RuntimeError("응답에서 텍스트를 찾지 못했습니다.")
        return joined

    def _cleanup_latex(self, s: str) -> str:
        s = s.strip()
        s = re.sub(r"^```(?:latex)?", "", s).strip()
        s = re.sub(r"```$", "", s).strip()
        return s


class ClipboardReader:
    def __init__(self, app: QApplication):
        self.clipboard = app.clipboard()

    def read(self) -> InputPayload:
        mime = self.clipboard.mimeData()
        if mime is None:
            return InputPayload(input_type="none")

        if mime.hasImage():
            image = self.clipboard.image()
            pil_img = self.qimage_to_pil(image)
            if pil_img is not None:
                return InputPayload(input_type="image", image=pil_img)

        text = self.clipboard.text().strip()
        if text:
            return InputPayload(input_type="text", text=text)

        return InputPayload(input_type="none")

    @staticmethod
    def qimage_to_pil(qimage: QImage) -> Optional[Image.Image]:
        if qimage.isNull():
            return None
        qimage = qimage.convertToFormat(QImage.Format_RGBA8888)
        width = qimage.width()
        height = qimage.height()
        ptr = qimage.bits()
        data = bytes(ptr)
        return Image.frombytes("RGBA", (width, height), data)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1200, 760)

        self.history = HistoryManager(DB_PATH)
        self.text_converter = TextLatexConverter()
        self.image_converter = OpenAIImageToLatex(api_key=OPENAI_API_KEY)
        self.clipboard_reader = ClipboardReader(QApplication.instance())

        self.current_input = InputPayload(input_type="none")
        self.tray_icon: Optional[QSystemTrayIcon] = None

        self._build_ui()
        self._create_tray()
        self._load_history()

        self.clip_timer = QTimer(self)
        self.clip_timer.timeout.connect(self._poll_clipboard_status)
        self.clip_timer.start(1200)

    def _build_ui(self):
        central = QWidget()
        root = QVBoxLayout(central)

        controls = QHBoxLayout()
        self.status_label = QLabel("입력 종류: 없음")
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["자동", "텍스트 수식", "이미지 수식"])

        self.load_clip_btn = QPushButton("클립보드 가져오기")
        self.load_clip_btn.clicked.connect(self.load_from_clipboard)

        self.load_file_btn = QPushButton("이미지 파일 열기")
        self.load_file_btn.clicked.connect(self.load_image_file)

        self.convert_btn = QPushButton("LaTeX 변환")
        self.convert_btn.clicked.connect(self.convert_current)

        self.copy_btn = QPushButton("결과 복사")
        self.copy_btn.clicked.connect(self.copy_result)

        controls.addWidget(self.status_label)
        controls.addStretch(1)
        controls.addWidget(QLabel("모드:"))
        controls.addWidget(self.mode_combo)
        controls.addWidget(self.load_clip_btn)
        controls.addWidget(self.load_file_btn)
        controls.addWidget(self.convert_btn)
        controls.addWidget(self.copy_btn)

        splitter = QSplitter(Qt.Horizontal)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("원본 텍스트 입력 / 붙여넣기"))
        self.input_text = QPlainTextEdit()
        self.input_text.setPlaceholderText("텍스트 수식을 붙여넣거나 클립보드에서 가져오십시오.")
        left_layout.addWidget(self.input_text)

        left_layout.addWidget(QLabel("이미지 미리보기"))
        self.image_label = QLabel("이미지 없음")
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setMinimumHeight(260)
        self.image_label.setStyleSheet("border: 1px solid #999; background: #fafafa;")
        self.image_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        left_layout.addWidget(self.image_label)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(QLabel("변환 결과 (LaTeX)"))
        self.output_text = QTextEdit()
        self.output_text.setPlaceholderText("변환 결과가 여기에 표시됩니다.")
        right_layout.addWidget(self.output_text)

        right_layout.addWidget(QLabel("최근 변환 이력"))
        self.history_list = QListWidget()
        self.history_list.itemClicked.connect(self.load_history_item)
        right_layout.addWidget(self.history_list)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        root.addLayout(controls)
        root.addWidget(splitter)
        self.setCentralWidget(central)

    def _create_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self)
        icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        tray.setIcon(icon)
        tray.setToolTip(APP_NAME)

        show_action = QAction("보이기", self)
        show_action.triggered.connect(self.showNormal)
        quit_action = QAction("종료", self)
        quit_action.triggered.connect(QApplication.instance().quit)
        tray_menu = QMenu()
        tray_menu.addAction(show_action)
        tray_menu.addAction(quit_action)
        tray.setContextMenu(tray_menu)
        tray.activated.connect(self._tray_activated)
        tray.show()
        self.tray_icon = tray

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.showNormal()
            self.activateWindow()

    def _poll_clipboard_status(self):
        payload = self.clipboard_reader.read()
        if payload.input_type == "text":
            self.status_label.setText("입력 종류: 클립보드에 텍스트 감지")
        elif payload.input_type == "image":
            self.status_label.setText("입력 종류: 클립보드에 이미지 감지")
        else:
            if self.current_input.input_type == "none":
                self.status_label.setText("입력 종류: 없음")

    def load_from_clipboard(self):
        payload = self.clipboard_reader.read()
        self.current_input = payload

        if payload.input_type == "text":
            self.input_text.setPlainText(payload.text or "")
            self._clear_image_preview()
            self.status_label.setText("입력 종류: 텍스트")
        elif payload.input_type == "image":
            self._show_pil_image(payload.image)
            self.input_text.clear()
            self.status_label.setText("입력 종류: 이미지")
        else:
            QMessageBox.information(self, APP_NAME, "클립보드에 텍스트나 이미지가 없습니다.")

    def load_image_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "이미지 파일 선택",
            "",
            "Images (*.png *.jpg *.jpeg *.bmp *.webp)",
        )
        if not path:
            return
        image = Image.open(path).convert("RGBA")
        self.current_input = InputPayload(input_type="image", image=image)
        self._show_pil_image(image)
        self.input_text.clear()
        self.status_label.setText(f"입력 종류: 이미지 파일 ({os.path.basename(path)})")

    def _clear_image_preview(self):
        self.image_label.setText("이미지 없음")
        self.image_label.setPixmap(QPixmap())
        if self.current_input.input_type == "image":
            self.current_input = InputPayload(input_type="none")

    def _show_pil_image(self, image: Optional[Image.Image]):
        if image is None:
            self._clear_image_preview()
            return

        rgb = image.convert("RGBA")
        data = rgb.tobytes("raw", "RGBA")
        qimage = QImage(data, rgb.width, rgb.height, QImage.Format_RGBA8888)
        pixmap = QPixmap.fromImage(qimage)
        scaled = pixmap.scaled(
            self.image_label.size(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self.image_label.setPixmap(scaled)
        self.image_label.setText("")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.current_input.input_type == "image" and self.current_input.image is not None:
            self._show_pil_image(self.current_input.image)

    def convert_current(self):
        mode = self.mode_combo.currentText()
        source_text = self.input_text.toPlainText().strip()

        # 자동 모드에서는 텍스트 박스에 내용이 있으면 텍스트를 우선한다.
        if mode == "자동" and source_text:
            self._convert_text(source_text)
            return

        if mode == "텍스트 수식":
            if not source_text:
                QMessageBox.warning(self, APP_NAME, "텍스트 입력이 없습니다.")
                return
            self._convert_text(source_text)
            return

        if mode == "이미지 수식":
            if self.current_input.input_type != "image" or self.current_input.image is None:
                QMessageBox.warning(self, APP_NAME, "이미지 입력이 없습니다.")
                return
            self._convert_image_current()
            return

        if self.current_input.input_type == "image" and self.current_input.image is not None:
            self._convert_image_current()
            return

        QMessageBox.warning(self, APP_NAME, "변환할 입력이 없습니다.")

    def _convert_text(self, source_text: str):
        latex = self.text_converter.convert(source_text)
        self.output_text.setPlainText(latex)
        self.history.add("text", source_text, latex)
        self._load_history()
        self.status_label.setText("입력 종류: 텍스트 / 변환 완료")

    def _convert_image_current(self):
        try:
            self.status_label.setText("입력 종류: 이미지 / 변환 중...")
            QApplication.processEvents()
            latex = self.image_converter.convert(self.current_input.image)
            self.output_text.setPlainText(latex)
            self.history.add("image", "[image]", latex)
            self._load_history()
            self.status_label.setText("입력 종류: 이미지 / 변환 완료")
        except Exception as exc:
            QMessageBox.critical(self, APP_NAME, str(exc))
            self.status_label.setText("입력 종류: 이미지 / 오류")

    def copy_result(self):
        text = self.output_text.toPlainText().strip()
        if not text:
            QMessageBox.information(self, APP_NAME, "복사할 결과가 없습니다.")
            return
        QGuiApplication.clipboard().setText(text)
        self.status_label.setText("결과를 클립보드에 복사했습니다.")

    def _load_history(self):
        self.history_list.clear()
        for record_id, created_at, input_type, source_text, latex_text in self.history.list_recent(20):
            preview = latex_text.replace("\n", " ")[:60]
            item = QListWidgetItem(f"[{created_at}] {input_type} | {preview}")
            item.setData(Qt.UserRole, record_id)
            self.history_list.addItem(item)

    def load_history_item(self, item: QListWidgetItem):
        record_id = item.data(Qt.UserRole)
        row = self.history.get_by_id(record_id)
        if not row:
            return
        _, created_at, input_type, source_text, latex_text = row
        self.output_text.setPlainText(latex_text)
        if input_type == "text":
            self.input_text.setPlainText(source_text or "")
            self._clear_image_preview()
            self.status_label.setText(f"이력 로드: {created_at} / 텍스트")
        else:
            self.status_label.setText(f"이력 로드: {created_at} / 이미지")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
