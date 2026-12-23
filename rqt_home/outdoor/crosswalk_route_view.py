"""Wait point selector. Preview plus an operator 'wait here' request (AI-off tests)."""
import math
import time

from python_qt_binding.QtCore import QPointF, Qt
from python_qt_binding.QtGui import QColor, QPainter, QPen
from python_qt_binding.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from crosswalk_monitor import STATUS
from crosswalk_routes import active_routes, exit_request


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
    def __init__(self, monitor, line, on_select_exit=None):
        super().__init__()
        self.monitor = monitor
        self.on_select_exit = on_select_exit
        self.key = None
        self.choice = QComboBox()
        self.choice.setMinimumWidth(148)
        self.choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.apply = QPushButton('미리보기 적용')
        self.apply.setToolTip('실기 미션, 도착 판정 및 주행 명령은 변경하지 않습니다.')
        self.select_exit = QPushButton('현재 위치에서 대기…')
        self.select_exit.clicked.connect(self._emit_select_exit)
        line.addSpacing(6)
        line.addWidget(QLabel('대기점'))
        line.addWidget(self.choice)
        line.addWidget(self.apply)
        line.addWidget(self.select_exit)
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

    def _emit_select_exit(self):
        route = self.choice.currentData()
        self.refresh(time.monotonic())
        if (route and self.choice.currentData() == route and self.select_exit.isEnabled()
                and self.on_select_exit):
            self.on_select_exit(route)

    def refresh(self, now):
        data = active_routes(self.monitor, now)
        status = self.monitor.recent(STATUS, now, 2)
        waiting = status.get('operation_state') == 'WORKING' and status.get('task_id')
        placeholder = '횡단 정보 대기' if waiting else '횡단 미션 대기'
        key = data[:2] if data else ()
        if key != self.key:
            self.key = key
            self.hide()
            self.choice.clear()
            self.choice.addItem('순위 선택' if data else placeholder)
            for route in data[1] if data else ():
                self.choice.addItem(f'{route.rank}순위 → {route.exit}', route)
                self.choice.setItemData(self.choice.count() - 1,
                                        f'{route.wait} → {route.exit}', Qt.ToolTipRole)
        if not data and self.choice.currentText() != placeholder:
            self.choice.setItemText(0, placeholder)
        route = self.choice.currentData()
        self.choice.setEnabled(bool(data))
        self.apply.setEnabled(bool(route and data and data[2]))
        allowed = bool(self.on_select_exit and exit_request(self.monitor, route, now))
        self.select_exit.setEnabled(allowed)
        waiting = self.monitor.phase(now) == 'PERMIT'
        self.select_exit.setText('출구 변경…' if waiting else '현재 위치에서 대기…')
        if waiting:
            tip = ('현재 위치를 유지하고 출구만 변경합니다. 새 승인이 필요합니다.' if allowed else
                   '확정된 출구와 다른 순위를 선택하세요. 위치·정렬·정지 상태 및 출구 확인이 필요합니다.')
        else:
            tip = ('이동·회전을 중단하고 현재 대기구역과 방향을 확인합니다.' if allowed else
                   '대기점 이동·정렬 중 위치와 출구 매칭, 시험 설정이 필요합니다.')
        self.select_exit.setToolTip(tip)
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
