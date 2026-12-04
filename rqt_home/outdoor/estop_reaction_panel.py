"""Select the robot's E-stop reaction mode (none / anchor / sit).

Stages the string parameter ``estop_reaction`` on ``/tron_robot_client``.
Clicking a checkbox only stages the choice (마크 미저장); the Fullstack 저장
button applies it, and 불러오기 discards staging back to the robot's value.
The three modes are mutually exclusive, so the checkboxes act as radio buttons.
"""
import time

from python_qt_binding.QtWidgets import (
    QButtonGroup, QCheckBox, QGroupBox, QHBoxLayout, QLabel, QVBoxLayout)
from rcl_interfaces.srv import GetParameters, SetParametersAtomically
from rclpy.parameter import Parameter, parameter_value_to_python


NODE = '/tron_robot_client'
PARAM = 'estop_reaction'
# (value, label). Order is also the display order, left to right.
MODES = [
    ('none', '없음'),
    ('anchor', '위치 유지'),
    ('sit', '앉기→기립'),
]
TOOLTIPS = {
    'none': '비상정지 중 부가 동작 없음(선 채 interlock만). 가장 보수적.',
    'anchor': '비상정지 중 진입 지점으로 위치 보정 홀드(estop_hold).',
    'sit': '누르면 앉고, 앉음 확인 후 중간자세로 올라와 유지. 풀면 지연(기본 2초) 뒤 일어섬.',
}


class EstopReactionPanel(QGroupBox):
    def __init__(self, node, changed=None):
        super().__init__('비상정지 반응 모드')
        self.node = node
        self.changed = changed or (lambda: None)
        self.reader = node.create_client(GetParameters, NODE + '/get_parameters')
        self.writer = node.create_client(SetParametersAtomically, NODE + '/set_parameters_atomically')

        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.boxes = {}
        for value, label in MODES:
            box = QCheckBox(label)
            box.setObjectName(f'estopReaction_{value}')
            box.setToolTip(TOOLTIPS[value])
            box.setEnabled(False)
            self.group.addButton(box)
            self.boxes[value] = box
            row.addWidget(box)
            box.clicked.connect(lambda _checked, v=value: self.stage(v))
        layout.addLayout(row)
        self.result = QLabel('연결 대기')
        self.result.setObjectName('estopReactionResult')
        self.result.setWordWrap(True)
        layout.addWidget(self.result)

        self.current = None       # last confirmed robot value
        self.staged = None        # operator's unsaved choice (None = none staged)
        self.future = None
        self.pending = None       # ('write', value) | ('read', None)
        self.deadline = 0.0
        self.next_read = 0.0

    @property
    def dirty(self):
        return self.staged is not None and self.staged != self.current

    @property
    def busy(self):
        return self.pending is not None and self.pending[0] == 'write'

    def stage(self, value):
        if self.busy:
            self.reflect()
            return
        self.staged = None if value == self.current else value
        self.reflect()
        self.result.setText(
            f'미저장: {value} · 저장을 눌러 적용' if self.dirty else (
                f'현재: {self.current}' if self.current else '연결 대기'))
        self.changed()

    def discard(self):
        """불러오기: drop the staged choice, show the robot's value."""
        self.staged = None
        self.reflect()
        self.changed()

    def apply(self):
        """저장: write the staged choice. Returns True when a write started."""
        if not self.dirty or self.busy:
            return False
        if not self.writer.service_is_ready():
            self.result.setText('set_parameters 연결 대기 · 저장 불가')
            return False
        if self.future is not None:
            return False
        value = self.staged
        param = Parameter(PARAM, value=value).to_parameter_msg()
        try:
            self.future = self.writer.call_async(
                SetParametersAtomically.Request(parameters=[param]))
        except Exception as error:
            self.result.setText(f'저장 실패 · {error}')
            return False
        self.pending = ('write', value)
        self.deadline = time.monotonic() + 5
        self.result.setText(f'{value} 저장 중')
        self.set_enabled(False)
        return True

    def poll(self, now):
        if self.future is None:
            if now >= self.next_read and self.reader.service_is_ready():
                self.future = self.reader.call_async(GetParameters.Request(names=[PARAM]))
                self.pending = ('read', None)
                self.deadline = now + 5
            elif self.current is None and not self.reader.service_is_ready():
                self.result.setText('노드 연결 대기')
            return
        if self.future.done():
            self.finish(now)
        elif now >= self.deadline:
            self.future.cancel()
            kind = self.pending[0] if self.pending else '?'
            self.future = None
            self.pending = None
            self.result.setText(f'{kind} 시간 초과')
            self.next_read = now + 1.0

    def finish(self, now):
        kind, value = self.pending
        try:
            reply = self.future.result()
        except Exception as error:
            self.result.setText(f'{kind} 실패 · {error}')
            self.future = None
            self.pending = None
            self.next_read = now + 1.0
            self.reflect()
            self.set_enabled(True)
            return
        self.future = None
        self.pending = None
        if kind == 'write':
            if reply.result.successful:
                self.current = value
                self.staged = None
                self.result.setText(f'{value} 적용 확인')
            else:
                self.result.setText(f'저장 거부 · {reply.result.reason}')
            self.next_read = now + 0.5
        else:
            cur = parameter_value_to_python(reply.values[0]) if reply.values else None
            if isinstance(cur, str):
                self.current = cur
                if not self.dirty:
                    self.result.setText(f'현재: {cur}')
            else:
                self.result.setText('estop_reaction 미수신')
            self.next_read = now + 2.0
        self.reflect()
        self.set_enabled(True)
        self.changed()

    def reflect(self):
        shown = self.staged if self.dirty else self.current
        for v, box in self.boxes.items():
            box.blockSignals(True)
            box.setChecked(v == shown)
            box.blockSignals(False)

    def set_enabled(self, enabled):
        for box in self.boxes.values():
            box.setEnabled(enabled and self.future is None)

    def shutdown(self):
        if self.future is not None and not self.future.done():
            self.future.cancel()
        self.node.destroy_client(self.reader)
        self.node.destroy_client(self.writer)
