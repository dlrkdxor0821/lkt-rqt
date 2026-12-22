import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rqt_home' / 'outdoor'))
from webviz_tasks import ROBOT, Tasks  # noqa: E402

TASK = dict(id='92b30229', name='실내-횡단보도-테스트', robot_type='tron2')


def preview(stamp='now', **changes):
    payload = dict(robot_id=ROBOT, task_id=TASK['id'], issued_at=stamp,
                   steps=[dict(seq=1, step_type='MOVE_TO')])
    return dict(dict(robot_id=ROBOT, task_id=TASK['id'], robot_type='tron2',
                     payload=payload, topic='robot/task/LKR-T2-001'), **changes)


def response(data, status=200):
    r = Mock(status=status)
    r.read.return_value = json.dumps(data).encode()
    return r


def session(*results):
    api = Mock()
    api.return_value.getresponse.side_effect = results
    return Tasks(api, 'test'), api.return_value.request


def test_list_uses_session_and_filters_robot_types():
    tasks, request = session(response(dict(tasks=[TASK, dict(TASK, robot_type='other')])))
    assert tasks.listing() == [TASK]
    request.assert_called_once_with('GET', '/api/v1/tasks?robot_type=tron2',
                                    headers={'Authorization': 'Bearer test'})


def test_preview_then_confirm_once():
    tasks, request = session(response(preview()), response(preview('later')),
                             response(dict(id='run', task_id=TASK['id'])))
    confirmed = tasks.preview(TASK)
    assert request.call_count == 1
    assert tasks.start(TASK, confirmed) == 'run'
    assert [c.args for c in request.call_args_list] == [
        ('GET', '/api/v1/tasks/92b30229/preview-publish'),
        ('GET', '/api/v1/tasks/92b30229/preview-publish'),
        ('POST', '/api/v1/tasks/92b30229/start')]


@pytest.mark.parametrize('change', [dict(topic='outdoorcert/robot/task/LKR-T2-001'),
                                    dict(topic='wrong'), dict(robot_id='other'),
                                    dict(task_id='other'), dict(robot_type='other')])
def test_wrong_target(change):
    tasks, request = session(response(preview(**change)))
    with pytest.raises(ValueError):
        tasks.preview(TASK)
    assert request.call_count == 1


def test_changed_steps_do_not_start():
    tasks, request = session(response(preview()))
    with pytest.raises(ValueError, match='변경'):
        tasks.start(TASK, {'steps': ['old']})
    assert request.call_count == 1


def test_timeout_no_retry():
    tasks, request = session(response(preview()), response(preview()), TimeoutError())
    with pytest.raises(RuntimeError, match='미확인'):
        tasks.start(TASK, tasks.preview(TASK))
    assert request.call_count == 3


def test_server_block_is_visible():
    tasks, request = session(response(preview()), response(preview()),
                             response(dict(detail='측위 확인'), 409))
    with pytest.raises(ValueError, match='측위 확인'):
        tasks.start(TASK, tasks.preview(TASK))
    assert request.call_count == 3


def test_expired():
    tasks, _ = session(response({}, 401))
    with pytest.raises(PermissionError):
        tasks.listing()
