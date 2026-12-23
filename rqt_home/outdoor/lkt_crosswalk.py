"""Outdoor crosswalk observer. Manual MQTT inputs require Web Viz authentication."""
import json
import os
import sys
import time
from collections import deque

from python_qt_binding.QtCore import QObject, QProcess, QSize, Qt, QTimer
from python_qt_binding.QtGui import QColor, QFont
from python_qt_binding.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy, QSplitter, QVBoxLayout, QWidget,
)
from nav_msgs.msg import Odometry
from rcl_interfaces.msg import ParameterType
from rcl_interfaces.srv import GetParameters
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from rqt_gui_py.plugin import Plugin
from std_msgs.msg import Bool, String

import crosswalk_virtual
from crosswalk_controls import Controls
from crosswalk_tasks import MissionBar
from crosswalk_route_view import RouteView
from crosswalk_routes import exit_request, wait_diagnostics
from crosswalk_monitor import (
    ACTIONS, AI_FLAGS, CROSSWALK_VIEW, grant_source, Monitor, MQTT_STATUS, MQTT_TRIAL, NAMES, SAFETY, STAGES,
    REASONS, STATUS, TARGET, TOPICS, TRIAL, TRIAL_TOPICS, VERDICT, configured_cruise, curb_status, describe,
    guard_report, header_reason, header_speeds, policy_readout, side_comparison,
)

CRUISE_PARAMS = ['cruise_target_velocity', 'crosswalk_cruise_target_velocity']
INK = '#192d44'
MUTED = '#60748b'
BLUE = '#175ad0'
GREEN = '#08764e'
RED = '#b42a39'
AMBER = '#9c5705'
COLORS = {
    'pending': ('#f5f7fa', '#e2e8ef', MUTED),
    'done': ('#e5f8ee', '#a7e6c8', GREEN),
    'current': ('#eaf2ff', '#8db7ff', BLUE),
    'hold': ('#fff4df', '#f0c684', AMBER),
    'fail': ('#fff0f1', '#f1b9bf', RED),
}
STYLE = """
QWidget#crosswalk { background: #eef2f7; }
QWidget#crosswalk, QWidget#crosswalk QLabel { font-family: "Noto Sans CJK KR"; }
QFrame#card { background: #ffffff; border: 1px solid #d9e1eb; border-radius: 10px; }
QFrame#head { background: #152d49; border-radius: 9px; }
QPushButton, QComboBox { background: white; color: #263c56; padding: 5px 9px;
    border: 1px solid #cbd6e3; border-radius: 5px; font-size: 13px; }
QPushButton:hover, QComboBox:hover { border-color: #4386ec; background: #f4f8ff; }
QPushButton:checked { background: #fff4df; border-color: #d99743; color: #954600; }
QPlainTextEdit { background: #12243b; color: #d6e8fc; border: none; border-radius: 6px;
    selection-background-color: #285d9f; padding: 8px; }
QListWidget { background: white; border: none; outline: none; }
QListWidget::item { padding: 4px 5px; border-bottom: 1px solid #edf1f5; }
QListWidget::item:selected { background: #e4efff; color: #123b77; }
QSplitter::handle { background: transparent; }
"""


def label(text='', size=13, color=INK, bold=False):
    item = QLabel(str(text))
    item.setTextFormat(Qt.PlainText)
    item.setStyleSheet(f'background: transparent; border: none; color: {color}; '
                       f'font-size: {size}px; font-weight: {600 if bold else 400};')
    return item


def flex(item):
    item.setMinimumWidth(0)
    item.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return item


def row():
    box = QHBoxLayout()
    box.setSpacing(9)
    return box


def card(horizontal=False, name='card'):
    frame = QFrame()
    frame.setObjectName(name)
    box = QHBoxLayout(frame) if horizontal else QVBoxLayout(frame)
    box.setContentsMargins(14, 11, 14, 11)
    box.setSpacing(7)
    return frame, box


def show_text(item, text, color=None):
    text = str(text)
    item.setToolTip(text)
    item.setText(text if item.wordWrap() else item.fontMetrics().elidedText(text, Qt.ElideRight, max(30, item.width())))
    if color and item.property('ink') != color:
        item.setProperty('ink', color)
        item.setStyleSheet(item.styleSheet().split('/*ink*/')[0] + f'/*ink*/ color: {color};')


class Step(QFrame):
    def __init__(self, number, title, action):
        super().__init__()
        self.number = str(number)
        self.setObjectName('step')
        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 2, 11, 2)
        self.icon = label('', 15, INK, True)
        self.icon.setFixedSize(27, 27)
        self.icon.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.icon)
        layout.addSpacing(4)
        layout.addWidget(label(title, 15, INK, True))
        layout.addWidget(flex(label(action, 12, MUTED)), 1)
        self.state = label('', 13, INK, True)
        layout.addWidget(self.state)
        self.kind = None
        self.paint_state('pending')

    def paint_state(self, kind):
        if kind == self.kind:
            return
        self.kind = kind
        bg, edge, ink = COLORS[kind]
        self.setStyleSheet(f'QFrame#step {{ background: {bg}; border: 1px solid {edge}; border-radius: 7px; }}')
        self.icon.setText('✓' if kind == 'done' else self.number)
        self.icon.setStyleSheet(f'background:{ink}; color:white; border-radius:13px; font-weight:bold;')
        self.state.setText({'done': '완료', 'current': '진행', 'hold': '대기',
                            'pending': '예정', 'fail': '중단'}[kind])
        self.state.setStyleSheet(f'color:{ink}; font-size:13px; font-weight:bold;')


class CrossingPreview(QObject):
    """Operator-driven verdicts published on the live verdict path (AI off only)."""
    def __init__(self):
        super().__init__()
        self.context_source = None
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self.receipt)
        self.process.errorOccurred.connect(self.failed)
        self.process.finished.connect(self.failed)
        self.clock = QTimer(self)
        self.clock.setInterval(200)
        self.clock.timeout.connect(self.publish)
        self.grant, self.hold, self.side = self.buttons = tuple(
            QPushButton() for _ in range(3))
        for button in self.buttons:
            button.setCheckable(True)
            button.toggled.connect(self.changed)
        self.changed()

    def changed(self):
        self.changed_at = time.monotonic_ns()
        self.verdict = None
        self.no_session = False
        self.sent = self.changed_at
        titles = ('횡단 허가', '횡단 정지', '측면 모의')
        for button, title in zip(self.buttons, titles):
            button.setText(title + (' ON' if button.isChecked() else ' OFF'))

    def start(self):
        for button in self.buttons:
            button.setChecked(False)
        self.changed()
        self.clock.start()
        self.process.start(sys.executable, ['-B', crosswalk_virtual.__file__])

    def stop(self):
        self.clock.stop()
        if self.process.state() != QProcess.NotRunning:
            self.process.closeWriteChannel()
            if not self.process.waitForFinished(400):
                self.process.kill()
                self.process.waitForFinished(200)

    def publish(self):
        if self.process.state() == QProcess.Running and not self.process.bytesToWrite():
            context = self.context_source() if self.context_source else {}
            request = dict(context, sent=time.monotonic_ns(),
                           **{name: button.isChecked() for name, button in
                              zip(('grant', 'lidar', 'side'), self.buttons)})
            self.process.write((json.dumps(request) + '\n').encode())

    def receipt(self):
        while self.process.canReadLine():
            line = bytes(self.process.readLine()).decode(errors='replace').strip()
            stamp, _, verdict = line.partition(' ')
            if not (self.clock.isActive() and stamp.isdecimal() and int(stamp) >= self.changed_at):
                continue
            if verdict in ('충족', '불충족', '판정 불가'):
                self.sent, self.verdict = int(stamp), verdict
                self.no_session = False
            elif verdict == '세션 대기':
                self.sent, self.verdict = int(stamp), None
                self.no_session = True

    def failed(self, *_):
        self.clock.stop()
        self.verdict = None

    def status(self, now):
        if not self.clock.isActive():
            return '가상 발행 실패', RED, None
        if now - self.sent / 1e9 > 1:
            return '가상 발행 지연', AMBER, None
        if not self.verdict:
            if self.no_session:
                return '가상 발행 대기 · 횡단 미션 필요', AMBER, None
            return '가상 발행 준비 중', AMBER, None
        return '가상 판정 발행 중', GREEN, self.verdict


class Panel(QWidget):
    def sizeHint(self):
        return QSize(1210, 810)


class Crosswalk(Plugin):
    def __init__(self, context):
        super().__init__(context)
        self.setObjectName('Crosswalk')
        self.node = context.node
        self.monitor = Monitor()
        self.pending = deque(maxlen=1000)
        self.last_serial = 0
        self.displayed = None
        self.widget = Panel()
        self.widget.setObjectName('crosswalk')
        self.widget.setWindowTitle('Outdoor · 횡단보도 BT')
        self.widget.setStyleSheet(STYLE)
        self.widget.setMinimumWidth(1110)
        outer = QVBoxLayout(self.widget)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)
        head, line = card(True, 'head')
        line.addWidget(label('횡단보도 BT', 20, 'white', True))
        line.addSpacing(14)
        info = QVBoxLayout()
        info.setSpacing(1)
        self.robot = flex(label('', 13, '#cee0f6'))
        self.cause = flex(label('', 13, '#ffe1a1', True))
        info.addWidget(self.robot)
        info.addWidget(self.cause)
        line.addLayout(info, 1)
        titles, values = QVBoxLayout(), QVBoxLayout()
        titles.setSpacing(1)
        values.setSpacing(1)
        self.configured = label('—', 13, 'white', True)
        self.cruise = label('—', 13, 'white', True)
        self.speed = label('—', 13, '#9debd9', True)
        for title, item, tip in (
                ('순항 목표', self.configured, '/navigation_safety_governor · ' + ' / '.join(CRUISE_PARAMS)),
                ('적용 순항', self.cruise, '/navigation/speed_policy_state · cruise_target_mps'),
                ('현재 속도', self.speed, '/tron/odom · twist.twist.linear.x · 후진은 음수')):
            item.setToolTip(tip)
            item.setMinimumWidth(item.fontMetrics().horizontalAdvance('-0.000 m/s · -00.00 km/h'))
            titles.addWidget(label(title, 12, '#bad2eb', True))
            values.addWidget(item)
        line.addLayout(titles)
        line.addLayout(values)
        line.addSpacing(8)
        line.addWidget(label('ROS  ' + os.getenv('ROS_DOMAIN_ID', '0'), 12, '#bad2eb', True))
        self.connection = label('●   수신 대기', 13, 'white', True)
        line.addSpacing(10)
        line.addWidget(self.connection)
        outer.addWidget(head)
        tiles = row()
        self.tiles = {}
        for title in ['AI 발행 상태', 'AI 횡단 판정', 'BT 동작 지시', '보행 신호', '정지 상태']:
            tile, box = card()
            box.setSpacing(2)
            main, hint = flex(label('', 20, INK, True)), flex(label('', 12, MUTED))
            box.addWidget(label(title, 12, MUTED, True))
            box.addWidget(main)
            box.addWidget(hint)
            self.tiles[title] = main, hint
            tiles.addWidget(tile, 1)
        outer.addLayout(tiles)
        controls, line = card(horizontal=True)
        self.controls = Controls(self, line, flex(label('MQTT · 횡단 세션 대기', 13, MUTED)))
        self.side_test = QPushButton('측면 무시 OFF')
        self.side_session = None
        self.side_test.setCheckable(True)
        self.side_test.toggled.connect(self.toggle_lateral)
        self.side_test.setToolTip(
            '실기 적용: AI 횡단 판정(측면 포함)을 미적용하고 출발·주행합니다.\n'
            '사람 근접 정지 · 경로 장애물 정지 · Nav2 회피 · 횡단 정지 버튼 · 비상정지는 유지됩니다.\n'
            '1초 하트비트 방식이라 rqt가 꺼지면 1.5초 안에 보호가 복귀합니다. 통제된 시험장 전용.')
        line.insertWidget(line.indexOf(self.controls.status) + 1, self.side_test)
        self.virtual = QPushButton('가상 모드 OFF')
        self.virtual.setCheckable(True)
        line.insertWidget(line.indexOf(self.side_test), self.virtual)
        outer.addWidget(controls)
        self.preview = CrossingPreview()
        self.preview.context_source = self.virtual_context
        line.insertWidget(line.indexOf(self.side_test), self.preview.side)
        line.addWidget(self.preview.grant)
        line.addWidget(self.preview.hold)
        for button in self.preview.buttons:
            button.hide()
        missions, line = card(horizontal=True)
        line.addWidget(label("Web Viz 미션", 13, INK, True))
        self.missions = MissionBar(self.controls, line, flex(label("로그인 대기", 13, MUTED)))
        self.exit_pub = self.node.create_publisher(String, '/crosswalk/select_exit', 1)
        self.routes = RouteView(self.monitor, line, self.request_exit)
        outer.addWidget(missions)
        outer.addWidget(self.routes)
        self.virtual.toggled.connect(self.toggle_preview)
        diagnostics = row()
        self.diagnostics = [flex(label('', 12, MUTED, True)) for _ in range(3)]
        for item, stretch in zip(self.diagnostics, (2, 7, 7)):
            item.setWordWrap(True)
            diagnostics.addWidget(item, stretch)
        outer.addLayout(diagnostics)

        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(10)
        split.setChildrenCollapsible(False)
        left = QWidget()
        left.setMinimumWidth(390)
        body = QVBoxLayout(left)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        tree, box = card()
        line = row()
        line.addWidget(label('MOVE_TO   /   CrosswalkStep', 15, INK, True))
        self.stage = label('', 14, BLUE, True)
        self.stage.setMinimumWidth(100)
        line.addStretch()
        line.addWidget(self.stage)
        box.addLayout(line)
        self.task = flex(label('', 12, MUTED))
        box.addWidget(self.task)
        self.steps = {}
        for i, (stage, title, action) in enumerate(STAGES, 1):
            self.steps[stage] = Step(i, title, action)
            box.addWidget(self.steps[stage])
        self.reason = flex(label('', 13, INK))
        box.addWidget(self.reason)
        body.addWidget(tree)
        history, box = card()
        line = row()
        line.addWidget(label('신호 이력  ·  KST', 15, INK, True))
        line.addStretch()
        self.trials = QPushButton('시험 이벤트만')
        self.trials.setCheckable(True)
        self.trials.toggled.connect(self.filter_history)
        self.trials.setToolTip('이력에서 항목을 선택하면 수신 당시 JSON을 표시합니다.')
        line.addWidget(self.trials)
        box.addLayout(line)
        self.history = QListWidget()
        self.history.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.history.setMinimumHeight(44)
        self.history.setTextElideMode(Qt.ElideRight)
        self.history.itemClicked.connect(self.inspect_event)
        box.addWidget(self.history)
        body.addWidget(history, 1)
        split.addWidget(left)

        details = QSplitter(Qt.Horizontal)
        details.setChildrenCollapsible(False)
        details.setHandleWidth(8)
        detail, box = card()
        box.setSpacing(3)
        detail.setMinimumWidth(310)
        line = row()
        line.addWidget(label('메시지 JSON', 16, INK, True))
        line.addStretch()
        self.freeze = QPushButton('고정')
        self.freeze.setCheckable(True)
        self.freeze.toggled.connect(self.toggle_freeze)
        copy = QPushButton('복사')
        copy.clicked.connect(self.copy_json)
        line.addWidget(self.freeze)
        line.addWidget(copy)
        box.addLayout(line)
        self.topic = QComboBox()
        for key, title in TOPICS.items():
            self.topic.addItem(f'{title}    {key}', key)
        self.topic.insertItem(1, 'MQTT · 횡단 정보만    robot/status/LKR-T2-001', CROSSWALK_VIEW)
        self.topic.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.topic.currentIndexChanged.connect(self.change_topic)
        box.addWidget(self.topic)
        self.path = flex(label('', 12, MUTED))
        box.addWidget(self.path)
        self.json = QPlainTextEdit()
        self.json.setReadOnly(True)
        self.json.setFont(QFont('DejaVu Sans Mono', 10))
        self.json.setPlaceholderText('선택한 토픽의 메시지를 기다리고 있습니다.')
        box.addWidget(self.json, 1)
        self.meta = flex(label('', 12, MUTED))
        box.addWidget(self.meta)
        details.addWidget(detail)
        trial, box = card()
        trial.setMinimumWidth(310)
        box.setSpacing(3)
        line = row()
        line.addWidget(label('시험 이벤트 로그', 15, INK, True))
        line.addStretch()
        self.clear_trial = QPushButton('초기화')
        self.clear_trial.setToolTip('이 창의 MQTT 시험 이벤트 로그만 지웁니다.')
        self.clear_trial.clicked.connect(self.clear_trial_log)
        line.addWidget(self.clear_trial)
        copy_trial = QPushButton('복사')
        copy_trial.setToolTip('시험 이벤트 로그 전체 복사')
        copy_trial.clicked.connect(lambda: QApplication.clipboard().setText(self.trial_json.toPlainText()))
        line.addWidget(copy_trial)
        box.addLayout(line)
        source = label('MQTT · 시험 이벤트    /crosswalk/mqtt/trial_event', 12, INK)
        self.topic.setFixedHeight(31)
        source.setFixedHeight(self.topic.height())
        box.addWidget(flex(source))
        box.addWidget(label('브로커 수신 · robot/trial_event/LKR-T2-001', 12, MUTED))
        self.trial_json = QPlainTextEdit()
        self.trial_json.setReadOnly(True)
        self.trial_json.setFont(self.json.font())
        self.trial_json.setPlaceholderText('MQTT 시험 이벤트 수신 대기')
        self.trial_count = 0
        self.trial_cleared_at = 0
        box.addWidget(self.trial_json, 1)
        self.trial_meta = flex(label('', 12, MUTED))
        box.addWidget(self.trial_meta)
        details.addWidget(trial)
        details.setSizes([360, 360])
        split.addWidget(details)
        split.setSizes([420, 740])
        outer.addWidget(split, 1)
        traffic = row()
        self.side_actual = label('측면 교통 · AI 미확인', 13, MUTED, True)
        traffic.addWidget(self.side_actual)
        self.side_mode = label('실기 상태 미확인', 12, AMBER, True)
        traffic.addWidget(self.side_mode)
        self.side_result = flex(label('', 12, MUTED))
        traffic.addWidget(self.side_result, 1)
        outer.addLayout(traffic)
        self.sensor = flex(label('', 13, MUTED))
        outer.addWidget(self.sensor)
        context.add_widget(self.widget)
        self.cruise_reader = self.node.create_client(GetParameters, '/navigation_safety_governor/get_parameters')
        self.cruise_request = self.cruise_params = None
        self.last_read = float('-inf')
        self.odom = None
        self.subscriptions = [self.node.create_subscription(
            Odometry, '/tron/odom', self.receive_odom, qos_profile_sensor_data)]
        qos = {
            TARGET: QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
            TRIAL: QoSProfile(depth=10),
            MQTT_STATUS: QoSProfile(depth=10),
            MQTT_TRIAL: QoSProfile(depth=10),
        }
        for topic in TOPICS:
            typ = Bool if topic in ('/crosswalk/link', '/crosswalk/operator_transport') else String
            sub = self.node.create_subscription(
                typ, topic, lambda m, t=topic: self.receive(t, m), qos.get(topic, qos_profile_sensor_data))
            self.subscriptions.append(sub)
        self.next_graph_check = 0
        self.verdict_publishers = 0
        self.timer = QTimer(self.widget)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(160)
        self.refresh()

    def poll_cruise(self, now):
        # Fetch both settings together so a profile change never needs a GUI-thread wait.
        pending = self.cruise_request
        if pending is not None:
            if now - self.last_read > 2:
                pending.cancel()
            elif not pending.done():
                return
            elif not pending.cancelled() and pending.exception() is None:
                values = pending.result().values
                if len(values) == len(CRUISE_PARAMS):
                    self.cruise_params = self.last_read, tuple(
                        v.double_value if v.type == ParameterType.PARAMETER_DOUBLE else None for v in values)
            self.cruise_request = None
        if now - self.last_read >= 1:
            self.last_read = now
            if self.cruise_reader.service_is_ready():
                try:
                    self.cruise_request = self.cruise_reader.call_async(GetParameters.Request(names=CRUISE_PARAMS))
                except RuntimeError:
                    self.cruise_params = None

    def receive_odom(self, message):
        self.odom = (time.monotonic(), message.twist.twist.linear.x)

    def receive(self, topic, message):
        raw = message.data
        if isinstance(raw, bool):
            raw = json.dumps({'online': raw})
        self.pending.append((topic, raw, time.monotonic()))

    def tile(self, title, value, color, subtitle):
        main, hint = self.tiles[title]
        show_text(main, value, color)
        show_text(hint, subtitle)

    def request_exit(self, route):
        request = exit_request(self.monitor, route, time.monotonic())
        if not request:
            return
        box = QMessageBox(self.widget)
        box.setTextFormat(Qt.PlainText)
        if request['stage'] == 'PERMIT':
            box.setWindowTitle('신호 대기 중 출구 변경')
            box.setText(f"{route.rank}순위에 대응하는 출구 {route.exit}로 변경할까요?")
            box.setInformativeText('현재 대기점은 유지합니다. 변경이 수락되면 이전 허가는 취소되고 실제 AI의 새 승인을 기다립니다. 횡단이 시작되면 변경할 수 없습니다.')
        else:
            box.setWindowTitle('현재 위치에서 대기')
            box.setText(f"지금 정지하고 {route.rank}순위에 대응하는 출구 {route.exit}를 선택할까요?")
            box.setInformativeText('기존 이동·회전을 중단합니다. 현재 대기구역과 방향이 확인되면 실제 AI의 새 신호를 기다립니다. 확인되지 않으면 정지 상태를 유지합니다.')
        accept = box.addButton('적용', QMessageBox.AcceptRole)
        box.setDefaultButton(box.addButton('취소', QMessageBox.RejectRole))
        box.exec_()
        if box.clickedButton() != accept:
            return
        self.refresh()
        current = exit_request(self.monitor, self.routes.choice.currentData(), time.monotonic())
        if not current or dict(request, stamp_ns=current['stamp_ns']) != current:
            self.missions.message('미션·대기점 또는 위치 상태 변경 · 출구 요청 취소')
            return
        self.exit_pub.publish(String(data=json.dumps(current)))
        self.missions.message(f'출구 {route.exit} 요청 전송 · BT에서 적용 상태 확인')

    def virtual_context(self):
        """Prefer the live crossing context (the robot accepts it); otherwise keep
        publishing a standalone preview context so the panel always shows a verdict.
        A live mission swaps these values in automatically."""
        m = self.monitor
        stage = m.phase(time.monotonic())
        p = m.progress
        if stage in NAMES and stage != 'DONE' and p.get('robot_id') == 'LKR-T2-001':
            entry = p.get('entry_landmark_id') or p.get('selected_entry_id')
            phase = p.get('phase') or 'WAITING'
            if entry and phase in ('WAITING', 'CROSSING'):
                return dict(entry=entry, phase=phase,
                            mode='signalized' if p.get('signal') == 'PRESENT' else 'unsignalized',
                            session=p.get('session_id'))
        return dict(entry='preview-entry', phase='WAITING', mode='signalized',
                    session='preview')

    def confirm_virtual(self):
        box = QMessageBox(self.widget)
        box.setWindowTitle('가상 모드 · 실기 발행')
        box.setIcon(QMessageBox.Warning)
        box.setText('가상 판정을 실제 로봇의 /crosswalk_ai/verdict로 발행합니다.')
        box.setInformativeText('가상 판정이 발행되어도 실기 출발에는 실제 AI 승인이 필요합니다.\n'
                               '사람 근접 정지 · 경로 장애물 정지 · Nav2 회피 · 횡단 정지 버튼 · 비상정지는 유지됩니다.\n'
                               '실제 AI가 발행 중이면 시작되지 않으며, 통제된 시험장 전용입니다.')
        accept = box.addButton('발행 시작', QMessageBox.AcceptRole)
        box.setDefaultButton(box.addButton('취소', QMessageBox.RejectRole))
        box.exec_()
        return box.clickedButton() == accept

    def toggle_preview(self, enabled):
        if enabled and not self.confirm_virtual():
            self.virtual.blockSignals(True)
            self.virtual.setChecked(False)
            self.virtual.blockSignals(False)
            return
        self.virtual.setText('가상 모드 ON' if enabled else '가상 모드 OFF')
        if enabled:
            self.preview.start()
        else:
            self.preview.stop()
        if not enabled and self.controls.status.text().startswith('가상 판정'):
            self.controls.status.setText('실기 상태 확인 중')
        for button in self.preview.buttons:
            button.setVisible(enabled)
        # Virtual mode replaces the Web Viz GO/STOP with the preview grant/hold,
        # which carry the same labels but publish verdicts instead of MQTT commands.
        for button in (self.controls.buttons['GO'], self.controls.buttons['STOP']):
            button.setVisible(not enabled)
        self.missions.start.setText('실기 미션 실행…' if enabled else '미션 실행…')
        self.refresh()

    def refresh(self):
        m = self.monitor
        for _ in range(len(self.pending)):
            topic, raw, received = self.pending.popleft()
            m.feed(topic, raw, received)
            if topic == MQTT_TRIAL and received > self.trial_cleared_at:
                self.append_trial(m.received_at[topic], raw)
        now = time.monotonic()
        controls = self.controls
        robot = m.recent(STATUS, now, 3)
        available = (self.verdict_publishers == 0
                     and not controls.go
                     and not controls.stop and not controls.revoke and not controls.pending)
        self.virtual.setEnabled(self.virtual.isChecked() or available)
        self.virtual.setToolTip('가상 판정을 실기 /crosswalk_ai/verdict로 발행합니다 (AI 꺼짐 상태 전용).'
                                if available else '실제 AI 발행 중이거나 전송 상태를 확인하세요.')
        controls.refresh(now)
        self.missions.refresh()
        self.routes.refresh(now)
        if self.virtual.isChecked():
            if self.verdict_publishers > 1:
                self.virtual.setChecked(False)
                controls.status.setText('실제 AI 발행 감지 · 가상 발행 중지')
        tones = {'muted': MUTED, 'ok': GREEN, 'warn': AMBER, 'alert': RED}
        for item, (text, tone) in zip(self.diagnostics, m.diagnostics(now)):
            show_text(item, text, tones[tone])
        self.connection.setText('●   상태 수신 중' if robot else '○   상태 수신 대기')
        info = [robot.get(k) for k in ('robot_id', 'map_id', 'mobility_state', 'operation_state')]
        show_text(self.robot, '   /   '.join(str(x) for x in info if x) or 'Outdoor')
        show_text(self.cause, header_reason(m, now))
        self.poll_cruise(now)
        self.configured.setText(configured_cruise(m, self.cruise_params, now))
        cruise, measured = header_speeds(m, self.odom, now)
        self.cruise.setText(cruise)
        self.speed.setText(measured)
        stage = m.phase(now)
        progress = m.progress
        active = stage in NAMES and stage != 'DONE'
        if now >= self.next_graph_check:
            self.verdict_publishers = self.node.count_publishers(VERDICT)
            self.next_graph_check = now + 1
        stream, detail = m.verdict_stream(self.verdict_publishers, now)
        color = {'수신 중': GREEN, '메시지 대기': AMBER, '수신 지연': AMBER}.get(stream, RED)
        if self.virtual.isChecked():
            state, ink, virtual_result = self.preview.status(now)
            self.tile('AI 발행 상태', state, ink, f'실기 발행 · 토픽 {stream} · BT 승인 별도 확인')
        else:
            self.tile('AI 발행 상태', stream, color, detail)
        verdict = m.recent(VERDICT, now, 1.5)
        result = verdict.get('verdict')
        verdict_color = {'충족': GREEN, '불충족': RED, '판정 불가': AMBER}.get(result, MUTED)
        mismatch = m.verdict_context(now)
        if self.virtual.isChecked():
            self.tile('AI 횡단 판정', '가상 ' + (virtual_result or '대기'),
                      {'충족': GREEN, '불충족': RED}.get(virtual_result, AMBER),
                      '토픽 수신 · ' + (result or '수신 대기'))
        else:
            self.tile('AI 횡단 판정', result or '수신 대기', MUTED if mismatch else verdict_color,
                      mismatch or verdict.get('reason') or '/crosswalk_ai/verdict')
        cmd = progress.get('directive') if active else None
        target = progress.get('target_id')
        source = grant_source(progress)
        detail = ' · '.join(x for x in (cmd, source, target or '—') if x)
        self.tile('BT 동작 지시', ACTIONS.get(cmd, '완료' if stage == 'DONE' else '대기'),
                  {'HOLD': AMBER, 'FAIL': RED, 'COMPLETE': GREEN}.get(cmd, BLUE if active else MUTED),
                  detail if cmd else '/crosswalk/progress')
        lamp = str(verdict.get('lamp') or '').lower()
        signal = progress.get('signal') if active else None
        if signal == 'ABSENT' or verdict.get('mode') == 'unsignalized':
            self.tile('보행 신호', '무신호', BLUE, '신호등 없는 횡단보도')
        else:
            text, color = {'red': ('적색', RED), 'green': ('녹색', GREEN)}.get(lamp, ('미확인', MUTED))
            cycle = verdict.get('signal_cycle_fresh')
            hint = 'AI 신호 인식 대기'
            if cycle is True:
                hint = '새 보행신호 감지'
            elif cycle is False:
                hint = '새 보행신호 미확인'
            self.tile('보행 신호', text, color, hint)
        safety = m.recent(SAFETY, now)
        stop = robot.get('congestion_stop_id') or m.stop_id
        curb = curb_status(m, now)
        if m.recent('/robot/safety/estop', now).get('active'):
            self.tile('정지 상태', '비상정지', RED, '/robot/safety/estop')
        elif safety.get('safety_stop'):
            self.tile('정지 상태', '안전 정지', RED, safety.get('safety_stop_reason') or '—')
        elif active and progress.get('rqt_stop_id'):
            self.tile('정지 상태', '수동 정지', RED, 'rqt · STOP 수신')
        elif stop or verdict.get('stop_requested'):
            self.tile('정지 상태', '정지 요청', RED, stop or 'AI STOP')
        elif robot.get('human_blocked'):
            self.tile('정지 상태', '보행자 감지', RED, 'human_blocked')
        elif curb:
            self.tile('정지 상태', curb[0], RED if curb[0] == '측면 위험 감지' else AMBER, curb[1])
        else:
            self.tile('정지 상태', '안전 정지 없음' if safety.get('safety_stop') is False else '미확인', MUTED,
                      '주행 안전 정책' if safety else '안전 상태 수신 대기')
        stage_label = {'IDLE': '미션 대기', 'STALE': '수신 끊김', 'INACTIVE': '세션 종료'}
        self.stage.setText(NAMES.get(stage, stage_label.get(stage, '상태 미확인')))
        verifying = (active and progress.get('wait_here_requested') is True
                     and stage in ('ENTRY', 'TURN') and not progress.get('exit_confirmed'))
        if verifying:
            self.stage.setText('현재 위치 확인 중')
        rank = progress.get('wait_entry_id')
        show_text(self.task, f"미션  {progress.get('task_id') or '—'}     스텝  {progress.get('step_id') or '—'}"
                  f"     대기점  {str(rank) + '순위' if rank else '—'}     목표  {target or '—'}")
        if active and progress.get('wait_here_requested'):
            choice = progress.get('exit_wait_id')
            match = next((r for r in (self.routes.key[1] if self.routes.key else ())
                          if r.wait == choice), None)
            if match:
                state = '확정' if progress.get('exit_confirmed') else '확인 중'
                origin = '대기점 미확정' if verifying else f'실제 대기 {rank}순위'
                show_text(self.task, f"미션 {progress.get('task_id')}  ·  {origin}  ·  "
                          f"출구 {match.rank}순위 {match.exit} ({state})")
        first_pending = next((key for key in self.steps if key not in m.completed), None)
        for key, view in self.steps.items():
            kind = 'done' if key in m.completed else 'pending'
            if stage in ('FAILED', 'RECOVERY_HOLD', 'INVALID') and key == first_pending:
                kind = 'fail'
            elif key == stage:
                kind = 'hold' if cmd == 'HOLD' else 'current'
            elif key == progress.get('stage') and stage in ('STALE', 'INACTIVE'):
                kind = 'fail'
            view.paint_state(kind)
        reason = progress.get('reason') or '횡단보도 미션을 기다리고 있습니다.'
        if stage in ('STALE', 'INACTIVE'):
            reason = '마지막 수신 상태 · ' + str(reason)
        self.reason.setWordWrap(verifying)
        if verifying and reason == 'Verifying current wait pose':
            reason = wait_diagnostics(m, now)
        elif reason == 'Waiting for executor exit confirmation':
            reason = '실행기가 현재 대기점과 새 출구를 확인하고 있습니다.'
        elif reason in ('Waiting for onboard crossing approval', 'Waiting for /crosswalk_ai/verdict'):
            reason = '실제 AI 승인 대기 · 가상 신호는 출발에 사용하지 않습니다.'
        show_text(self.reason, REASONS.get(str(reason), reason))
        lateral = verdict.get('lateral_blocked')
        status = '감지' if lateral is True else '미감지' if lateral is False else '미확인'
        self.side_actual.setText('측면 교통 · 실제 AI ' + status)
        if self.side_actual.property('detected') != (lateral is True):
            self.side_actual.setProperty('detected', lateral is True)
            color = RED if lateral is True else MUTED
            self.side_actual.setStyleSheet(f'font-size:13px;font-weight:bold;color:{color};')
        self.side_actual.setToolTip(mismatch or '/crosswalk_ai/verdict · lateral_blocked')
        report = guard_report(m, now)
        mode = {None: '실기 상태 미확인', True: '실기 AI 판정 미적용', False: '실기 측면 무시 OFF'}
        show_text(self.side_mode, mode[report], RED if report else AMBER)
        checked = self.side_test.isChecked()
        if checked and active and self.side_session != m.session:
            self.side_session = m.session  # armed at idle or across sessions: adopt the new crossing
        applied = report is True
        if applied:
            self.side_test.setText('측면 무시 ON · 적용 중')
        elif checked and active:
            self.side_test.setText('측면 무시 전송 중')
        elif checked:
            self.side_test.setText('측면 무시 ON · 미션 대기')
        else:
            self.side_test.setText('측면 무시 OFF')
        show_text(self.side_result, side_comparison(verdict, applied))
        readings = [policy_readout(safety)]
        for name, key in AI_FLAGS:
            detected = verdict.get(key)
            value = '감지' if detected is True else '미감지' if detected is False else '—'
            readings.append(f'{name}  {value}')
        link = m.recent('/crosswalk/link', now, 3)
        transport = m.recent('/crosswalk/operator_transport', now, 2).get('online')
        readings.append('횡단 MQTT ' + {True: '연결', False: '끊김'}.get(transport, '—'))
        readings.append('AI 입력 · ' + describe('/crosswalk/link', link))
        show_text(self.sensor, '      │      '.join(readings))
        for stamp, topic, message, raw in reversed(list(m.events)[:m.serial - self.last_serial]):
            item = QListWidgetItem(f'{stamp}    {TOPICS[topic].split(" · ")[-1]}    {message}')
            item.setData(Qt.UserRole, (stamp, topic, raw))
            item.setToolTip(message)
            if '정지 요청' in message or '불충족' in message or 'FAIL' in message:
                item.setForeground(QColor(RED))
            self.history.insertItem(0, item)
            item.setHidden(self.trials.isChecked() and topic not in TRIAL_TOPICS)
        if self.last_serial != m.serial and not self.freeze.isChecked():
            self.history.scrollToTop()
        self.last_serial = m.serial
        while self.history.count() > m.events.maxlen:
            self.history.takeItem(self.history.count()-1)
        trial = m.sample(MQTT_TRIAL) if self.trial_count else None
        self.clear_trial.setEnabled(bool(self.trial_count))
        show_text(self.trial_meta, f'{self.trial_count}건  ·  ' + self.receipt_label(MQTT_TRIAL, trial, now))
        if not self.freeze.isChecked():
            topic = self.topic.currentData()
            sample = m.sample(topic)
            self.display_json(topic, sample[1] if sample else '', self.receipt_label(topic, sample, now))

    def append_trial(self, stamp, raw):
        self.trial_count += 1
        scroll = self.trial_json.verticalScrollBar()
        follow = scroll.value() == scroll.maximum()
        offset = scroll.value()
        header = f'#{self.trial_count:03d}  ·  {stamp} KST'
        separator = '\n' if self.trial_count > 1 else ''
        self.trial_json.appendPlainText(f'{separator}{header}\n{self.pretty_json(raw)}')
        scroll.setValue(scroll.maximum() if follow else offset)

    def clear_trial_log(self):
        self.trial_cleared_at = time.monotonic()
        self.trial_count = 0
        self.trial_json.clear()
        self.clear_trial.setEnabled(False)
        show_text(self.trial_meta, '0건  ·  수신 대기')

    def receipt_label(self, topic, sample, now):
        if not sample:
            return '수신 대기'
        stamp = self.monitor.received_at.get(MQTT_STATUS if topic == CROSSWALK_VIEW else topic)
        prefix = f'{stamp} KST  ·  ' if stamp else '최근 수신  '
        return f'{prefix}{now - sample[0]:.1f}초 전'

    def toggle_lateral(self, checked):
        if checked:
            box = QMessageBox(self.widget)
            box.setWindowTitle('측면 무시 · 실기 적용')
            box.setIcon(QMessageBox.Warning)
            box.setText('실기에서 AI 횡단 판정(측면 포함)을 무시하고 출발·주행합니다.')
            box.setInformativeText('사람 근접 정지, 경로 장애물 정지, Nav2 회피, 횡단 정지 버튼, 비상정지는 유지됩니다.\n'
                                   '미션이 없을 때 켜두면 다음 미션 시작 시 자동 적용됩니다. 끌 때까지 모든 횡단에 적용됩니다.\n'
                                   '통제된 시험장에서 감시하며 사용하세요. rqt가 꺼지면 1.5초 안에 보호가 복귀합니다.')
            accept = box.addButton('적용', QMessageBox.AcceptRole)
            box.setDefaultButton(box.addButton('취소', QMessageBox.RejectRole))
            box.exec_()
            if box.clickedButton() != accept:
                self.side_test.blockSignals(True)
                self.side_test.setChecked(False)
                self.side_test.blockSignals(False)
                return
        self.side_session = self.monitor.session if checked else None
        self.controls.set_lateral(checked)

    def filter_history(self, trials_only):
        for index in range(self.history.count()):
            item = self.history.item(index)
            item.setHidden(trials_only and item.data(Qt.UserRole)[1] not in TRIAL_TOPICS)
        self.history.scrollToTop()

    def display_json(self, topic, raw, stamp):
        route = {'/robot/status_enriched': 'status', '/robot/response': 'response',
                 '/robot/event': 'event'}.get(topic)
        if topic in (MQTT_STATUS, MQTT_TRIAL):
            channel = 'status' if topic == MQTT_STATUS else 'trial_event'
            show_text(self.path, f'브로커 수신 · robot/{channel}/LKR-T2-001')
        elif topic == CROSSWALK_VIEW:
            show_text(self.path, '브로커 수신 · robot/status/LKR-T2-001 · 횡단 정보')
        elif topic == TARGET:
            show_text(self.path, '마지막 횡단 목표 · 이전 미션의 목표일 수 있습니다')
        elif topic == TRIAL:
            show_text(self.path, '시험 이벤트 · ROS 수신 기준')
        elif route:
            robot = self.monitor.samples.get(STATUS, (0, '', {}))[2].get('robot_id', '{robot_id}')
            show_text(self.path, f'관제 송신 전 ROS 원본  →  robot/{route}/{robot}')
        else:
            show_text(self.path, topic)
        show_text(self.meta, stamp)
        if self.displayed == (topic, raw):
            return
        self.displayed = topic, raw
        self.render_json(self.json, raw)

    @staticmethod
    def pretty_json(raw):
        try:
            return json.dumps(json.loads(raw), ensure_ascii=False, indent=2)
        except (ValueError, RecursionError):
            return raw

    def render_json(self, editor, raw):
        text = self.pretty_json(raw)
        scroll = editor.verticalScrollBar()
        offset = scroll.value()
        editor.setPlainText(text)
        scroll.setValue(offset)

    def copy_json(self):
        QApplication.clipboard().setText(self.json.toPlainText())

    def change_topic(self):
        self.freeze.setChecked(False)
        self.json.verticalScrollBar().setValue(0)
        self.refresh()

    def toggle_freeze(self, checked):
        self.freeze.setText('실시간 복귀' if checked else '고정')
        if checked:
            self.meta.setText('표시 고정  ·  고정 시점 기준 ' + self.meta.text())
        else:
            self.history.clearSelection()

    def inspect_event(self, item):
        stamp, topic, raw = item.data(Qt.UserRole)
        self.topic.blockSignals(True)
        self.topic.setCurrentIndex(self.topic.findData(topic))
        self.topic.blockSignals(False)
        self.freeze.setChecked(True)
        self.display_json(topic, raw, f'{stamp} 수신  ·  이력 고정')

    def shutdown_plugin(self):
        self.timer.stop()
        self.preview.stop()
        if self.cruise_request is not None:
            self.cruise_request.cancel()
        self.node.destroy_client(self.cruise_reader)
        self.node.destroy_publisher(self.exit_pub)
        self.missions.close()
        self.controls.close()
        for sub in self.subscriptions:
            self.node.destroy_subscription(sub)
