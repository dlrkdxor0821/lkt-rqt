import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rqt_home' / 'outdoor'))
from crosswalk_monitor import Monitor, PROGRESS, STAGE_KEYS, VERDICT  # noqa: E402


def progress(m, stage, stamp, action='HOLD', session='task-1', active=True, visited=()):
    data = dict(stage=stage, stamp_ns=stamp, directive=action, active=active,
                session_id=session, visited_stages=visited)
    m.feed(PROGRESS, json.dumps(data), stamp)


def test_progress_and_completion_require_real_transitions():
    m = Monitor()
    progress(m, 'ENTRY', 1, 'MOVE')
    progress(m, 'ENTRY', 2)
    assert not m.completed
    progress(m, 'PERMIT', 3, visited=['ENTRY', 'TURN'])
    assert m.completed == {'ENTRY', 'TURN'}
    progress(m, 'CROSS', 4, 'MOVE')
    progress(m, 'ENTRY', 1, 'MOVE')
    assert m.phase(4) == 'CROSS'
    assert m.phase(6) == 'STALE'
    progress(m, 'EXIT_DONE', 7)
    assert 'EXIT_DONE' not in m.completed
    progress(m, 'DONE', 8, 'COMPLETE')
    progress(m, 'DONE', 9, 'COMPLETE', active=False)
    assert m.completed == set(STAGE_KEYS)
    assert m.phase(12) == 'DONE'
    progress(m, 'ENTRY', 13, 'MOVE', session='task-2')
    assert not m.completed
    progress(m, 'DONE', 14, 'COMPLETE', active=False)
    assert m.phase(14) == 'ENTRY'


def test_no_stale_verdict_or_unbounded_history():
    m = Monitor()
    raw = json.dumps({'verdict': '충족'})
    m.feed(VERDICT, raw, 0)
    m.feed(VERDICT, raw, .5)
    assert len(m.events) == 1
    assert m.recent(VERDICT, 2.1, 1.5) == {}
    for bad in ['bad json', '[]', '{"verdict":{}}']:
        m.feed(VERDICT, bad, 3)
        assert m.recent(VERDICT, 3) == {}
    for i in range(500):
        m.feed(VERDICT, json.dumps({'verdict': '불충족' if i % 2 else '판정 불가'}), 4)
    assert len(m.events) == 150
    assert json.loads(m.events[0][-1])['verdict'] == '불충족'


def test_aborted_session_does_not_mark_every_step_green():
    m = Monitor()
    progress(m, 'ENTRY', 10, 'MOVE')
    progress(m, 'FAILED', 11, 'FAIL')
    assert m.phase(11) == 'FAILED'
    assert not m.completed
    progress(m, 'FAILED', 12, 'FAIL', active=False)
    assert m.phase(12) == 'INACTIVE'
