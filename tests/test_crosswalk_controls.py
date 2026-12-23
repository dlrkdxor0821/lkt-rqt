"""Offscreen RQT regressions. No SSH, broker, or robot connection."""
import json
import os
import sys
import time
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('python_qt_binding')
from python_qt_binding.QtWidgets import QApplication, QHBoxLayout, QLabel

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rqt_home' / 'outdoor'))
import crosswalk_controls as cc
from crosswalk_monitor import Monitor, PROGRESS, STATUS
from crosswalk_tasks import MissionBar


@pytest.fixture
def panel(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    monkeypatch.delenv('CROSSWALK_AUTOLOGIN', raising=False)
    monkeypatch.setenv('CROSSWALK_SOCKET', str(tmp_path))
    m = Monitor()
    now = time.monotonic()
    m.feed(PROGRESS, json.dumps(dict(robot_id='LKR-T2-001', active=True, stage='PERMIT',
           directive='HOLD', session_id='s1', manual_go_enabled=True, decision_mode='AUTO',
           mode_seq=0, stamp_ns=1)), now)
    m.feed(STATUS, json.dumps(dict(robot_id='LKR-T2-001', task_id='81f4322c',
                                  operation_state='WORKING')), now)
    row = QHBoxLayout()
    controls = cc.Controls(SimpleNamespace(monitor=m), row, QLabel())
    tasks = MissionBar(controls, row, QLabel())
    tasks.loaded = True
    controls.token = 'test'
    controls.lateral_pending = Future()
    try:
        yield controls, tasks, now
    finally:
        controls.close()
        tasks.close()
        app.processEvents()


@pytest.mark.parametrize('code', [409, 503, 401, 403])
def test_command_failure_does_not_confuse_conflict_with_logout(panel, monkeypatch, code):
    c, tasks, now = panel
    api = Mock()
    api.getresponse.return_value.status = code
    monkeypatch.setattr(cc, 'LocalAPI', lambda host: api)
    c.send(dict(kind='STOP', session_id='s1', stop_id='test-stop'))
    assert c.pending.exception(timeout=2)
    c.refresh(now)
    tasks.refresh()
    if code in (401, 403):
        assert not c.token and not tasks.cancel.isEnabled()
        assert not c.buttons['GO'].isEnabled()
        return
    assert str(code) in c.status.text()
    assert c.token and tasks.cancel.isEnabled()
    assert 'AI 자동' in c.mode_label.text()
    tasks.submit = Mock()
    tasks.cancel.click()
    tasks.submit.assert_called_once_with('lookup_run', '81f4322c')
    monkeypatch.setattr(time, 'monotonic', lambda: now + 4)
    c.refresh(now + 4)
    tasks.refresh()
    assert not tasks.cancel.isEnabled()
    assert c.mode_label.isHidden()
    api.request.assert_called_once()


@pytest.mark.parametrize('status', [200, 401])
def test_refresh_validates_replacement_without_locking_buttons(panel, monkeypatch, status):
    c, tasks, now = panel
    api = Mock()
    api.getresponse.return_value.status = status
    api.getresponse.return_value.read.return_value = b'{"roles":["ROBOT_ADMIN"]}'
    monkeypatch.setattr(cc, 'LocalAPI', lambda host: api)
    c.auto_session = True
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd) as reader, os.fdopen(write_fd, 'w') as writer:
        monkeypatch.setattr(sys, 'stdin', reader)
        writer.write('replacement\n')
        writer.flush()
        c.refresh(now)
        tasks.refresh()
        assert c.pending is None and tasks.cancel.isEnabled() and 'AI 자동' in c.mode_label.text()
        c.renewal.exception(timeout=2)
        c.refresh(now)
        assert c.token == ('replacement' if status == 200 else 'test')
        api.request.assert_called_once()
        assert api.request.call_args.args == ('GET', '/api/v1/auth/me')


def test_mode_is_read_only_and_never_reserved(panel):
    c, _, now = panel
    c.send = Mock()
    assert not hasattr(c, 'modes')
    for seq, (mode, label) in enumerate([('AUTO', 'AI 자동'), ('MANUAL', '수동 시험'), ('OR', 'AI 또는 수동')], 2):
        c.monitor.feed(PROGRESS, json.dumps(dict(c.monitor.progress, stamp_ns=seq,
                       decision_mode=mode, mode_seq=seq)), now)
        c.refresh(now)
        assert label in c.mode_label.text() and not c.mode_label.isHidden()
    c.refresh(now + 4)
    assert c.mode_label.isHidden()
    c.send.assert_not_called()
