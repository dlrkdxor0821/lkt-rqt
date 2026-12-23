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
    QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QPushButton,
)
from crosswalk_monitor import command, manual_applied, reported_mode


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
        self.revoke = None
        self.sent_cycle = ''
        self.lateral_want = False
        self.lateral_off_pending = False
        self.lateral_due = 0
        self.lateral_pending = None
        self.kind = None
        self.mode_label = QLabel()
        self.mode_label.setStyleSheet('color:#526884;font-size:12px;')
        self.mode_label.setToolTip('현재 횡단 BT가 보고한 판단 방식입니다.')
        self.mode_label.hide()
        row.addWidget(self.mode_label)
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

    def set_lateral(self, on):
        # A deadman lease: the robot reverts within its TTL once heartbeats stop.
        self.lateral_off_pending = self.lateral_want and not on
        self.lateral_want = bool(on)
        self.lateral_due = 0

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
                elif self.kind == 'SIGNAL' and self.sent_cycle.startswith('rqt:revoke:'):
                    self.status.setText('허가 철회 · 브로커 확인')
                else:
                    self.status.setText(f'{self.kind} 브로커 확인 · {result}')
            except Exception as exc:
                self.go = self.stop = self.revoke = None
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
        names = {'AUTO': 'AI 자동', 'MANUAL': '수동 시험', 'OR': 'AI 또는 수동'}
        self.mode_label.setText('BT · ' + names.get(mode, '판단 미확인'))
        self.mode_label.setVisible(live)
        if not connected or not self.token or not live:
            self.go = self.stop = self.revoke = None
            if not self.pending and self.token:
                self.status.setText('SSH 연결 필요' if not connected else 'MQTT · 횡단 세션 대기')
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
        if phase == 'EXIT_DONE' and self.stop and self.stop['kind'] == 'STOP':
            self.stop = None
        if self.stop and (phase not in ('CROSS', 'EXIT_DONE') or p.get('session_id') != self.stop['session_id']):
            self.stop = None
        held = p.get('rqt_stop_id') if phase in ('CROSS', 'EXIT_DONE') else None
        if self.stop and self.stop['kind'] == 'RESUME' and held != self.stop['stop_id']:
            self.stop = None
        self.buttons['GO'].setToolTip(
            '로봇의 수동 허가 기능이 꺼져 있습니다.'
            if phase == 'PERMIT' and not p.get('manual_go_enabled') else '')
        for kind, on, enabled in (
                ('GO', self.go, self.go or (grant and not self.pending)),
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
