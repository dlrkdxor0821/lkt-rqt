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


def test_old_session_and_unrelated_traffic_cannot_clear_stop():
    m = Monitor()
    progress(m, 'ENTRY', 1, session='old')
    progress(m, 'CROSS', 2, session='new')
    def signal(kind, stop_id):
        m.feed('/crosswalk/ai_input', json.dumps(dict(
            session_id='new', kind=kind, stop_id=stop_id)), 3)
    signal('STOP', 'pedestrian')
    signal('TRAFFIC', None)
    progress(m, 'ENTRY', 4, session='old')
    signal('RESUME', 'wrong')
    assert m.session == 'new' and m.stop_id == 'pedestrian'
    signal('RESUME', 'pedestrian')
    assert m.stop_id is None


def test_verdict_identifies_wrong_candidate_mode_and_phase():
    m = Monitor()
    m.feed(PROGRESS, json.dumps(dict(session_id='s', stage='PERMIT', active=True,
                                    phase='WAITING', signal='PRESENT')), 1)
    m.feed('/crosswalk/status', '{"session_id":"s","entry_id":"A-2"}', 1)
    valid = dict(verdict='충족', crosswalk_entry_id='A-2', mode='signalized',
                 crosswalk_phase='WAITING')
    for override in [dict(crosswalk_entry_id='A-1'), dict(mode='unsignalized'),
                     dict(crosswalk_phase='CROSSING')]:
        m.feed(VERDICT, json.dumps({**valid, **override}), 1.1)
        assert m.verdict_context(1.2)
    m.feed(VERDICT, json.dumps(valid), 1.3)
    assert not m.verdict_context(1.4)


def test_manual_inputs_are_scoped_to_robot_stage_and_fresh_session():
    from crosswalk_monitor import command
    m = Monitor()
    d = dict(active=True, session_id='s', robot_id='LKR-T2-001', stage='PERMIT',
             selected_entry_id='A-2', manual_go_enabled=False)
    def select(kind='GO', now=1):
        m.feed(PROGRESS, json.dumps(d), 1)
        return command(m, kind, now)
    assert not select()
    d['manual_go_enabled'] = True
    assert not select()  # Older supervisor without an acknowledged mode.
    d.update(decision_mode='AUTO', mode_seq=0)
    assert not select()
    assert select('MANUAL') == dict(session_id='s', kind='SIGNAL', state='UNKNOWN',
                                     cycle_id='rqt:mode:MANUAL')
    d.update(decision_mode='MANUAL', mode_seq=15, manual_cycle_id='permit-15')
    assert select() == dict(session_id='s', kind='GO', cycle_id='permit-15')
    assert not select(now=3)
    assert not select('STOP')
    d['stage'] = 'CROSS'
    assert not select()
    assert select('STOP')['stop_id'].startswith('rqt:')
    d['rqt_stop_id'] = 'sensor'
    assert not select()
    d['rqt_stop_id'] = 'rqt:abc'
    assert select() == dict(session_id='s', kind='RESUME', stop_id='rqt:abc')
    d['robot_id'] = 'another'
    assert not select('STOP')
    assert not select()


def test_verdict_stream_is_independent_of_session_and_result():
    m = Monitor()
    assert m.verdict_stream(0, 1)[0] == '발행자 없음'
    assert m.verdict_stream(1, 1)[0] == '메시지 대기'
    m.feed(VERDICT, '{"verdict":"판정 불가"}', 1)
    progress(m, 'ENTRY', 2)
    assert m.verdict_stream(1, 2) == ('수신 중', '발행자 1개 · 1.0초 전')
    assert m.verdict_stream(1, 3)[0] == '수신 지연'
    assert m.verdict_stream(0, 3)[0] == '발행자 없음'
    m.feed(VERDICT, 'invalid', 4)
    assert m.verdict_stream(2, 4)[0] == '형식 오류'


def test_control_view_extracts_wire_fields_and_clears_on_completion():
    from crosswalk_monitor import CROSSWALK_VIEW, MQTT_STATUS, TOPICS
    m = Monitor()
    assert CROSSWALK_VIEW not in TOPICS
    assert m.sample(CROSSWALK_VIEW) is None
    d = dict(map_id='m', crosswalk=dict(entry_id='A', phase='COMPLETED', signal='ABSENT'),
             congestion_stop_id='', operation_state='WORKING', crosswalk_recovery_required=False)
    raw = json.dumps(dict(d, pose={'posx': 0}, battery=99))
    m.feed(MQTT_STATUS, raw, 12)
    stamp, view, parsed = m.sample(CROSSWALK_VIEW)
    assert stamp == 12 and json.loads(view) == parsed == d
    assert m.sample(MQTT_STATUS)[1] == raw
    m.feed(MQTT_STATUS, '{"map_id":"m"}', 13)
    assert m.sample(CROSSWALK_VIEW)[2] == {'map_id': 'm'}


def test_repeat_targets_and_trial_events_have_individual_history_rows():
    from crosswalk_monitor import TARGET, TRIAL, EVENTS
    m = Monitor()
    for i in range(2):
        m.feed(TARGET, '{"group_id":"1","signal":"PRESENT","nodes":[]}', i)
    assert len(m.events) == 2 and '1' in m.events[0][2]
    for kind, name in EVENTS.items():
        for i in range(2):
            m.feed(TRIAL, json.dumps(dict(event_type=kind, task_id=str(i))), i)
            assert name in m.events[0][2] and kind in m.events[0][2]
        assert [json.loads(m.events[i][3])['task_id'] for i in range(2)] == ['1', '0']
    assert len(m.events) == 12


def test_mqtt_samples_do_not_fall_back_to_ros_or_hide_repeat_events():
    from crosswalk_monitor import MQTT_STATUS, MQTT_TRIAL, STATUS, TRIAL
    m = Monitor()
    event = '{"event_type":"PROTECTIVE_STOP"}'
    m.feed(STATUS, '{"map_id":"m"}', 1)
    m.feed(TRIAL, event, 1)
    assert not m.sample(MQTT_STATUS) and not m.sample(MQTT_TRIAL)
    m.feed(MQTT_STATUS, '{"map_id":"wire"}', 2)
    m.feed(MQTT_TRIAL, event, 3)
    m.feed(MQTT_TRIAL, event, 4)
    assert m.sample(MQTT_STATUS)[2]['map_id'] == 'wire'
    assert m.sample(MQTT_TRIAL)[:2] == (4, event)
    assert [e[1] for e in list(m.events)[:3]] == [MQTT_TRIAL, MQTT_TRIAL, TRIAL]


def test_control_connection_is_distinct_and_expires():
    from crosswalk_monitor import CONTROL_LINK
    m = Monitor()
    m.feed('/crosswalk/link', '{"online":true}', 1)
    assert '미수신' in m.diagnostics(1)[0][0]
    m.feed(CONTROL_LINK, '{"stamp_ns":50,"online":false}', 1)
    assert m.diagnostics(1)[0] == ('관제 MQTT 끊김', 'alert')
    m.feed(CONTROL_LINK, '{"stamp_ns":52,"online":true}', 2)
    assert m.diagnostics(2)[0] == ('관제 MQTT 연결', 'ok')
    assert '지연' in m.diagnostics(5.2)[0][0]
    m.feed(CONTROL_LINK, '{"online":"false"}', 6)
    assert '오류' in m.diagnostics(6)[0][0]


def test_congestion_timer_does_not_spam_history_or_replay_stale_progress():
    m = Monitor()
    data = dict(active=True, session_id='s', stage='CROSS', directive='HOLD',
                block_reason='CROSSING_BLOCKED', stop_id='', link_hold=True)
    for now in (3, 4):
        m.feed(PROGRESS, json.dumps(dict(data, blocked_sec=now)), now)
    assert len(m.events) == 1
    line, tone = m.diagnostics(4)[1]
    assert '4.0 / 30초' in line and '통신' in line and tone == 'warn'
    data.update(blocked_sec=31.5, stop_id='stop-17')
    m.feed(PROGRESS, json.dumps(data), 5)
    line, tone = m.diagnostics(5)[1]
    assert '31.5 / 30초' in line and 'stop-17' in line and tone == 'alert'
    assert 'stop-17' in m.events[0][2]
    assert '지연' in m.diagnostics(7)[1][0]
    progress(m, 'ENTRY', 9, session='s2')
    assert 'stop-17' not in m.diagnostics(9)[1][0]


def test_pause_comparison_is_scoped_to_fresh_ros_and_broker_state():
    from crosswalk_monitor import STATUS, MQTT_STATUS
    m = Monitor()
    paused = dict(operation_state='PAUSED', congestion_stop_id='stop-17',
                  crosswalk={'entry_id': 'A-2', 'phase': 'CROSSING'})
    m.feed(STATUS, json.dumps(paused), 1)
    assert 'MQTT 미수신' in m.diagnostics(1)[2][0]
    m.feed(MQTT_STATUS, json.dumps(dict(paused, congestion_stop_id='other')), 1)
    line, tone = m.diagnostics(1)[2]
    assert '불일치' in line and 'other' in line and 'stop-17' in line and tone == 'alert'
    m.feed(MQTT_STATUS, json.dumps(paused), 2)
    assert '일치' in m.diagnostics(2)[2][0] and 'PAUSED' in m.diagnostics(2)[2][0]
    m.feed(MQTT_STATUS, json.dumps(dict(paused, crosswalk={'phase': 'COMPLETED'})), 3)
    assert '불일치' in m.diagnostics(3)[2][0]
    assert 'ROS 지연' in m.diagnostics(4.1)[2][0]


def test_decision_mode_changes_while_approaching_or_waiting_only():
    from crosswalk_monitor import command
    m = Monitor()
    p = dict(active=True, session_id='s', robot_id='LKR-T2-001', decision_mode='MANUAL',
             mode_seq=17, manual_go_enabled=True, selected_entry_id='w')
    for stage in ('ENTRY', 'TURN', 'PERMIT', 'CROSS', 'EXIT_DONE', 'DONE'):
        m.feed(PROGRESS, json.dumps(dict(p, stage=stage)), 1)
        assert not command(m, 'GO', 1)
        assert not command(m, 'MANUAL', 1)
        assert not command(m, 'AUTO', 3)
        if stage in ('ENTRY', 'TURN', 'PERMIT'):
            assert command(m, 'AUTO', 1)['cycle_id'] == 'rqt:mode:AUTO'
        else:
            assert command(m, 'AUTO', 1) is None


def test_unverified_or_expired_manual_cycle_does_not_grant():
    from crosswalk_monitor import command
    m = Monitor()
    p = dict(active=True, session_id='s', robot_id='LKR-T2-001', decision_mode='MANUAL',
             mode_seq=17, manual_go_enabled=True, selected_entry_id='w', stage='PERMIT',
             manual_cycle_id='token')
    for changes in (dict(mode_seq=True), dict(mode_seq=0), dict(manual_cycle_id=None),
                    dict(active=False), dict(manual_go_enabled=False), dict(decision_mode='AUTO')):
        m.feed(PROGRESS, json.dumps(dict(p, **changes)), 1)
        assert not command(m, 'GO', 1)


def test_idle_mode_selection_is_not_a_live_switch():
    from crosswalk_monitor import command, mode_idle, STATUS
    m = Monitor()
    assert mode_idle(m, 1)
    assert command(m, 'MANUAL', 1) is None
    for stage in ('ENTRY', 'TURN', 'PERMIT', 'CROSS', 'EXIT_DONE'):
        progress(m, stage, 2)
        assert not mode_idle(m, 2)
    assert not mode_idle(m, 4)
    m.feed(STATUS, json.dumps(dict(robot_id='LKR-T2-001', operation_state='IDLE')), 4)
    assert mode_idle(m, 4)
    assert command(m, 'MANUAL', 4) is None
    assert not mode_idle(m, 8)


def test_or_mode_requires_distinct_ack_and_scoped_grant():
    from crosswalk_monitor import command, reported_mode
    m = Monitor()
    p = dict(active=True, stage='PERMIT', session_id='or1', robot_id='LKR-T2-001',
             selected_entry_id='A-2', manual_go_enabled=True, decision_mode='AUTO', mode_seq=0)
    m.feed(PROGRESS, json.dumps(p), 1)
    assert command(m, 'OR', 1) == dict(kind='SIGNAL', state='UNKNOWN',
                                       session_id='or1', cycle_id='rqt:mode:OR')
    assert not command(m, 'GO', 1)
    p.update(decision_mode='OR', mode_seq=17)
    m.feed(PROGRESS, json.dumps(p), 1)
    assert reported_mode(p) == 'OR'
    assert not command(m, 'GO', 1)
    assert not command(m, 'OR', 1)
    p['manual_cycle_id'] = 'or-17'
    m.feed(PROGRESS, json.dumps(p), 1)
    assert command(m, 'GO', 1)['cycle_id'] == 'or-17'
    assert not command(m, 'GO', 3)
    assert command(m, 'AUTO', 1)['cycle_id'] == 'rqt:mode:AUTO'
    assert command(m, 'MANUAL', 1)['cycle_id'] == 'rqt:mode:MANUAL'
    m.feed(PROGRESS, json.dumps(dict(p, stage='CROSS')), 1)
    assert not command(m, 'GO', 1)
    assert not command(m, 'AUTO', 1)
    assert command(m, 'STOP', 1)['kind'] == 'STOP'


def test_show_only_reported_grant_source_in_progress_history():
    from crosswalk_monitor import describe
    p = dict(active=True, stage='CROSS', directive='MOVE')
    assert 'AI 허가' in describe(PROGRESS, dict(p, crossing_verdict_source='real'))
    assert '수동 허가' in describe(PROGRESS, dict(p, crossing_verdict_source='manual'))
    assert '허가' not in describe(PROGRESS, p)


def test_side_comparison_is_local_and_keeps_other_ai_flags():
    from crosswalk_monitor import side_comparison
    ai = dict(lateral_blocked=True, front_vehicle_blocked=True, crowd_blocked=False,
              glass_blocked=False, stop_requested=True, verdict='불충족')
    original = ai.copy()
    off = side_comparison(ai, False)
    on = side_comparison(ai, True)
    assert off.startswith('측면 감지')
    assert on.startswith('AI 판정 무시 중 · 측면 감지')
    assert '측면 미감지' in side_comparison(dict(ai, lateral_blocked=False), False)
    assert '측면 미확인' in side_comparison(dict(ai, lateral_blocked=None), False)
    for text in (off, on):
        assert '전방 차량' in text and '정지 요청' in text and '불충족' in text
        assert '혼잡' not in text
    assert ai == original
    assert '미확인' in side_comparison({}, False)
    assert '미확인' in side_comparison(dict(ai, glass_blocked='false'), True)


def test_curb_retry_only_during_explicit_hold_with_new_token():
    from crosswalk_monitor import command
    m = Monitor()
    p = dict(active=True, session_id='curb', robot_id='LKR-T2-001', stage='CROSS',
             directive='HOLD', decision_mode='OR', mode_seq=12, manual_cycle_id='new',
             manual_go_enabled=True, selected_entry_id='A-2', curb_regrant=True)
    def select(**changes):
        m.feed(PROGRESS, json.dumps(dict(p, **changes)), 1)
        return command(m, 'GO', 1)
    assert select() == dict(session_id='curb', kind='GO', cycle_id='new')
    assert select(decision_mode='MANUAL')['kind'] == 'GO'
    assert select(rqt_stop_id='rqt:1')['kind'] == 'RESUME'
    assert not select(rqt_stop_id='external')
    assert not select(curb_regrant=1)
    assert not select(directive='MOVE')
    assert not select(decision_mode='AUTO')
    assert not select(manual_cycle_id='')
    assert not select(stop_id='safety')


def test_header_only_reports_relevant_current_stop_or_navigation():
    from crosswalk_monitor import STATUS, header_reason
    m = Monitor()
    p = dict(session_id='active', active=True, stage='ENTRY', task_id='a', nav_phase='PLAN_FAILED')
    m.feed(STATUS, json.dumps(dict(operation_state='WORKING', task_id='a')), 1)
    def reason(**changes):
        m.feed(PROGRESS, json.dumps(dict(p, **changes)), 1)
        return header_reason(m, 1)
    assert '경로 생성 실패' in reason()
    assert '경로 생성 후' in reason(nav_phase='FOLLOW_FAILED')
    assert reason(hold_cause='보행자 감지') == '보행자 감지'
    m.feed('/navigation/speed_policy_state', '{"safety_stop":true,"safety_stop_reason":"normal_route_proof_pending"}', 1)
    assert reason(hold_cause='측면 교통 차단') == '측면 교통 차단'
    assert '측면' not in reason(hold_cause='측면 교통 차단', task_id='old')
    m.feed('/navigation/speed_policy_state', '{"safety_stop":false}', 1)
    assert '새 횡단 허가 필요' in reason(stage='CROSS', reason='Waiting for fresh grant after curb stop')
    assert '실패' not in reason(task_id='old')
    assert '실패' not in header_reason(m, 3)
    m.feed(STATUS, '{"operation_state":"IDLE"}', 1)
    assert '실패' not in reason()
    m.feed('/navigation/speed_policy_state', '{"safety_stop":true,"safety_stop_reason":"person_proximity"}', 1)
    assert '보행자' in reason()


def test_lateral_warning_uses_real_matching_ai_for_current_wait_point():
    from crosswalk_monitor import header_reason
    m = Monitor()
    m.feed(PROGRESS, json.dumps(dict(stage='ENTRY', session_id='s', target_id='A', active=True)), 1)
    m.feed(PROGRESS, json.dumps(dict(stage='PERMIT', session_id='s', active=True, signal='PRESENT',
                                     directive='HOLD', phase='WAITING')), 1)
    verdict = dict(verdict='불충족', mode='signalized', crosswalk_phase='WAITING', lateral_blocked=True)
    m.feed(VERDICT, json.dumps(dict(verdict, crosswalk_entry_id='B')), 1)
    assert not header_reason(m, 1)
    m.feed(VERDICT, json.dumps(dict(verdict, crosswalk_entry_id='A')), 1)
    assert '측면 교통' in header_reason(m, 1)
    assert not header_reason(m, 3)


def test_heartbeat_reports_are_independent_of_network_connectivity():
    from crosswalk_monitor import describe
    assert describe('/crosswalk/link', {'online': False}) == '하트비트 미수신'
    assert describe('/crosswalk/link', {'online': True}) == '하트비트 수신'
    assert describe('/crosswalk/link', {}) == '하트비트 미확인'


def test_cruise_and_signed_odom_use_independent_freshness():
    from crosswalk_monitor import SAFETY, header_speeds
    m = Monitor()
    assert header_speeds(m, None, 1) == ('—', '—')
    m.feed(SAFETY, '{"cruise_target_mps":0.833,"crosswalk_speed_active":false}', 1)
    assert header_speeds(m, (1, -0.5), 1) == ('0.833 m/s · 3.00 km/h', '-0.500 m/s · -1.80 km/h')
    assert header_speeds(m, (1, 0), 1)[1] == '0.000 m/s · 0.00 km/h'
    assert header_speeds(m, (1, 0.5), 1.6) == ('0.833 m/s · 3.00 km/h', '—')
    assert header_speeds(m, (2.7, 1), 2.7) == ('—', '1.000 m/s · 3.60 km/h')
    for bad in (True, None, '1.2', float('nan'), float('inf')):
        m.feed(SAFETY, json.dumps(dict(cruise_target_mps=bad)), 3)
        assert header_speeds(m, (3, bad), 3) == ('—', '—')


def test_route_proof_does_not_hide_curb_retry():
    from crosswalk_monitor import SAFETY, header_reason
    m = Monitor()
    cause = '측면 위험 해소 · 새 횡단 허가 필요'
    m.feed(PROGRESS, json.dumps(dict(stage='CROSS', session_id='s', active=True,
                                    directive='HOLD', hold_cause=cause, curb_regrant=True)), 1)
    for why in ('normal_route_proof_pending', 'PATH_PROOF_PENDING'):
        m.feed(SAFETY, json.dumps(dict(safety_stop=True, safety_stop_reason=why)), 1)
        assert header_reason(m, 1) == cause


def test_configured_cruise_is_independent_of_applied_ramp_and_speed_cap():
    from crosswalk_monitor import SAFETY, configured_cruise, header_speeds
    m = Monitor()
    params = (1, (0.833, 1.389))
    def check(active, now=1, values=params):
        m.feed(SAFETY, json.dumps(dict(crosswalk_speed_active=active, cruise_target_mps=0.4,
                                        target_mps=1.48)), now)
        return configured_cruise(m, values, now)
    assert check(False) == '0.833 m/s · 3.00 km/h'
    assert check(True) == '1.389 m/s · 5.00 km/h'
    assert header_speeds(m, None, 1)[0] == '0.400 m/s · 1.44 km/h'
    assert check(1) == check(None) == '—'
    assert check(True, values=None) == '—'
    assert check(True, values=(1, (1.0, None))) == '—'
    assert configured_cruise(m, params, 2.6) == '—'
    assert check(False, now=4.1) == '—'


def test_accepted_manual_grant_is_only_displayed_during_fresh_move():
    from crosswalk_monitor import manual_applied, command
    m = Monitor()
    p = dict(active=True, session_id='s', robot_id='LKR-T2-001', stage='CROSS',
             directive='MOVE', crossing_verdict_source='manual', curb_regrant=True,
             decision_mode='OR', mode_seq=17, manual_cycle_id='cycle', manual_go_enabled=True,
             selected_entry_id='A-2')
    m.feed(PROGRESS, json.dumps(p), 1)
    assert manual_applied(m, 1)
    assert not command(m, 'GO', 1)
    assert not manual_applied(m, 3)
    for change in (dict(directive='HOLD'), dict(crossing_verdict_source='real'),
                   dict(stage='EXIT_DONE'), dict(active=False)):
        m.feed(PROGRESS, json.dumps(dict(p, **change)), 1)
        assert not manual_applied(m, 1)


def test_curb_hold_separates_live_detection_from_pending_clearance():
    from crosswalk_monitor import curb_status, STATUS
    m = Monitor()
    p = dict(stage='CROSS', phase='WAITING', session_id='s', task_id='active', active=True,
             signal='PRESENT', directive='HOLD', reason='Waiting for curb traffic clearance')
    m.feed(STATUS, json.dumps(dict(operation_state='WORKING', task_id='active')), 1)
    m.feed('/crosswalk/status', json.dumps(dict(session_id='s', entry_id='A')), 1)
    v = dict(mode='signalized', crosswalk_phase='WAITING', crosswalk_entry_id='A',
             lateral_blocked=True, lidar_available=True, verdict='불충족')
    def status():
        m.feed(PROGRESS, json.dumps(p), 1)
        m.feed(VERDICT, json.dumps(v), 1)
        return curb_status(m, 1)
    assert status()[0] == '측면 위험 감지'
    v.update(lateral_blocked=False, verdict='판정 불가')
    assert status()[0] == '정지 유지'
    v.update(lidar_available=False)
    assert '라이다' in status()[1]
    v.update(crosswalk_entry_id='other')
    assert status()[0] == '판정 확인 중'
    v.update(crosswalk_entry_id='A', lidar_available=True)
    p.update(curb_regrant=True, reason='Waiting for fresh grant after curb stop', decision_mode='MANUAL')
    assert status()[0] == '재허가 대기'
    assert '수동' in status()[1]
    assert curb_status(m, 3) is None
    p.update(task_id='other')
    assert status() is None
    p.update(task_id='active', directive='MOVE')
    assert status() is None


def test_guard_report_is_scoped_and_never_confuses_missing_with_off():
    from crosswalk_monitor import guard_report, STATUS
    m = Monitor()
    p = dict(session_id='current', task_id='a', stage='CROSS', active=True, robot_id='LKR-T2-001')
    m.feed(STATUS, json.dumps(dict(operation_state='WORKING', task_id='a')), 1)
    def report(**updates):
        m.feed(PROGRESS, json.dumps(dict(p, **updates)), 1)
        return guard_report(m, 1)
    assert report() is None
    assert report(lateral_ignore=True) is True
    assert report(lateral_ignore=False) is False
    assert report(lateral_ignore=1) is None
    assert report(lateral_ignore=True, task_id='b') is None
    assert report(lateral_ignore=True, robot_id='foreign') is None
    assert report(lateral_ignore=True) is True
    assert guard_report(m, 3) is None
    assert report(lateral_ignore=True, active=False) is None


def test_governor_readout_uses_real_flags_not_proximity_or_lidar_hold():
    from crosswalk_monitor import policy_readout
    assert policy_readout({}) == '사람 정지 — · 장애물 정책 —'
    assert policy_readout(dict(policies={'person_proximity': True, 'obstacle': False},
                               lidar_hold_active=True)) == '사람 정지 ON · 장애물 정책 OFF'
    assert policy_readout(dict(policies=None)) == policy_readout({})


def test_lateral_ignore_command_is_scoped_and_heartbeat_messages_render():
    from crosswalk_monitor import command, describe
    m = Monitor()
    d = dict(active=True, session_id='s', robot_id='LKR-T2-001', stage='PERMIT',
             manual_go_enabled=False)
    def select(kind='LATERAL_ON', now=1):
        m.feed(PROGRESS, json.dumps(d), 1)
        return command(m, kind, now)
    assert not select()  # mock_test disabled
    d['manual_go_enabled'] = True
    assert select() == dict(session_id='s', kind='SIGNAL', state='UNKNOWN',
                            cycle_id='rqt:lateral:on')
    assert select('LATERAL_OFF')['cycle_id'] == 'rqt:lateral:off'
    assert not select(now=3)  # stale progress
    d['stage'] = 'EXIT_DONE'
    assert not select()  # ignore is meaningless after the exit
    d['stage'] = 'CROSS'
    assert select()['cycle_id'] == 'rqt:lateral:on'
    d['robot_id'] = 'another'
    assert not select()
    on = dict(kind='SIGNAL', state='UNKNOWN', cycle_id='rqt:lateral:on')
    assert describe('/crosswalk/ai_input', on) == '측면 무시 ON 요청'
    assert describe('/crosswalk/ai_input', dict(on, cycle_id='rqt:lateral:off')) == '측면 무시 OFF 요청'


def test_preview_is_not_displayed_as_a_live_departure_grant():
    from crosswalk_monitor import header_reason, STATUS
    m = Monitor()
    m.feed(STATUS, json.dumps(dict(task_id='t', operation_state='WORKING')), 3)
    p = dict(stage='PERMIT', task_id='t', active=True, directive='HOLD', session_id='s',
             reason='Waiting for /crosswalk_ai/verdict', stamp_ns=3)
    m.feed(PROGRESS, json.dumps(p), 3)
    m.feed(VERDICT, json.dumps(dict(source='rqt_preview', simulated=True, verdict='충족')), 3)
    assert header_reason(m, 3) == '가상 충족 수신 · 실제 AI 승인 대기'
    p.update(stamp_ns=4, hold_cause='사람 근접 · 안전 정지')
    m.feed(PROGRESS, json.dumps(p), 4)
    assert header_reason(m, 4) == '사람 근접 · 안전 정지'
