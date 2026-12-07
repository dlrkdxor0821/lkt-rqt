"""Outdoor rqt editor. Only the Save action writes ROS parameters."""
import json
import math
import time

from python_qt_binding.QtCore import QEvent, QObject, QSignalBlocker, Qt, QTimer
from python_qt_binding.QtWidgets import (
    QAbstractSpinBox, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)
from rcl_interfaces.srv import DescribeParameters, GetParameters, SetParametersAtomically
from rclpy.parameter import Parameter, parameter_value_to_python
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from rqt_gui_py.plugin import Plugin
from std_msgs.msg import String

from default_fields import DEFAULT_GROUPS
from estop_panel import EStopPanel
from estop_reaction_panel import EstopReactionPanel
from home_parameters import HomeParameters
from outdoor_field import Field
from speed_fields import ANGULAR_SMOOTHER_FIELDS, ANGULAR_SMOOTHER_NODE, SPEED_GROUPS
from speed_preset_panel import SpeedPresetPanel
from speed_presets import PRESET_FIELDS


PERSON_STOP_NODE = '/navigation_safety_governor'
PERSON_STOP_FIELDS = (
    Field('enable_person_proximity_stop', bool, '사람 근접 정지 활성화',
          note='이미 감지한 사람으로 정지한 경우에는 기존 감지 해제 조건을 기다립니다.'),
    Field('person_stop_distance', float, '사람 정지 거리 [m]', low=0.000001, step=0.1,
          note='카메라 검출 범위 안에서 적용됩니다. 카메라의 전방 검출 거리는 별도 설정입니다.'),
    Field('person_clear_confirm_sec', float, '사람 미감지 후 정지 해제 대기시간 [초]', low=0.0, step=0.1,
          note='미감지가 연속으로 확인되어야 사람 정지가 풀립니다. 0초는 첫 유효한 미감지 보고에 해제합니다.'),
)
CROSSWALK_PERSON_FIELDS = (
    Field('crosswalk_person_stop_distance', float, '횡단 중 사람 정지 거리 [m]', low=0.000001, step=0.1),
    Field('crosswalk_person_clear_confirm_sec', float, '횡단 중 사람 미감지 후 해제 [초]', low=0.0, step=0.1),
)
PERSON_STOP_CONSTRAINT = 'runtime_person_proximity_v1'
RUNTIME_CONSTRAINTS = {
    PERSON_STOP_NODE: {
        'enable_person_proximity_stop': PERSON_STOP_CONSTRAINT,
        'person_stop_distance': PERSON_STOP_CONSTRAINT,
        'person_clear_confirm_sec': 'runtime_person_clear_confirm_v1',
        'crosswalk_person_stop_distance': PERSON_STOP_CONSTRAINT,
        'crosswalk_person_clear_confirm_sec': 'runtime_person_clear_confirm_v1',
    },
    ANGULAR_SMOOTHER_NODE: {
        **{f.name: 'runtime_angular_smoother_v1' for f in ANGULAR_SMOOTHER_FIELDS},
    },
}

LOCALIZATION_TOPIC = '/localization/recovery_state'
LOCALIZATION_LABELS = {
    'STARTING': '초기화 중',
    'WAITING_FOR_LOCALIZATION': '미측위',
    'WAITING_FOR_FAST_LIO': '오도메트리 대기',
    'RELOCALIZING': '재측위 중',
    'RECOVERY_REQUESTED': '복구 요청',
    'RESETTING': '초기화 중',
    'LOCALIZATION_LOST': '측위 상실',
    'FAULT': '오류',
    'FAILED': '실패',
}


def localization_display(sample, now):
    if sample is None:
        return '수신 대기', False
    received, raw = sample
    if now - received > 3.5:
        return '수신 끊김', False
    try:
        report = json.loads(raw)
    except ValueError:
        report = None
    if not isinstance(report, dict) or not isinstance(report.get('state'), str):
        return '상태 메시지 확인 필요', False
    state = report['state']
    if state == 'HEALTHY':
        if report.get('stop_active') is False:
            return '정상', True
        return '정상 승인 대기', False
    label = LOCALIZATION_LABELS.get(state, state or '상태 미확인')
    return label, False


class ClickToWheel(QObject):
    """Pass scrolling to the panel until the operator clicks this control."""

    def __init__(self, control):
        super().__init__(control)
        self.control = control
        self.clicked = False
        control.setFocusPolicy(Qt.StrongFocus)
        control.installEventFilter(self)
        # Clicking text in a spin box targets its embedded line editor.
        if control.lineEdit() is not None:
            control.lineEdit().installEventFilter(self)

    def detach(self):
        self.control.removeEventFilter(self)
        if self.control.lineEdit() is not None:
            self.control.lineEdit().removeEventFilter(self)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self.clicked = True
        elif kind == QEvent.FocusOut or (kind == QEvent.Leave and watched is self.control):
            self.clicked = False
        elif kind == QEvent.Wheel:
            if not (self.clicked and self.control.hasFocus() and event.buttons() == Qt.NoButton):
                event.ignore()
                return True
        return False


class ParameterRow:
    def __init__(self, spec, form, changed):
        self.spec = spec
        self.loaded = None
        if spec.kind is bool:
            self.editor = QCheckBox()
            self.editor.toggled.connect(changed)
        else:
            self.editor = QSpinBox() if spec.kind is int else QDoubleSpinBox()
            if spec.kind is float:
                self.editor.setDecimals(spec.decimals)
            limit = 2147483647 if spec.kind is int else 1e12
            self.editor.setRange(spec.low if spec.low is not None else -limit,
                                 spec.high if spec.high is not None else limit)
            self.editor.setSingleStep(spec.step or (1 if spec.kind is int else 0.01))
            self.editor.valueChanged.connect(changed)
        self.editor.setObjectName(spec.name)
        self.editor.setToolTip('\n'.join(filter(None, (spec.name, spec.note))))
        self.indicator = QLabel()
        self.indicator.setToolTip(spec.note)
        row = QHBoxLayout()
        row.addWidget(self.editor)
        self.kmh_editor = None
        if spec.show_kmh:
            self.kmh_editor = QDoubleSpinBox()
            self.kmh_editor.setObjectName(f'{spec.name}_kmh')
            self.kmh_editor.setDecimals(spec.decimals if self.editor.minimum() > 0 else 3)
            self.kmh_editor.setRange(self.editor.minimum() * 3.6, self.editor.maximum() * 3.6)
            self.kmh_editor.setSingleStep(0.1)
            self.kmh_editor.setSuffix(' km/h')
            self.kmh_editor.setAccessibleName(spec.label.replace('[m/s]', '[km/h]'))
            self.editor.valueChanged.connect(self.update_kmh)
            def edit_kmh(kmh):
                # Rounding to ROS display precision must not rewrite text mid-keystroke.
                with QSignalBlocker(self.editor):
                    self.editor.setValue(kmh / 3.6)
                changed()

            self.kmh_editor.valueChanged.connect(edit_kmh)
            row.addWidget(self.kmh_editor)
        row.addWidget(self.indicator)
        form.addRow(f'{spec.name}({spec.label})', row)
        self.clear('미수신')

    def update_kmh(self, mps):
        if self.kmh_editor.value() != round(mps * 3.6, self.kmh_editor.decimals()):
            with QSignalBlocker(self.kmh_editor):
                self.kmh_editor.setValue(mps * 3.6)

    def set_enabled(self, enabled):
        self.editor.setEnabled(enabled)
        if self.kmh_editor is not None:
            self.kmh_editor.setEnabled(enabled)

    def value(self):
        if self.spec.kind is bool:
            return self.editor.isChecked()
        return self.editor.value()

    @property
    def dirty(self):
        return self.loaded is not None and self.spec.editable and self.value() != self.loaded

    def clear(self, reason):
        self.loaded = None
        self.set_enabled(False)
        self.indicator.setText(reason)

    def show(self, value):
        if type(value) is not self.spec.kind:
            self.clear('값 없음' if value is None else '타입 불일치')
            return
        if self.spec.kind is not bool and (
            not math.isfinite(value) or not self.editor.minimum() <= value <= self.editor.maximum()
        ):
            self.clear(f'범위 밖 · {value}')
            return
        self.display(value)
        # Compare edits at display precision; untouched fields are never sent.
        self.loaded = self.value()
        self.indicator.setText('' if self.spec.editable else '조회 전용')


    def display(self, value):
        self.editor.blockSignals(True)
        if self.spec.kind is bool:
            self.editor.setChecked(value)
        else:
            self.editor.setValue(value)
        self.editor.blockSignals(False)
        if self.kmh_editor is not None:
            self.update_kmh(self.editor.value())


class NodeParameters:
    def __init__(self, node, name):
        self.name = name
        self.reader = node.create_client(GetParameters, name + '/get_parameters')
        self.writer = node.create_client(SetParametersAtomically, name + '/set_parameters_atomically')
        self.constraints = RUNTIME_CONSTRAINTS.get(name, {})
        self.describer = (node.create_client(DescribeParameters, name + '/describe_parameters')
                          if self.constraints else None)
        self.rows = {}
        self.message = '연결 대기'
        self.failed = False
        self.auto_load = True
        self.job = None
        self.future = None

    def read(self, names):
        response = yield self.reader, GetParameters.Request(names=names)
        if len(response.values) == len(names):
            return [parameter_value_to_python(value) for value in response.values]
        # Humble can return an empty batch for one undeclared parameter.
        values = []
        for name in names:
            reply = yield self.reader, GetParameters.Request(names=[name])
            values.append(parameter_value_to_python(reply.values[0]) if reply.values else None)
        return values

    def load(self):
        values = yield from self.read(list(self.rows))
        for row, value in zip(self.rows.values(), values):
            row.show(value)
        guarded = [key for key in self.constraints if self.rows[key].loaded is not None]
        if guarded:
            # Older nodes expose the same ROS keys but only read them at startup.
            for key in guarded:
                self.rows[key].clear('조회 전용 · 런타임 지원 확인 중')
            supported = yield from self.runtime_editable(guarded)
            for key, value in zip(self.rows, values):
                if key in supported:
                    self.rows[key].show(value)
                elif key in guarded:
                    self.rows[key].clear('조회 전용 · 런타임 변경 미지원')
        count = sum(type(value) is row.spec.kind for row, value in zip(self.rows.values(), values))
        self.message = f'{count}/{len(values)}개 읽음'

    def runtime_editable(self, names):
        if not self.describer.service_is_ready():
            return set()
        response = yield self.describer, DescribeParameters.Request(names=names)
        return {d.name for d in response.descriptors if d.name in names and not d.read_only
                and d.additional_constraints == self.constraints[d.name]}

    def save(self, edited_keys, preset_keys=()):
        guarded = [key for key in edited_keys if key in self.constraints]
        if guarded:
            supported = yield from self.runtime_editable(guarded)
            if len(supported) != len(guarded):
                for key in set(guarded) - supported:
                    self.rows[key].clear('조회 전용 · 런타임 변경 미지원')
                raise ValueError('런타임 변경 미지원 · 불러오기로 현재값 확인')
        edits = {name: self.rows[name].value() for name in edited_keys}
        if preset_keys:
            desired = {key: self.rows[key].value() for key in preset_keys}
            actual = yield from self.read(list(desired))
            for (key, value), current in zip(desired.items(), actual):
                if type(current) is not type(value):
                    raise ValueError(f'{key} 현재값을 확인할 수 없습니다.')
                if current != value:
                    edits[key] = value
                else:
                    self.rows[key].show(current)
                    edits.pop(key, None)
        # The MPPI reverse-mode callback can skip copying new acceleration
        # constraints when the mode and the constraints change in the same batch.
        reverse = 'FollowPath.reverse_only'
        groups = [[key for key in edits if key != reverse]]
        if reverse in edits:
            groups.append([reverse])
        verified = 0
        for names in filter(None, groups):
            params = [Parameter(name, value=edits[name]).to_parameter_msg() for name in names]
            response = yield self.writer, SetParametersAtomically.Request(parameters=params)
            if not response.result.successful:
                raise ValueError(f'{verified}개 확인 · 저장 거부 · {response.result.reason}')
            actual = yield from self.read(names)
            mismatches = []
            for name, value in zip(names, actual):
                if type(value) is type(edits[name]) and value == edits[name]:
                    self.rows[name].show(value)
                    verified += 1
                else:
                    mismatches.append(name)
            if mismatches:
                raise ValueError('저장 후 값 불일치 · ' + ', '.join(mismatches))
        self.message = f'{verified}개 저장 확인'

    def start(self, job, message):
        self.failed = False
        self.job = job
        self.message = message
        self.auto_load = False
        self.advance()

    def advance(self):
        try:
            if self.future is None:
                client, request = next(self.job)
            else:
                client, request = self.job.send(self.future.result())
            if not client.service_is_ready():
                raise RuntimeError('서비스 연결을 확인하고 다시 시도하세요.')
            self.future = client.call_async(request)
            self.deadline = time.monotonic() + 5
        except StopIteration:
            self.stop()
        except Exception as error:
            self.failed = True
            self.stop()
            self.message = str(error)

    def stop(self):
        if self.future is not None and not self.future.done():
            self.future.cancel()
        self.future = None
        if self.job is not None:
            self.job.close()
        self.job = None

    def poll(self):
        if self.auto_load and self.reader.service_is_ready():
            self.start(self.load(), '읽는 중…')
        elif self.future is None:
            return False
        elif self.future.done():
            self.advance()
        elif time.monotonic() >= self.deadline:
            self.failed = True
            self.stop()
            self.message = '응답 시간 초과 · 불러오기로 실제 값 확인'
        else:
            return False
        return True


class Fullstack(Plugin):
    def __init__(self, context):
        super().__init__(context)
        self.setObjectName('Fullstack')
        self.node = context.node
        self.targets = {}
        self.widget = QWidget()
        self.widget.setWindowTitle('outdoor · fullstack')
        layout = QVBoxLayout(self.widget)
        self.estop = EStopPanel(self.node)
        layout.addWidget(self.estop)
        self.estop_reaction = EstopReactionPanel(self.node, self.refresh)
        layout.addWidget(self.estop_reaction)

        self.localization_sample = None
        self.localization_label = QLabel('미측위')
        self.localization_label.setObjectName('localizationStatus')
        self.localization_label.setToolTip(f'{LOCALIZATION_TOPIC}\n수신 대기')
        self.localization_label.setStyleSheet('font-weight: bold')
        layout.addWidget(self.localization_label)
        # The supervisor publishes at 1 Hz. Request live samples so reopening
        # the panel cannot briefly display a cached HEALTHY from an old run.
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.VOLATILE)
        self.localization_sub = self.node.create_subscription(
            String, LOCALIZATION_TOPIC, self.receive_localization, qos)
        self.controller_retry_at = 0.0

        actions = QHBoxLayout()
        self.load_button = QPushButton('불러오기')
        self.load_button.setObjectName('loadButton')
        self.load_button.setToolTip('화면 편집값을 버리고 현재 ROS 값을 다시 읽습니다.')
        self.save_button = QPushButton('저장')
        self.save_button.setObjectName('applyButton')
        self.save_button.setToolTip('변경한 항목만 실행 중인 노드에 적용합니다.')
        self.summary = QLabel()
        actions.addWidget(self.load_button)
        actions.addWidget(self.save_button)
        actions.addWidget(self.summary, 1)
        layout.addLayout(actions)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        stack = QVBoxLayout(body)
        person_group = QGroupBox('사람 근접 정지')
        person_form = QFormLayout(person_group)
        person_form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.targets[PERSON_STOP_NODE] = governor = NodeParameters(self.node, PERSON_STOP_NODE)
        for spec in (*PERSON_STOP_FIELDS, *CROSSWALK_PERSON_FIELDS):
            governor.rows[spec.name] = ParameterRow(spec, person_form, self.refresh)
        stack.addWidget(person_group)
        sections = {}
        for section, title, name, fields in [*SPEED_GROUPS, *DEFAULT_GROUPS]:
            if section not in sections:
                box = QGroupBox(section)
                stack.addWidget(box)
                sections[section] = QVBoxLayout(box)
            subgroup = QGroupBox(title)
            sections[section].addWidget(subgroup)
            form = QFormLayout(subgroup)
            form.setRowWrapPolicy(QFormLayout.WrapLongRows)
            if name not in self.targets:
                self.targets[name] = NodeParameters(self.node, name)
            if section == '후진' and not self.targets[name].rows:
                self.reverse_hint = QLabel('컨트롤러 응답 대기 · 현재값 수신 후 편집 가능')
                form.addRow(self.reverse_hint)
            for spec in fields:
                self.targets[name].rows[spec.name] = ParameterRow(spec, form, self.refresh)
        self.presets = SpeedPresetPanel(self.targets, self.refresh)
        self.home_parameters = HomeParameters(
            self.targets, self.presets.reset_selection, self.refresh,
            lambda: self.presets.selected_values)
        self.presets.staging.connect(lambda: self.home_parameters.clear_pending(self.presets.selected_values))
        layout.addWidget(self.home_parameters)
        stack.insertWidget(stack.indexOf(sections["속도"].parentWidget()), self.presets)
        stack.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.load_button.clicked.connect(self.load)
        self.save_button.clicked.connect(self.save)
        self.timer = QTimer(self.widget)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)
        self.refresh()
        controls = self.widget.findChildren(QAbstractSpinBox) + self.widget.findChildren(QComboBox)
        self.wheel_guards = [ClickToWheel(control) for control in controls]
        context.add_widget(self.widget)

    def refresh(self, *_):
        self.presets.finish_save()
        self.presets.refresh()
        self.home_parameters.refresh()
        dirty = 0
        busy = any(target.job is not None for target in self.targets.values())
        for target in self.targets.values():
            for row in target.rows.values():
                row.set_enabled(target.job is None and row.spec.editable and row.loaded is not None)
                if row.loaded is not None and row.spec.editable:
                    row.indicator.setText('미저장' if row.dirty else '')
                dirty += row.dirty
        dirty += self.estop_reaction.dirty
        self.summary.setText(f'미저장 {dirty}개' if dirty else '실행 중인 ROS 파라미터')
        include_preset, batches = self.save_batches()
        if self.presets.selected:
            outside = sum(len(keys) for keys in batches.values())
            if include_preset:
                self.summary.setText('프리셋 저장 대기')
            elif outside:
                self.summary.setText(f'프리셋 대기 · 별도 변경 {outside}개 저장 가능')
            else:
                self.summary.setText('프리셋 대기 · 속도 파라미터 확인 중')
        self.save_button.setEnabled(bool(batches) or self.estop_reaction.dirty)
        reverse = self.targets['/controller_server'].rows['FollowPath.reverse_only']
        self.reverse_hint.setVisible(reverse.loaded is None)
        if reverse.loaded is None:
            self.reverse_hint.setText(f'후진 편집 대기 · {self.targets["/controller_server"].message}')
        self.load_button.setEnabled(not busy)
        self.status.setText('\n'.join(f'{t.name}  {t.message}' for t in self.targets.values()))

    def load(self):
        self.home_parameters.clear_pending()
        self.presets.reset_selection()
        self.estop_reaction.discard()
        for target in self.targets.values():
            if target.reader.service_is_ready():
                target.start(target.load(), '읽는 중…')
            else:
                target.message = '연결 대기'
                target.auto_load = not any(row.dirty for row in target.rows.values())
        self.refresh()

    def save_batches(self):
        selected = self.presets.selected
        include_preset = bool(selected and self.presets.ready()
                              and all(self.targets[n].job is None for n in PRESET_FIELDS))
        batches = {}
        if self.presets.applying:
            return False, batches
        for node, target in self.targets.items():
            if target.job is not None:
                continue
            preset_fields = self.presets.selected_values.get(node, {})
            waiting_keys = preset_fields if selected and not include_preset else ()
            keys = [key for key, row in target.rows.items() if row.dirty and key not in waiting_keys]
            if keys or (include_preset and preset_fields):
                batches[node] = keys
        return include_preset, batches

    def save(self):
        include_preset, batches = self.save_batches()
        applied = self.estop_reaction.apply()
        if not batches:
            if applied:
                self.refresh()
            return
        self.presets.applying = include_preset
        for node, keys in batches.items():
            preset_keys = self.presets.selected_values.get(node, {}) if include_preset else ()
            target = self.targets[node]
            target.start(target.save(keys, preset_keys), '저장 중…')
        self.refresh()

    def receive_localization(self, msg):
        # The ROS callback and Qt event loop run on different threads.
        self.localization_sample = (time.monotonic(), msg.data)

    def poll(self):
        if not self.node.context.ok():
            self.timer.stop()
            return
        now = time.monotonic()
        self.estop.poll(now)
        self.estop_reaction.poll(now)
        old_preset_status = self.presets.status.text()
        self.presets.poll(now)
        detail, localized = localization_display(self.localization_sample, now)
        text = '측위' if localized else '미측위'
        tooltip = f'{LOCALIZATION_TOPIC}\n{detail}'
        if self.localization_label.toolTip() != tooltip:
            self.localization_label.setToolTip(tooltip)
        if self.localization_label.text() != text:
            self.localization_label.setText(text)
        controller = self.targets['/controller_server']
        if (localized and now >= self.controller_retry_at and controller.job is None
                and not any(row.loaded is not None for row in controller.rows.values())):
            # Retry only the unread controller; preserve staged edits on other nodes.
            controller.auto_load = True
            self.controller_retry_at = now + 10
        updated = [target.poll() for target in self.targets.values()]
        if any(updated) or self.presets.status.text() != old_preset_status:
            self.refresh()

    def shutdown_plugin(self):
        self.timer.stop()
        for guard in self.wheel_guards:
            guard.detach()
        self.presets.cancel_requests()
        self.estop.shutdown()
        self.estop_reaction.shutdown()
        self.node.destroy_subscription(self.localization_sub)
        for target in self.targets.values():
            target.stop()
            self.node.destroy_client(target.reader)
            self.node.destroy_client(target.writer)
            if target.describer is not None:
                self.node.destroy_client(target.describer)
