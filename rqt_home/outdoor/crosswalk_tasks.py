"""Web Viz mission selection for the Outdoor panel."""
import json
from concurrent.futures import ThreadPoolExecutor

from python_qt_binding.QtCore import Qt
from python_qt_binding.QtWidgets import QComboBox, QMessageBox, QPushButton

from crosswalk_controls import LocalAPI
from webviz_tasks import Tasks, ROBOT


class MissionBar:
    def __init__(self, controls, layout, status):
        self.controls = controls
        self.status = status
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.action = None
        self.loaded = False
        self.choice = QComboBox()
        self.choice.setMinimumWidth(270)
        self.choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.choice.currentIndexChanged.connect(self.describe)
        self.reload = QPushButton('새로고침')
        self.start = QPushButton('미션 실행…')
        self.start.setStyleSheet('QPushButton:enabled {background:#175ad0;color:white;font-weight:bold;}'
                                 'QPushButton:disabled {color:#8695aa;}')
        self.reload.clicked.connect(self.load)
        self.start.clicked.connect(self.preview)
        layout.addWidget(self.choice, 3)
        layout.addWidget(self.reload)
        layout.addWidget(status, 4)
        layout.addWidget(self.start)
        self.refresh()

    def message(self, text):
        self.status.setText(text)
        self.status.setToolTip(text)

    def describe(self):
        task = self.choice.currentData()
        if task:
            self.message(f"{task['map_name']} · {len(task['steps'])}스텝 · {task['loop_count']}회")
        else:
            self.message('실행할 미션을 선택하세요')

    def submit(self, action, *args):
        api = Tasks(LocalAPI, self.controls.token)
        self.action = action
        self.pending = self.pool.submit(getattr(api, action), *args)
        self.message({'listing': '미션 조회 중', 'preview': '전송 내용 확인 중',
                      'start': '실행 요청 중'}[action])
        for widget in (self.start, self.choice, self.reload):
            widget.setEnabled(False)

    def load(self):
        self.loaded = True
        self.submit('listing')

    def preview(self):
        self.submit('preview', self.choice.currentData())

    def confirm(self, payload):
        task = self.choice.currentData()
        box = QMessageBox(self.start)
        box.setWindowTitle('Web Viz 미션 실행 확인')
        box.setTextFormat(Qt.PlainText)
        box.setText(f"{ROBOT} 실기에서 ‘{task['name']}’ 미션을 실행할까요?")
        lines = [f"{task['map_name']} · {payload['loop_count']}회 · 로봇이 움직일 수 있습니다."]
        for step in payload['steps']:
            p = step.get('parameters') or {}
            fields = [step['step_type'], p.get('map_id'), p.get('landmark_id')]
            lines.append(f"{step['seq']}. " + ' · '.join(str(v) for v in fields if v))
        box.setInformativeText('\n'.join(lines[:9]) + ('\n… 전체 스텝은 상세 정보에서 확인' if len(lines) > 9 else ''))
        box.setDetailedText(json.dumps(payload, ensure_ascii=False, indent=2))
        run = box.addButton('실기 실행', QMessageBox.AcceptRole)
        cancel = box.addButton('취소', QMessageBox.RejectRole)
        box.setDefaultButton(cancel)
        box.exec_()
        if box.clickedButton() == run and self.controls.token:
            self.submit('start', task, payload)
        else:
            self.message('실행 취소')

    def refresh(self):
        if self.pending and self.pending.done():
            future, action = self.pending, self.action
            self.pending = None
            try:
                result = future.result()
                if action == 'listing':
                    self.choice.clear()
                    self.choice.addItem(f'저장 미션 선택 ({len(result)}개)')
                    for t in result:
                        self.choice.addItem(t['name'], t)
                    self.describe()
                elif action == 'preview':
                    self.action = 'confirm'
                    self.confirm(result)
                    if not self.pending:
                        self.action = None
                else:
                    self.choice.setCurrentIndex(0)
                    self.message(f'Web Viz 발행 완료 · 실행 ID {result}')
            except Exception as exc:
                self.action = None
                if isinstance(exc, PermissionError):
                    self.controls.token = ''
                    self.controls.login.setText('다시 로그인')
                if action == 'start':
                    self.choice.setCurrentIndex(0)
                self.message(str(exc) if isinstance(exc, (ValueError, RuntimeError, PermissionError))
                             else 'Web Viz 응답 확인 실패')
        if self.pending or self.action == 'confirm':
            return
        ready = bool(self.controls.token)
        if ready and not self.loaded:
            self.load()
            return
        if not ready:
            self.loaded = False
        self.choice.setEnabled(ready)
        self.reload.setEnabled(ready)
        self.start.setEnabled(ready and bool(self.choice.currentData()))

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
