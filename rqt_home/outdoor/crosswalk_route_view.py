"""Wait point selector. Preview plus an operator 'wait here' request (AI-off tests)."""
import math
import time

from python_qt_binding.QtCore import QPointF, Qt
from python_qt_binding.QtGui import QColor, QPainter, QPen
from python_qt_binding.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from crosswalk_routes import active_routes


class Segment(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(134, 48)

    def paintEvent(self, event):
        dx, dy = self.delta
        scale = min(110 / max(abs(dx), 0.01), 29 / max(abs(dy), 0.01))
        a = QPointF(67 - dx * scale / 2, 24 + dy * scale / 2)
        b = QPointF(134 - a.x(), 48 - a.y())
        pen = QPainter(self)
        pen.setRenderHint(QPainter.Antialiasing)
        pen.setPen(QPen(QColor('#627f9e'), 2, Qt.DashLine))
        pen.drawLine(a, b)
        pen.setPen(Qt.NoPen)
        for point, color in ((a, '#175ad0'), (b, '#08764e')):
            pen.setBrush(QColor(color))
            pen.drawEllipse(point, 5, 5)
        pen.end()


class RouteView(QFrame):
    def __init__(self, monitor, line, on_wait_here=None):
        super().__init__()
        self.monitor = monitor
        self.on_wait_here = on_wait_here
        self.key = None
        self.choice = QComboBox()
        self.choice.setMinimumWidth(148)
        self.choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.apply = QPushButton('미리보기 적용')
        self.apply.setToolTip('실기 미션, 도착 판정 및 주행 명령은 변경하지 않습니다.')
        self.wait_here = QPushButton('현재 위치에서 대기')
        self.wait_here.setToolTip('선택한 순위의 출구로, 접근·정렬을 생략하고 현재 위치에서 신호를 대기합니다.\n'
                                  '통제된 시험장 전용 · 로봇의 수동 시험(mock_test)이 켜져 있어야 적용됩니다.')
        self.wait_here.clicked.connect(self._emit_wait_here)
        line.addSpacing(6)
        line.addWidget(QLabel('대기점'))
        line.addWidget(self.choice)
        line.addWidget(self.apply)
        line.addWidget(self.wait_here)
        self.setObjectName('card')
        box = QHBoxLayout(self)
        box.setContentsMargins(12, 0, 10, 0)
        self.segment = Segment()
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setWordWrap(True)
        close = QPushButton('닫기')
        box.addWidget(self.segment)
        box.addWidget(self.detail, 1)
        box.addWidget(close)
        close.clicked.connect(self.hide)
        self.choice.currentIndexChanged.connect(self.hide)
        self.apply.clicked.connect(self.open_route)
        self.hide()
        self.refresh(time.monotonic())

    def open_route(self):
        selected = self.choice.currentData()
        self.refresh(time.monotonic())
        if selected and self.choice.currentData() == selected and self.apply.isEnabled():
            self.show()

    def _emit_wait_here(self):
        route = self.choice.currentData()
        self.refresh(time.monotonic())
        if (route and self.choice.currentData() == route and self.wait_here.isEnabled()
                and self.on_wait_here):
            self.on_wait_here(route.rank)

    def refresh(self, now):
        data = active_routes(self.monitor, now)
        key = data[:2] if data else ()
        if key != self.key:
            self.key = key
            self.hide()
            self.choice.clear()
            self.choice.addItem('순위 선택' if data else '횡단 미션 대기')
            for route in data[1] if data else ():
                self.choice.addItem(f'{route.rank}순위 → {route.exit}', route)
                self.choice.setItemData(self.choice.count() - 1,
                                        f'{route.wait} → {route.exit}', Qt.ToolTipRole)
        route = self.choice.currentData()
        self.choice.setEnabled(bool(data))
        self.apply.setEnabled(bool(route and data and data[2]))
        self.wait_here.setEnabled(bool(route and data and data[2] and self.on_wait_here))
        if not self.apply.isEnabled():
            self.hide()
            self.apply.setToolTip('현재 지도 위치 수신 대기' if route else '활성 횡단 미션에서 대기점을 선택하세요.')
            return
        self.apply.setToolTip('직선 참고용 · 정지, 도착 처리, 출발 명령 없음')
        x, y = data[2]
        tx, ty = route.point
        self.segment.delta = tx - x, ty - y
        self.segment.update()
        self.detail.setText(
            f'{route.rank}순위 {route.wait}의 출구 매칭   ·   현재 위치 ({x:.2f}, {y:.2f}) → '
            f'{route.exit} ({tx:.2f}, {ty:.2f})   ·   직선 {math.hypot(tx-x, ty-y):.2f} m\n'
            '미리보기 전용 · 장애물과 횡단구역을 검사하지 않은 직선입니다. 실제 미션은 그대로 진행됩니다.')
