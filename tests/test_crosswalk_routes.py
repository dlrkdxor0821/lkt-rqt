import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rqt_home' / 'outdoor'))
from crosswalk_monitor import Monitor, PROGRESS, STATUS
from crosswalk_routes import exit_request
from crosswalk_routes import active_routes


def fixture(now, **updates):
    m = Monitor()
    ids = dict(robot_id='LKR-T2-001', map_id='gong', task_id='demo', step_id='s', session_id='session')
    plan = dict(ids, action='TICK', floor='1', stamp_ns=100, waits=[dict(rank=7, id='A2'), dict(rank=1, id='A1')],
                exit_by_wait={'A1': dict(id='B3', x=8, y=0), 'A2': dict(id='B2', x=9, y=1)},
                exit=dict(id='fallback', x=0, y=2))
    plan.update(updates)
    for t, v in [(PROGRESS, dict(ids, stage='ENTRY', active=True, selected_entry_id='A1', manual_go_enabled=True, exit_confirmed=True, exit_selection_supported=True)),
                 (STATUS, dict(ids, operation_state='WORKING', pose=dict(posx=1, posy=0))),
                 ('/crosswalk/request', plan)]:
        m.feed(t, json.dumps(v), now)
    return m


def test_exact_mapping_and_fresh_session():
    m = fixture(5)
    _, routes, pose = active_routes(m, 5)
    assert [(r.rank, r.exit) for r in routes] == [(1, 'B3'), (7, 'B2')]
    assert pose == (1, 0)
    assert active_routes(m, 7) is None
    assert active_routes(fixture(5, session_id='old'), 5) is None
    assert active_routes(fixture(5, action='HALT'), 5) is None
    assert active_routes(fixture(5, exit_by_wait={}), 5) is None
    assert active_routes(fixture(5, waits=[{'rank': True, 'id': 'A1'}]), 5) is None
    assert active_routes(fixture(5, waits=[{'rank': 2, 'id': 'A1'}]*2), 5) is None
    m.feed(STATUS, '{}', 5)
    assert active_routes(m, 5)[2] is None
    plan = m.recent('/crosswalk/request', 5).copy()
    del plan['exit_by_wait']
    m.feed('/crosswalk/request', json.dumps(plan), 5)
    assert all(r.exit == 'fallback' for r in active_routes(m, 5)[1])


def test_read_only_route_widget(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('python_qt_binding')
    from python_qt_binding.QtWidgets import QApplication, QWidget, QHBoxLayout
    from crosswalk_route_view import RouteView

    app = QApplication.instance() or QApplication([])
    root = QWidget()
    line = QHBoxLayout(root)
    m = fixture(time.monotonic())
    view = RouteView(m, line)
    view.choice.setCurrentIndex(2)
    view.refresh(time.monotonic())
    view.apply.click()
    app.processEvents()
    assert view.isVisible() and 'B2' in view.detail.text()
    assert view.segment.delta == (8, 1)
    assert m.progress['stage'] == 'ENTRY'
    view.choice.setCurrentIndex(1)
    view.refresh(time.monotonic())
    assert not view.isVisible()
    view.apply.click()
    assert view.isVisible() and 'B3' in view.detail.text()
    plan = m.recent('/crosswalk/request', time.monotonic()).copy()
    plan['exit_by_wait']['A1'] = dict(id='B4', x=11, y=1)
    m.feed('/crosswalk/request', json.dumps(plan), time.monotonic())
    view.apply.click()
    assert not view.isVisible() and view.choice.currentData() is None
    view.choice.setCurrentIndex(1)
    view.refresh(time.monotonic())
    view.apply.click()
    assert view.isVisible() and 'B4' in view.detail.text()
    view.refresh(time.monotonic() + 3)
    assert not view.isVisible() and not view.apply.isEnabled()
    view.close()
    root.close()


def test_wait_here_emits_selected_rank_only_when_live(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('python_qt_binding')
    from python_qt_binding.QtWidgets import QApplication, QWidget, QHBoxLayout
    from crosswalk_route_view import RouteView

    app = QApplication.instance() or QApplication([])
    root = QWidget()
    line = QHBoxLayout(root)
    m = fixture(time.monotonic())
    sent = []
    view = RouteView(m, line, sent.append)
    view.refresh(time.monotonic())
    view.choice.setCurrentIndex(2)  # 7순위 → B2
    view.refresh(time.monotonic())
    assert view.select_exit.isEnabled()
    view.select_exit.click()
    assert [r.rank for r in sent] == [7]
    # Before the turn is confirmed, a PERMIT report alone is insufficient.
    old = m.progress.copy()
    m.feed(PROGRESS, json.dumps(dict(old, stage='PERMIT')), time.monotonic())
    view.refresh(time.monotonic())
    assert not view.select_exit.isEnabled()
    plan = m.recent('/crosswalk/request', time.monotonic())
    plan['motion'] = dict(state='TURNED', turn_candidate_id='A1')
    m.feed('/crosswalk/request', json.dumps(plan), time.monotonic())
    m.feed(PROGRESS, json.dumps(dict(old, stage='PERMIT', exit_wait_id='A1',
                                   directive='HOLD', wait_here_requested=True)), time.monotonic())
    view.refresh(time.monotonic())
    assert view.select_exit.isEnabled() and '출구 변경' in view.select_exit.text()
    msg = exit_request(m, view.choice.currentData(), time.monotonic())
    assert msg['previous_exit_wait_id'] == msg['wait_id'] == 'A1'
    assert msg['exit_wait_id'] == 'A2' and msg['exit_id'] == 'B2'
    view.choice.setCurrentIndex(1)
    view.refresh(time.monotonic())
    assert not view.select_exit.isEnabled()
    view.choice.setCurrentIndex(2)
    m.feed(PROGRESS, json.dumps(old), time.monotonic())
    # No pose (status cleared) disables the request.
    m.feed(STATUS, '{}', time.monotonic())
    view.refresh(time.monotonic())
    assert not view.select_exit.isEnabled()
    view.select_exit.click()
    assert [r.rank for r in sent] == [7]
    # Without a callback the button never arms.
    bare_root = QWidget()
    bare = RouteView(fixture(time.monotonic()), QHBoxLayout(bare_root), None)
    bare.refresh(time.monotonic())
    assert not bare.select_exit.isEnabled()
    view.close()
    bare.close()
    root.close()


def test_crossing_or_retired_session_clears_options():
    m = fixture(7)
    for stage, active in [('CROSS', True), ('ENTRY', False)]:
        data = dict(m.progress, stage=stage, active=active)
        m.feed(PROGRESS, json.dumps(data), 7.5)
        assert active_routes(m, 7.5) is None


@pytest.mark.parametrize('change', ['pose', 'session', 'turn', 'unchanged'])
def test_confirmation_rechecks_scope_without_real_publishing(change):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('rqt_gui_py')
    from unittest.mock import Mock
    from python_qt_binding.QtCore import QTimer
    from python_qt_binding.QtWidgets import QApplication, QMessageBox, QWidget
    from lkt_crosswalk import Crosswalk
    app = QApplication.instance() or QApplication([])
    panel = Mock()
    panel.widget = QWidget()
    panel.monitor = m = fixture(time.monotonic())
    route = active_routes(m, time.monotonic())[1][1]
    panel.routes.choice.currentData.return_value = route

    def accept():
        if change == 'pose':
            m.feed(STATUS, '{}', time.monotonic())
        if change in ('turn', 'session'):
            fields = dict(stage='TURN') if change == 'turn' else dict(session_id='next')
            m.feed(PROGRESS, json.dumps(dict(m.progress, **fields)), time.monotonic())
        dialog = app.activeModalWidget()
        next(b for b in dialog.buttons() if dialog.buttonRole(b) == QMessageBox.AcceptRole).click()

    QTimer.singleShot(10, accept)
    Crosswalk.request_exit(panel, route)
    if change == 'unchanged':
        panel.exit_pub.publish.assert_called_once()
        command = json.loads(panel.exit_pub.publish.call_args.args[0].data)
        assert command == exit_request(m, route, time.monotonic())
        assert command['wait_id'] == 'A1' and command['exit_id'] == 'B2'
    else:
        panel.exit_pub.publish.assert_not_called()


def test_wait_list_appears_on_first_matching_plan():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('python_qt_binding')
    from python_qt_binding.QtWidgets import QApplication, QWidget, QHBoxLayout
    from crosswalk_route_view import RouteView

    app = QApplication.instance() or QApplication([])
    root = QWidget()
    m = Monitor()
    view = RouteView(m, QHBoxLayout(root))
    t = time.monotonic()
    source = fixture(t)
    for topic in (STATUS, PROGRESS, '/crosswalk/request'):
        m.feed(topic, source.samples[topic][1], t)
        view.refresh(t)
        if topic != '/crosswalk/request':
            assert not view.choice.isEnabled()
            assert view.choice.currentText() == '횡단 정보 대기'
    assert view.choice.isEnabled() and view.choice.count() == 3
    assert view.choice.currentData() is None
    assert view.choice.itemData(1).rank == 1
    assert view.choice.itemData(2).rank == 7
    root.close()
    view.close()
    app.processEvents()


def test_wait_diagnostics_uses_measured_pose_not_exit_rank():
    import math
    from crosswalk_routes import wait_diagnostics
    m = fixture(5)
    plan = m.recent('/crosswalk/request', 5)
    plan['waits'][1].update(x=0, y=0, theta=math.pi / 2,
                            arrival_width_m=2., arrival_height_m=1.)
    plan['waits'][0].update(x=10, y=0, theta=0)
    m.recent(STATUS, 5)['pose']['postheta'] = 0
    assert '1순위' in wait_diagnostics(m, 5)
    assert '좌우 1.00/0.50m' in wait_diagnostics(m, 5)
    assert '90.0°' in wait_diagnostics(m, 5)
    m.recent(STATUS, 5)['pose'].update(posx=0, postheta=-3*math.pi/2)
    assert '실행기 확인' in wait_diagnostics(m, 5)
    assert '수신 대기' in wait_diagnostics(m, 8)
    m.recent(STATUS, 5)['pose']['postheta'] = float('nan')
    assert '수신 대기' in wait_diagnostics(m, 5)
