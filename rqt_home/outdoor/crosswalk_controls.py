"""Authenticated MQTT controls via Web Viz over the launcher's private SSH socket."""
import http.client
import json
import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from python_qt_binding.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QPushButton,
)
from crosswalk_monitor import command


class LocalAPI(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(2)
        self.sock.connect(os.environ['CROSSWALK_SOCKET'])


def check_session():
    token = sys.stdin.readline(8192).strip()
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

        if os.environ.pop('CROSSWALK_AUTOLOGIN', '') == '1':
            self.kind = 'LOGIN'
            self.login.setText('자동 로그인 중')
            self.login.setEnabled(False)
            self.pending = self.pool.submit(check_session)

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
        self.pending = self.pool.submit(post, payload, self.token)
        self.due = time.monotonic() + .30
        self.login.setEnabled(False)

    def toggle(self, kind, checked):
        now = time.monotonic()
        if kind == 'GO':
            self.go = command(self.monitor, 'GO', now) if checked else None
            if self.go and self.go['kind'] != 'GO':
                self.go = None
        elif checked:
            self.stop = command(self.monitor, 'STOP', now)
        else:
            self.stop = command(self.monitor, 'GO', now)
        self.due = 0
        self.refresh(now)

    def refresh(self, now):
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
                else:
                    self.status.setText(f'{self.kind} 브로커 확인 · {result}')
            except Exception as exc:
                self.go = self.stop = None
                self.token = ''
                self.login.setText('다시 로그인')
                error = str(exc) if isinstance(exc, ValueError) else '연결 오류'
                self.status.setText('전송 미확인 · ' + error)
            self.pending = None
        self.login.setEnabled(connected and not self.token and not self.pending)
        if not connected or phase not in ('PERMIT', 'CROSS', 'EXIT_DONE') or p.get('robot_id') != 'LKR-T2-001':
            self.go = self.stop = None
            if not self.pending:
                self.status.setText('SSH 연결 필요' if not connected else 'MQTT · 횡단 세션 대기')
        if phase == 'EXIT_DONE':
            self.go = None
            if self.stop and self.stop['kind'] == 'STOP':
                self.stop = None
        if self.go and (p.get('session_id') != self.go['session_id']
                        or not p.get('manual_go_enabled')
                        or self.go['cycle_id'] != 'rqt:' + str(p.get('selected_entry_id'))):
            self.go = None
        if self.stop and (phase not in ('CROSS', 'EXIT_DONE') or p.get('session_id') != self.stop['session_id']):
            self.stop = None
        held = p.get('rqt_stop_id') if phase in ('CROSS', 'EXIT_DONE') else None
        if self.stop and self.stop['kind'] == 'RESUME' and held != self.stop['stop_id']:
            self.stop = None
        if phase == 'PERMIT' and not p.get('manual_go_enabled') and not self.pending:
            self.status.setText('AI 자동 모드 · 수동 허가 꺼짐')
        for kind, on, enabled in (
                ('GO', self.go, self.go or (phase == 'PERMIT' and command(self.monitor, 'GO', now))),
                ('STOP', held or self.stop, held or phase == 'CROSS')):
            b = self.buttons[kind]
            title = '횡단 허가' if kind == 'GO' else '횡단 정지'
            paused = kind == 'GO' and on and (held or self.stop)
            b.setText(title + ('  보류' if paused else '  ON' if on else '  OFF'))
            b.setChecked(bool(on))
            b.setEnabled(bool(connected and self.token and enabled and
                              (kind == 'GO' or not self.stop or held)))
        payload = self.stop or (None if held else self.go)
        if payload and self.token and not self.pending and now >= self.due:
            self.send(payload)

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.token = ''
