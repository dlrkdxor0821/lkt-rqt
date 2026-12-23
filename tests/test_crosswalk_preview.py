"""Offline panel integration. No Web Viz credentials or DDS traffic."""
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('python_qt_binding')
pytest.importorskip('rqt_gui_py')
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rqt_home' / 'outdoor'))
from python_qt_binding.QtCore import QObject
from lkt_crosswalk import QApplication, Crosswalk, STATUS


def test_preview_does_not_dispatch_robot_commands(monkeypatch):
    monkeypatch.delenv('CROSSWALK_AUTOLOGIN', raising=False)
    monkeypatch.setenv('CROSSWALK_PREVIEW', '/missing-legacy-bridge')
    app = QApplication.instance() or QApplication([])
    context = QObject()
    context.node = Mock()
    context.add_widget = Mock()
    context.node.count_publishers.return_value = 0
    context.node.create_client.return_value.service_is_ready.return_value = False
    panel = Crosswalk(context)
    panel.timer.stop()
    panel.controls.send = Mock()
    panel.missions.submit = Mock()
    try:
        panel.widget.resize(1247, 960)
        panel.widget.show()
        app.processEvents()
        toggle = panel.virtual
        assert not toggle.isChecked()
        assert toggle.x() < panel.side_test.x()
        toggle.click()
        panel.refresh()
        app.processEvents()
        preview = panel.preview
        assert not hasattr(preview, 'advance') and not hasattr(preview, 'steps')
        assert preview.grant.isVisible() and preview.grant.isEnabled()
        assert not panel.side_test.isEnabled()
        assert panel.controls.buttons['STOP'].text() == '실기 정지 OFF'
        assert panel.tiles['AI 발행 상태'][0].text() == '가상 발행 준비 중'
        assert panel.controls.modes['MANUAL'].isChecked()
        assert not preview.ignore.isChecked()
        panel.missions.loaded = True
        panel.controls.token = 'test'
        panel.missions.choice.addItem('임시 미션', dict(map_name='test', steps=[], loop_count=1))
        panel.refresh()
        assert panel.missions.start.isEnabled() and panel.missions.reload.isEnabled()
        preview.grant.click()
        preview.hold.click()
        assert preview.hold.isChecked() and preview.grant.isChecked()
        app.processEvents()
        deadline = time.monotonic() + 5
        while not preview.verdict and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.02)
        panel.refresh()
        assert panel.tiles['AI 발행 상태'][0].text() == '가상 발행 중'
        assert '실기 43 발행자 없음' in panel.tiles['AI 발행 상태'][1].text()
        assert panel.tiles['AI 횡단 판정'][0].text() == '가상 불충족'
        assert preview.status(time.monotonic() + 2)[0] == '가상 발행 지연'
        if Path('/output').is_dir():
            panel.widget.grab().save('/output/preview.png')
        toggle.click()
        assert panel.tiles['AI 발행 상태'][0].text() == '발행자 없음'
        assert not preview.grant.isVisible() and panel.side_test.isEnabled()
        toggle.click()
        assert not any(x.isChecked() for x in (preview.ignore, preview.hold, preview.grant, preview.side))
        assert not panel.controls.lateral_want and not panel.controls.reserved
        panel.receive(STATUS, Mock(data=json.dumps(dict(robot_id='LKR-T2-001',
                      operation_state='WORKING', task_id='live'))))
        panel.refresh()
        assert toggle.isChecked() and toggle.isEnabled()
        assert panel.missions.cancel.isEnabled()
        assert panel.controls.buttons['STOP'].isVisible()
        toggle.click()
        panel.controls.send.assert_not_called()
        panel.missions.submit.assert_not_called()
        context.node.create_publisher.assert_not_called()
    finally:
        panel.shutdown_plugin()
        panel.widget.close()


@pytest.mark.skipif(os.getenv('ISOLATED_PREVIEW_TEST') != '1', reason='requires Docker --network none')
def test_published_verdict_is_local_and_stops_on_close(monkeypatch):
    import rclpy
    from std_msgs.msg import String
    from lkt_crosswalk import CrossingPreview

    monkeypatch.setenv('ROS_LOCALHOST_ONLY', '1')
    monkeypatch.setenv('ROS_DOMAIN_ID', '43')
    app = QApplication.instance() or QApplication([])
    view = CrossingPreview()
    contexts = []
    received = {43: [], 178: []}
    for domain in received:
        ctx = rclpy.context.Context()
        ctx.init(args=[], domain_id=domain)
        node = rclpy.create_node('preview_check', context=ctx)
        node.create_subscription(String, '/crosswalk_ai/verdict',
                                 lambda m, d=domain: received[d].append(json.loads(m.data)), 10)
        executor = rclpy.executors.SingleThreadedExecutor(context=ctx)
        executor.add_node(node)
        contexts.append((ctx, node, executor))

    def pump():
        app.processEvents()
        for _, _, executor in contexts:
            executor.spin_once(timeout_sec=0.01)

    def expect(value):
        before = len(received[178])
        end = time.monotonic() + 5
        while time.monotonic() < end:
            pump()
            if len(received[178]) >= before + 2 and received[178][-1]['verdict'] == value:
                assert received[178][-1]['simulated'] is True
                assert 'preview_step' not in received[178][-1]
                assert not received[43]
                return
        pytest.fail(view.info.text())

    try:
        view.start()
        expect('판정 불가')
        view.grant.click()
        expect('충족')
        view.side.click()
        expect('불충족')
        view.ignore.click()
        expect('충족')
        view.hold.click()
        expect('불충족')
        view.grant.click()
        expect('불충족')
        view.hold.click()
        expect('판정 불가')
        view.grant.click()
        expect('충족')
        view.hold.click()
        expect('불충족')
        view.hold.click()
        expect('충족')
        view.stop()
        for _ in range(10):
            pump()
        count = len(received[178])
        for _ in range(25):
            pump()
        assert len(received[178]) == count
        assert not received[43]
    finally:
        view.stop()
        for ctx, node, executor in contexts:
            executor.shutdown()
            node.destroy_node()
            ctx.shutdown()
