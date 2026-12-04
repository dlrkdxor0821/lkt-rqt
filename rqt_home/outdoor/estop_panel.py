"""Observe the physical stop and executor state; request control mode on click."""
import json
import time

from lk_robot_msgs.msg import RobotState
from lk_robot_msgs.srv import SetMode
from python_qt_binding.QtWidgets import QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String


ESTOP_TOPIC = '/robot/safety/estop'
STATE_TOPIC = '/robot/state'


class EStopPanel(QGroupBox):
    def __init__(self, node):
        super().__init__('비상정지')
        self.node = node
        grid = QGridLayout(self)
        self.observed, self.physical, self.mode, self.operation = labels = [
            QLabel('—') for _ in range(4)]
        for column, (label, key, title) in enumerate(zip(
            labels, ('estopTime', 'estopPhysical', 'estopMode', 'estopOperation'),
            ('조회 시각', 'ESTOP (물리 버튼)', 'control_mode (제어 모드)', 'operation_state (운영 상태)'),
        )):
            label.setObjectName(key)
            grid.addWidget(QLabel(title), 0, column)
            grid.addWidget(label, 1, column)
        self.auto_button = QPushButton('AUTO 요청')
        self.auto_button.setObjectName('modeAuto')
        self.manual_button = QPushButton('MANUAL 요청')
        self.manual_button.setObjectName('modeManual')
        buttons = QHBoxLayout()
        for button in (self.auto_button, self.manual_button):
            button.setAutoDefault(False)
            button.setEnabled(False)
            buttons.addWidget(button)
        grid.addLayout(buttons, 2, 2)
        self.result = QLabel()
        self.result.setObjectName('modeResult')
        self.result.setWordWrap(True)
        grid.addWidget(self.result, 3, 0, 1, 4)

        self.pressed = None
        self.robot_state = None
        self.requested = None
        self.future = None
        self.next_update = 0.0
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                         durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.estop_sub = node.create_subscription(String, ESTOP_TOPIC, self.receive_estop, qos)
        self.state_sub = node.create_subscription(RobotState, STATE_TOPIC, self.receive_state, qos)
        self.client = node.create_client(SetMode, '/robot/set_mode')
        self.auto_button.clicked.connect(lambda: self.request_mode('AUTO'))
        self.manual_button.clicked.connect(lambda: self.request_mode('MANUAL'))

    def receive_estop(self, msg):
        try:
            report = json.loads(msg.data)
            active = report.get('active') if isinstance(report, dict) else None
        except ValueError:
            active = None
        self.pressed = active if type(active) is bool else None

    def receive_state(self, msg):
        self.robot_state = (time.monotonic(), msg.control_mode, msg.operation_state)

    def poll(self, now):
        if now < self.next_update:
            return
        self.next_update = now + 0.25
        # The physical topic latches edges; an idle released switch can be silent.
        if self.node.count_publishers(ESTOP_TOPIC) == 0:
            self.pressed = None
        if self.node.count_publishers(STATE_TOPIC) == 0:
            self.robot_state = None
        state = self.robot_state
        fresh = state is not None and now - state[0] <= 3.5
        mode = state[1] if fresh else None
        self.observed.setText(time.strftime('%H:%M:%S'))
        self.physical.setText({True: '1 · 눌림', False: '0 · 해제', None: '미수신'}[self.pressed])
        self.mode.setText(mode or '미수신')
        self.operation.setText(state[2] if fresh and state[2] else '미수신')

        if self.requested:
            self.check_request(now, state if fresh else None)
        ready = not self.requested and mode in ('AUTO', 'MANUAL') and self.client.service_is_ready()
        self.auto_button.setEnabled(ready and mode != 'AUTO' and self.pressed is False)
        self.auto_button.setToolTip('물리 버튼 해제와 현재 제어 모드를 확인한 뒤 요청할 수 있습니다.')
        self.manual_button.setEnabled(ready and mode != 'MANUAL')

    def request_mode(self, mode):
        now = time.monotonic()
        self.next_update = 0
        self.poll(now)
        button = self.auto_button if mode == 'AUTO' else self.manual_button
        if not button.isEnabled():
            return
        try:
            self.future = self.client.call_async(SetMode.Request(trigger=mode))
        except Exception as error:
            self.result.setText(f'{mode} 요청 실패 · {error}')
            return
        self.requested = mode
        self.request_time = now
        self.auto_button.setEnabled(False)
        self.manual_button.setEnabled(False)
        self.result.setText(f'{mode} 요청 중')

    def check_request(self, now, state):
        mode = self.requested
        if self.future is not None and self.future.done():
            try:
                reply = self.future.result()
            except Exception as error:
                self.result.setText(f'{mode} 요청 실패 · {error}')
                self.requested = None
            else:
                if reply.success:
                    self.result.setText(f'{mode} 요청 수락 · 상태 확인 중')
                else:
                    self.result.setText(f'{mode} 요청 거부 · {reply.message}')
                    self.requested = None
            self.future = None
        if self.requested and self.future is None and state and state[0] >= self.request_time and state[1] == mode:
            self.result.setText(f'{mode} 전환 확인')
            self.requested = None
        if self.requested and now - self.request_time >= 5:
            self.result.setText(f'{mode} 전환 확인 시간 초과')
            self.cancel_pending()

    def cancel_pending(self):
        if self.future is not None:
            self.future.cancel()
            self.future = None
        self.requested = None

    def shutdown(self):
        self.cancel_pending()
        self.node.destroy_client(self.client)
        self.node.destroy_subscription(self.state_sub)
        self.node.destroy_subscription(self.estop_sub)
