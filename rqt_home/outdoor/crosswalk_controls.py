"""Authenticated MQTT controls via Web Viz over the launcher's private SSH socket."""
import http.client
import json
import os
import select
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from python_qt_binding.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
)
from crosswalk_monitor import command, manual_applied, mode_idle, reported_mode


class LocalAPI(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(2)
        self.sock.connect(os.environ['CROSSWALK_SOCKET'])


def check_session():
    line = sys.stdin.readline(8192)
    if not line:
        raise EOFError
    token = line.strip()
    if not token or not token.isascii() or not token.isprintable():
        raise ValueError('자동 로그인 실패')
    api = LocalAPI('localhost')
    try:
        api.request('GET', '/api/v1/auth/me', headers={'Authorization': 'Bearer ' + token})
        response = api.getresponse()
        if response.status == 200:
            data = json.loads(response.read(65536))
            if isinstance(data, dict) and 'ROBOT_ADMIN' in (data.get('roles') or []):
                return token
        raise ValueError('관리자 인증 실패')
    finally:
        api.close()


def post(payload, token):
    api = LocalAPI('localhost')
    headers = {'Content-Type': 'application/json'}
    path = '/api/v1/auth/login'
    if token:
        headers['Authorization'] = 'Bearer ' + token
        path = '/api/v1/lkt/crosswalk/input'
    try:
        api.request('POST', path, json.dumps(payload).encode(), headers)
        response = api.getresponse()
        if response.status in (401, 403):
            raise PermissionError('HTTP ' + str(response.status))
        if response.status == 409:
            raise ValueError('횡단 세션 변경·만료 (HTTP 409) · 현재 상태 확인 후 다시 선택')
        if response.status != 200:
            raise ValueError('HTTP ' + str(response.status))
        data = json.loads(response.read(65536))
        if not isinstance(data, dict):
            raise ValueError('응답 형식 오류')
        if not token:
            return data['access_token']
        if (data.get('published') is not True or data.get('kind') != payload['kind']
                or data.get('session_id') != payload['session_id']):
            raise ValueError('발행 미확인')
        return data['seq']
    finally:
        api.close()


class Controls:
    def __init__(self, panel, row, status):
        self.monitor = panel.monitor
        self.status = status
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.token = ''
        self.go = self.stop = None
        self.due = 0
        self.login = QPushButton('Web Viz 로그인')
        self.login.clicked.connect(self.authenticate)
        row.addWidget(self.login)
        row.addWidget(status, 1)
        self.revoke = self.switch = None
        self.sent_cycle = ''
        self.lateral_want = False
        self.lateral_off_pending = False
        self.lateral_due = 0
        self.lateral_pending = None
        self.kind = None
        self.reserved = None
        self.reserved_after = None
        self.modes = {}
        title = QLabel('횡단 판단 모드')
        title.setStyleSheet('color:#192d44;font-weight:bold;font-size:13px;')
        row.addWidget(title)
        for mode, title, color in [('AUTO', 'AI 자동', '#175ad0'), ('MANUAL', '수동 시험', '#995100'),
                                   ('OR', 'AI 또는 수동', '#6550a0')]:
            b = QPushButton(title)
            b.setCheckable(True)
            b.setEnabled(False)
            b.setStyleSheet('QPushButton:checked {background:' + color +
                            ';color:white;font-weight:bold;} QPushButton:disabled:!checked {color:#8695aa;}')
            b.clicked.connect(lambda checked, target=mode: self.change_mode(target))
            self.modes[mode] = b
            row.addWidget(b)
        self.modes['OR'].setToolTip('횡단 허가가 OFF여도 AI 충족으로 출발할 수 있습니다.')
        row.addSpacing(10)
        self.buttons = {}
        for kind, title, color in [('GO', '횡단 허가', '#087956'), ('STOP', '횡단 정지', '#b62538')]:
            b = QPushButton(title)
            b.setCheckable(True)
            b.setEnabled(False)
            b.setMinimumWidth(116)
            b.setStyleSheet('QPushButton:checked {background:' + color +
                            ';color:white;font-weight:bold;} QPushButton:disabled:!checked {color:#8695aa;}')
            b.clicked.connect(lambda checked, k=kind: self.toggle(k, checked))
            self.buttons[kind] = b
            row.addWidget(b)

        self.renewal = None
        self.auto_session = os.environ.pop('CROSSWALK_AUTOLOGIN', '') == '1'
        if self.auto_session:
            self.kind = 'LOGIN'
            self.login.setText('자동 로그인 중')
            self.login.setEnabled(False)
            self.pending = self.pool.submit(check_session)

    def renew_session(self):
        # The launcher sends fresh credentials privately before the 24h expiry.
        # Validate them independently so a refresh never occupies a button slot.
        if self.renewal and self.renewal.done():
            try:
                token = self.renewal.result()
                if self.auto_session and self.token:
                    self.token = token
            except EOFError:
                self.auto_session = False
            except Exception:
                self.status.setText('자동 갱신 실패 · 기존 로그인 유지')
            self.renewal = None
        if self.auto_session and self.token and not self.renewal:
            if select.select([sys.stdin], [], [], 0)[0]:
                self.renewal = self.pool.submit(check_session)

    def authenticate(self):
        dialog = QDialog(self.login)
        dialog.setWindowTitle('Jetson-004 · Web Viz 관리자')
        form = QFormLayout(dialog)
        user, password = QLineEdit(), QLineEdit()
        password.setEchoMode(QLineEdit.Password)
        form.addRow('아이디', user)
        form.addRow('비밀번호', password)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec_() and user.text() and password.text():
            self.send(dict(username=user.text(), password=password.text()))
        password.clear()
        dialog.deleteLater()

    def send(self, payload):
        self.kind = payload.get('kind', 'LOGIN')
        self.sent_cycle = payload.get('cycle_id', '')
        self.pending = self.pool.submit(post, payload, self.token)
        self.due = time.monotonic() + .30
        self.login.setEnabled(False)

    def change_mode(self, target):
        now = time.monotonic()
        idle = mode_idle(self.monitor, now)
        if idle and (target == 'AUTO' or self.reserved == target):
            if target == 'AUTO':
                self.reserved = None
            self.refresh(now)
            return
        self.modes[target].setChecked(False)
        request = command(self.monitor, target, now)
        session = self.monitor.session
        if not idle and (not request or not self.token or self.go or self.pending or self.switch or self.revoke):
            return
        initial_seq = self.monitor.progress.get('mode_seq')
        box = QMessageBox(self.login)
        box.setWindowTitle('횡단 판단 모드 전환')
        if target == 'MANUAL':
            box.setText('다음 횡단 1회에 수동 시험을 예약할까요?' if idle
                        else '현재 횡단을 수동 시험 모드로 바꿀까요?')
            box.setInformativeText('통제된 실내에서만 사용하세요. AI 판정은 계속 표시되며, '
                                   '판정 불가 시 수동 허가로 출발할 수 있습니다. 불충족·위험 정지 중에는 출발하지 않습니다.')
        elif target == 'OR':
            box.setText('다음 횡단 1회에 AI 또는 수동을 예약할까요?' if idle
                        else '현재 횡단을 AI 또는 수동 모드로 바꿀까요?')
            box.setInformativeText('통제된 실내에서만 사용하세요. 횡단 허가가 OFF여도 AI 충족으로 출발할 수 있습니다. '
                                   'AI 불충족과 안전 정지가 우선합니다.')
        else:
            box.setText('AI 자동 모드로 돌아갈까요?')
            box.setInformativeText('새 AI 허가가 도착하면 로봇이 출발할 수 있습니다.')
        accept = box.addButton('예약' if idle else '전환', QMessageBox.AcceptRole)
        box.setDefaultButton(box.addButton('유지', QMessageBox.RejectRole))
        box.exec_()
        if box.clickedButton() != accept:
            return
        now = time.monotonic()
        if idle:
            if mode_idle(self.monitor, now) and self.monitor.session == session:
                self.reserved = target
                self.reserved_after = session
                self.refresh(now)
            else:
                self.status.setText('횡단 상태 변경 · 예약 취소')
            return
        if (command(self.monitor, target, now) != request or not self.token
                or self.monitor.progress.get('mode_seq') != initial_seq
                or self.go or self.pending or self.switch or self.revoke):
            self.status.setText('상태 변경 · 전환 요청 취소')
            return
        self.send_mode(target, request, now)
        self.refresh(now)

    def set_lateral(self, on):
        # A deadman lease: the robot reverts within its TTL once heartbeats stop.
        self.lateral_off_pending = self.lateral_want and not on
        self.lateral_want = bool(on)
        self.lateral_due = 0

    def send_mode(self, target, request, now):
        self.switch = (target, request['session_id'], None, now + 5)
        self.status.setText('판단 모드 전환 요청 중')
        self.send(request)

    def toggle(self, kind, checked):
        now = time.monotonic()
        if kind == 'GO':
            grant = command(self.monitor, 'GO', now)
            if not checked and self.go and self.go == grant:
                self.revoke = self.go
            self.go = grant if checked and grant and grant['kind'] == 'GO' else None
        elif checked:
            self.stop = command(self.monitor, 'STOP', now)
        else:
            resume = command(self.monitor, 'GO', now)
            self.stop = resume if resume and resume['kind'] == 'RESUME' else None
        self.due = 0
        self.refresh(now)

    def refresh(self, now):
        self.renew_session()
        p = self.monitor.progress
        phase = self.monitor.phase(now)
        connected = os.path.exists(os.getenv('CROSSWALK_SOCKET', ''))
        if self.pending and self.pending.done():
            try:
                result = self.pending.result()
                if self.kind == 'LOGIN':
                    self.token = result
                    self.login.setText('관리자 연결됨')
                    self.status.setText('MQTT 준비')
                elif self.kind == 'SIGNAL' and self.switch:
                    target, session, _, deadline = self.switch
                    self.switch = (target, session, result, deadline)
                    self.status.setText('로봇 모드 응답 대기')
                elif self.kind == 'SIGNAL' and self.sent_cycle.startswith('rqt:revoke:'):
                    self.status.setText('허가 철회 · 브로커 확인')
                else:
                    self.status.setText(f'{self.kind} 브로커 확인 · {result}')
            except Exception as exc:
                self.go = self.stop = self.revoke = self.switch = None
                if self.kind == 'LOGIN' or isinstance(exc, PermissionError):
                    self.auto_session = False
                    self.token = ''
                    self.login.setText('다시 로그인')
                error = str(exc) if isinstance(exc, (ValueError, PermissionError)) else '연결 오류'
                self.status.setText('전송 미확인 · ' + error)
            self.pending = None
        self.login.setEnabled(connected and not self.token and not self.pending)
        live = (phase in ('ENTRY', 'TURN', 'PERMIT', 'CROSS', 'EXIT_DONE')
                and p.get('robot_id') == 'LKR-T2-001')
        mode = reported_mode(p) if live else None
        if not connected or not self.token or not live:
            self.go = self.stop = self.revoke = self.switch = None
            if not self.pending and self.token:
                self.status.setText('SSH 연결 필요' if not connected else 'MQTT · 횡단 세션 대기')
        idle = mode_idle(self.monitor, now)
        if idle:
            mode = self.reserved or 'AUTO'
            if self.reserved:
                self.status.setText(f'다음 횡단 1회 · {self.modes[mode].text()} 예약' +
                                    ('' if connected and self.token else ' · 로그인 필요'))
            elif connected and self.token:
                self.status.setText('다음 횡단 · AI 자동 (기본)')
        elif self.reserved:
            # Consume even on lost authorization. Never forward a failed reservation
            # to a later crossing or issue GO as part of the mode request.
            target, self.reserved = self.reserved, None
            request = command(self.monitor, target, now)
            if (request and self.monitor.session != self.reserved_after
                    and connected and self.token and not self.pending):
                self.send_mode(target, request, now)
            elif mode != target:
                self.status.setText('모드 예약 미적용 · 현재 모드 확인')
        if live and mode and self.status.text().startswith(('다음 횡단', '로봇 적용 · ')):
            self.status.setText('로봇 적용 · ' + self.modes[mode].text())
        if self.switch:
            target, session, seq, deadline = self.switch
            if p.get('session_id') != session or now >= deadline:
                self.switch = None
                self.status.setText('로봇 모드 변경 미확인')
            elif type(seq) is int and p.get('mode_seq') == seq and mode == target:
                self.switch = None
                self.status.setText('로봇 적용 · ' + self.modes[target].text())
        grant = command(self.monitor, 'GO', now)
        if grant and (grant['kind'] != 'GO' or self.stop):
            grant = None
        if self.go != grant:
            self.go = None
        if (live and connected and self.token and not self.go and self.kind == 'GO'
                and phase == 'CROSS'):
            self.status.setText('새 횡단 허가 필요' if grant else '횡단 보류' if p.get('directive') == 'HOLD' else '횡단 진행 중')
        if self.revoke != grant:
            self.revoke = None
        if self.revoke and not self.pending:
            self.send(dict(kind='SIGNAL', state='UNKNOWN', session_id=self.revoke['session_id'],
                           cycle_id='rqt:revoke:' + self.revoke['cycle_id']))
            self.revoke = None
        for target, button in self.modes.items():
            button.setChecked(mode == target)
            button.setEnabled(idle or bool(connected and self.token and not self.go and not self.pending
                                   and not self.switch and command(self.monitor, target, now)))
        if phase == 'EXIT_DONE' and self.stop and self.stop['kind'] == 'STOP':
            self.stop = None
        if self.stop and (phase not in ('CROSS', 'EXIT_DONE') or p.get('session_id') != self.stop['session_id']):
            self.stop = None
        held = p.get('rqt_stop_id') if phase in ('CROSS', 'EXIT_DONE') else None
        if self.stop and self.stop['kind'] == 'RESUME' and held != self.stop['stop_id']:
            self.stop = None
        if phase == 'PERMIT' and not p.get('manual_go_enabled') and not self.pending and self.token:
            self.status.setText('AI 자동 모드 · 수동 허가 꺼짐')
        for kind, on, enabled in (
                ('GO', self.go, self.go or (grant and not self.switch and not self.pending)),
                ('STOP', held or self.stop, held or phase == 'CROSS')):
            b = self.buttons[kind]
            applied = kind == 'GO' and manual_applied(self.monitor, now)
            if kind == 'GO':
                text = '수동 허가 적용 중' if applied else '허가 전송 중' if on else '횡단 허가  OFF'
            else:
                text = '횡단 정지  ON' if on else '횡단 정지  OFF'
            b.setText(text)
            b.setChecked(bool(on or applied))
            b.setEnabled(bool(connected and self.token and enabled and
                              (kind == 'GO' or not self.stop or held)))
        # Heartbeats ride a separate in-flight slot so they never disable the
        # interactive buttons (mode/GO/STOP/missions gate on self.pending).
        if self.lateral_pending and self.lateral_pending.done():
            try:
                self.lateral_pending.result()
            except Exception:
                self.lateral_due = now + 2.0  # transient broker/auth error; retry quietly
            self.lateral_pending = None
        if self.lateral_want or self.lateral_off_pending:
            lateral = command(self.monitor, 'LATERAL_ON' if self.lateral_want else 'LATERAL_OFF', now)
            if lateral and connected and self.token and not self.lateral_pending and now >= self.lateral_due:
                self.lateral_due = now + 1.0
                self.lateral_off_pending = False
                self.lateral_pending = self.pool.submit(post, lateral, self.token)
        payload = self.stop or (None if held else self.go)
        if payload and self.token and not self.pending and now >= self.due:
            self.send(payload)

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.token = ''
