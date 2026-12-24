"""Read-only projection of the Outdoor crossing topics. All ages use local receipt time."""
import json
import math
from collections import deque
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))

STAGES = (
    ('ENTRY', '대기점 이동', 'MoveToWaitPoint'),
    ('TURN', '방향 정렬', 'FaceCrosswalk'),
    ('PERMIT', 'AI 신호 대기', 'WaitForSignal'),
    ('CROSS', '반대편 이동', 'MoveToExit'),
    ('EXIT_DONE', '횡단 완료', 'ConfirmExit'),
)
STAGE_KEYS = [key for key, _, _ in STAGES]
NAMES = {key: label for key, label, _ in STAGES}
NAMES.update(DONE='횡단 완료', INVALID='계획 오류', FAILED='실패', RECOVERY_HOLD='복구 대기')
ACTIONS = {'MOVE': '이동', 'TURN': '회전', 'HOLD': '대기', 'FAIL': '실패', 'COMPLETE': '완료'}
TARGET = '/crosswalk/target'
TRIAL = '/robot/trial_event'
CROSSWALK_VIEW = 'crosswalk'
MQTT_STATUS = '/crosswalk/mqtt/status'
MQTT_TRIAL = '/crosswalk/mqtt/trial_event'
CONTROL_LINK = '/crosswalk/control_link'
TRIAL_TOPICS = (TRIAL, MQTT_TRIAL)
TOPICS = {
    MQTT_STATUS: 'MQTT · 로봇 상태',
    MQTT_TRIAL: 'MQTT 시험 이벤트',
    '/robot/status_enriched': '관제 · 로봇 상태',
    TARGET: '로봇 내부 · 마지막 횡단 목표',
    TRIAL: 'ROS 시험 이벤트',
    '/robot/response': '관제 · 작업 응답',
    '/robot/event': '관제 · 이벤트',
    '/crosswalk/progress': 'BT · 진행 상태',
    '/crosswalk/directive': 'BT · 동작 지시',
    '/crosswalk/request': 'BT · 이동 결과',
    '/crosswalk_ai/verdict': 'AI · 횡단 판정',
    '/crosswalk_ai/lateral_traffic': 'AI · 측면 추적 상세',
    '/crosswalk/ai_input': 'AI · 명령 수신',
    '/crosswalk/ai_request': 'AI · 요청',
    '/crosswalk/status': '횡단 상태',
    '/crosswalk/status_ack': '로봇 내부 · 완료 확인',
    '/navigation/speed_policy_state': '주행 · 안전 정지',
    '/robot/safety/estop': '주행 · 비상정지',
    '/crosswalk/link': 'AI MQTT',
    '/crosswalk/operator_transport': '횡단 MQTT 구독',
    CONTROL_LINK: '관제 MQTT',
}
PROGRESS = '/crosswalk/progress'
VERDICT = '/crosswalk_ai/verdict'
STATUS = '/robot/status_enriched'
SAFETY = '/navigation/speed_policy_state'
EVENTS = {'WAIT_AREAS_FULL': '대기점 모두 사용 불가', 'PASSAGE_BLOCKED': '통행 불가',
          'TIMEOUT_RISK': '신호 시간 부족', 'PROTECTIVE_STOP': '보호 정지',
          'CROSSING_BLOCKED': '횡단 중 경로 막힘'}


def describe(topic, data):
    if topic == '/crosswalk/link':
        online = data.get('online')
        return '하트비트 수신' if online is True else '하트비트 미수신' if online is False else '하트비트 미확인'
    if topic == '/crosswalk/operator_transport':
        return '구독 연결' if data.get('online') is True else '구독 미확인'
    if topic == CONTROL_LINK:
        online = data.get('online')
        return ('연결' if online else '끊김') if isinstance(online, bool) else '형식 오류'
    if topic == PROGRESS:
        if not data.get('active'):
            return '세션 종료'
        stage = data.get('stage', '')
        summary = f"{NAMES.get(stage, stage)}  ·  {data.get('directive', '')}  {data.get('target_id') or ''}"
        source = grant_source(data)
        if source:
            summary += ' · ' + source
        reason = str(data.get('block_reason') or '')
        return ' · '.join(str(v) for v in (summary, EVENTS.get(reason, reason), data.get('stop_id'),
                                           '통신 보류' if data.get('link_hold') else '') if v)
    if topic == VERDICT:
        return f"{data.get('verdict', '판정 없음')}  ·  {data.get('lamp') or '—'}" + (
            '  ·  정지 요청' if data.get('stop_requested') else '')
    if topic in (STATUS, MQTT_STATUS):
        cross = data.get('crosswalk') or {}
        phase = cross.get('phase') if isinstance(cross, dict) else None
        return '  ·  '.join(str(x) for x in (data.get('operation_state'), data.get('mobility_state'),
                                              phase, data.get('congestion_stop_id')) if x)
    if topic == SAFETY:
        return ('정지  ·  ' + str(data.get('safety_stop_reason') or '안전 정지')
                if data.get('safety_stop') else '안전 정지 없음')
    if topic == '/crosswalk/ai_input':
        cycle = str(data.get('cycle_id', ''))
        if data.get('kind') == 'SIGNAL' and cycle.startswith('rqt:lateral:'):
            return '측면 무시 ' + ('ON' if cycle.endswith(':on') else 'OFF') + ' 요청'
        if data.get('kind') == 'SIGNAL' and cycle.startswith('rqt:mode:'):
            return '판단 모드 요청 · ' + cycle.split(':')[-1]
        if data.get('kind') == 'SIGNAL' and cycle.startswith('rqt:revoke:'):
            return '수동 허가 철회 요청'
        return '  ·  '.join(str(data[k]) for k in ('kind', 'state', 'stop_id') if data.get(k))
    if topic == TARGET:
        return f"그룹 {data.get('group_id', '—')}  ·  {data.get('signal', '—')}"
    if topic == '/robot/event' or topic in TRIAL_TOPICS:
        key = str(data.get('event_type') or data.get('type') or '이벤트')
        if topic in TRIAL_TOPICS and key in EVENTS:
            return f'{EVENTS[key]}  ·  {key}'
        return EVENTS.get(key, key)
    if topic == '/robot/response':
        return f"{data.get('step_id') or data.get('response_type') or ''}  {data.get('status', '')}"
    if topic == '/robot/safety/estop':
        return '비상정지' if data.get('active') else '비상정지 없음'
    if topic == '/crosswalk/status_ack':
        return '완료 상태 발행 확인'
    return ''


class Monitor:
    def __init__(self):
        self.samples = {}
        self.received_at = {}
        self.events = deque(maxlen=150)
        self.previous = {}
        self.session = None
        self.retired = deque(maxlen=32)
        self.stop_id = None
        self.wait_id = None
        self.progress = {}
        self.completed = set()
        self.serial = 0
        self.verdict_received = None
        self.verdict_valid = False

    def verdict_stream(self, publishers, now):
        age = None if self.verdict_received is None else now - self.verdict_received
        detail = f'발행자 {publishers}개 · ' + ('수신 이력 없음' if age is None else f'{age:.1f}초 전')
        if age is not None and age <= 1.5:
            return ('수신 중' if self.verdict_valid else '형식 오류'), detail
        if not publishers:
            return '발행자 없음', detail
        return ('메시지 대기' if age is None else '수신 지연'), detail

    def feed(self, topic, raw, now):
        if topic in (MQTT_STATUS, MQTT_TRIAL):
            self.received_at[topic] = datetime.now(KST).strftime('%H:%M:%S')
        if topic == VERDICT:
            self.verdict_received = now
            self.verdict_valid = False
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or any(
                key in data and not isinstance(data[key], (str, type(None)))
                for key in ('stage', 'directive', 'verdict', 'session_id')
            ):
                raise ValueError()
        except (ValueError, RecursionError, TypeError):
            self.samples[topic] = (now, raw, {})
            self.previous.pop(topic, None)
            return
        if topic == VERDICT:
            self.verdict_valid = data.get('verdict') in ('충족', '불충족', '판정 불가')
        if topic == PROGRESS and not self._progress(data):
            return
        if topic == '/crosswalk/ai_input' and data.get('session_id') == self.session:
            stop_id = data.get('stop_id')
            if data.get('kind') == 'STOP' and stop_id:
                self.stop_id = stop_id
            elif data.get('kind') == 'RESUME' and stop_id == self.stop_id:
                self.stop_id = None
        self.samples[topic] = (now, raw, data)
        message = describe(topic, data)
        if not message or (topic not in (TARGET, *TRIAL_TOPICS) and self.previous.get(topic) == message):
            return
        self.previous[topic] = message
        self.serial += 1
        self.events.appendleft((datetime.now(KST).strftime('%H:%M:%S'), topic, message, raw))

    def _progress(self, data):
        session = data.get('session_id')
        if not isinstance(session, str) or not session:
            return False
        if session != self.session:
            if data.get('active') is not True or session in self.retired:
                return False
            if self.session:
                self.retired.append(self.session)
            self.session = session
            self.wait_id = self.stop_id = None
            self.samples.pop(VERDICT, None)
            self.completed.clear()
            self.progress = {}
            self.previous.pop(PROGRESS, None)
        stamp = data.get('stamp_ns')
        old = self.progress.get('stamp_ns')
        if isinstance(stamp, int) and isinstance(old, int) and stamp < old:
            return False
        stage = data.get('stage')
        if stage in ('ENTRY', 'TURN') and data.get('target_id'):
            self.wait_id = data['target_id']
        if not data.get('active') or stage == 'DONE':
            self.stop_id = None
        visited = data.get('visited_stages')
        visited = visited if isinstance(visited, list) else []
        if stage == 'DONE' and data.get('directive') == 'COMPLETE':
            self.completed.update(key for key, _, _ in STAGES)
        elif stage in STAGE_KEYS and data.get('active') is True:
            index = STAGE_KEYS.index(stage)
            self.completed.difference_update(STAGE_KEYS[index:])
            for key in STAGE_KEYS[:index]:
                if key in visited or self.progress.get('stage') == key:
                    self.completed.add(key)
        self.progress = data
        return True

    def sample(self, topic):
        if topic != CROSSWALK_VIEW:
            return self.samples.get(topic)
        sample = self.samples.get(MQTT_STATUS)
        if not sample:
            return None
        stamp, _, status = sample
        fields = ('map_id', 'crosswalk', 'operation_state', 'congestion_stop_id', 'crosswalk_recovery_required')
        view = {key: status[key] for key in fields if key in status}
        return stamp, json.dumps(view, ensure_ascii=False), view

    def recent(self, topic, now, age=2):
        sample = self.samples.get(topic)
        if sample and now - sample[0] <= age:
            return sample[2]
        return {}

    def diagnostics(self, now):
        def missing(topic, age=3):
            if topic not in self.samples:
                return '미수신'
            if now - self.samples[topic][0] > age:
                return '지연'
            if not self.samples[topic][2]:
                return '형식 오류'
            return ''

        link = missing(CONTROL_LINK) or describe(CONTROL_LINK, self.samples[CONTROL_LINK][2])
        network = '관제 MQTT ' + link, {'연결': 'ok', '끊김': 'alert'}.get(link, 'warn')
        p = self.recent(PROGRESS, now, 1.5)
        reason = str(p.get('block_reason') or '')
        seconds = p.get('blocked_sec')
        stop = p.get('stop_id')
        if not p or not p.get('active'):
            blocked = 'BT ' + (missing(PROGRESS, 1.5) or '세션 종료'), 'muted'
        elif type(seconds) not in (int, float) or not 0 <= seconds < float('inf'):
            blocked = '혼잡 시간 미확인', 'warn'
        else:
            # 대기점 접근(카운트 영역) 15초 데드라인 카운트다운. 영역 밖이면 필드가 null.
            approach = ''
            elapsed = p.get('approach_elapsed_sec')
            if p.get('stage') == 'ENTRY' and type(elapsed) in (int, float):
                total = p.get('approach_timeout_sec')
                if type(total) not in (int, float) or total <= 0:
                    total = 15.0
                approach = f'대기점 접근 {max(0.0, total - elapsed):.1f}초 남음'
            parts = (approach, f'혼잡 {seconds:.1f} / 30초', stop,
                     '통신 보류' if p.get('link_hold') else '', EVENTS.get(reason, reason))
            tone = 'alert' if stop or seconds >= 30 else 'warn' if reason or p.get('link_hold') else 'muted'
            blocked = ' · '.join(str(v) for v in parts if v), tone

        def status(topic):
            data = self.recent(topic, now, 3)
            state = data.get('operation_state')
            if not isinstance(state, str) or not state:
                return missing(topic) or '상태 미확인', None
            value = f"{state} {data.get('congestion_stop_id') or ''}".strip()
            return value, {key: data.get(key) for key in ('crosswalk', 'robot_id', 'map_id', 'task_id')}

        ros, source = status(STATUS)
        mqtt, echo = status(MQTT_STATUS)
        text = f'ROS {ros}  /  MQTT {mqtt}'
        if source is None or echo is None:
            comparison = text, 'warn'
        elif ros != mqtt:
            comparison = '불일치 · ' + text, 'alert'
        elif source != echo:
            changed = ', '.join(key for key in source if source[key] != echo[key])
            comparison = f'ROS·MQTT 불일치 · {changed} · {mqtt}', 'alert'
        else:
            comparison = 'ROS·MQTT 일치 · ' + mqtt, 'warn' if mqtt.startswith('PAUSED') else 'ok'
        return network, blocked, comparison

    def verdict_context(self, now):
        report = self.recent(VERDICT, now, 1.5)
        if not report:
            return ''
        if self.phase(now) not in ('PERMIT', 'CROSS'):
            return '현재 횡단 대기·이동 구간 밖'
        status = self.recent('/crosswalk/status', now)
        wait = self.wait_id
        if status.get('session_id') == self.session:
            wait = status.get('entry_id') or wait
        if not wait or report.get('crosswalk_entry_id') != wait:
            return '대기점 불일치 또는 미확인'
        expected = 'signalized' if self.progress.get('signal') == 'PRESENT' else 'unsignalized'
        if report.get('mode') != expected:
            return '신호등 유형 불일치'
        if report.get('crosswalk_phase') != (self.progress.get('phase') or 'WAITING'):
            return '횡단 단계 불일치'
        return ''

    def phase(self, now):
        d = self.progress
        if not d:
            return 'IDLE'
        if d.get('stage') == 'DONE' and d.get('directive') == 'COMPLETE':
            return 'DONE'
        if not d.get('active'):
            return 'INACTIVE'
        if not self.recent(PROGRESS, now, 1.5):
            return 'STALE'
        return d.get('stage', 'IDLE')


def mode_idle(monitor, now):
    phase = monitor.phase(now)
    if phase in ('IDLE', 'INACTIVE', 'DONE'):
        return True
    state = monitor.recent(STATUS, now, 3)
    return (phase in ('STALE', 'FAILED', 'INVALID') and state.get('robot_id') == 'LKR-T2-001'
            and state.get('operation_state') == 'IDLE' and not state.get('task_id'))


REASONS = {
    'Crossing sensor update pending': '센서 갱신 후 같은 출구로 재계획',
    'Waiting for matching open crosswalk mask': '횡단구역 개방 확인 중',
    'Waiting for navigation failure evidence': 'Nav2 중단 원인 확인 중',
    'Unclassified navigation failure': '주행 실패 원인 미확인 · 복구 대기',
    'Navigation recovery required on roadway': '횡단 단계 중단 · 위치와 경로 확인 필요',
    'Waiting for /crosswalk_ai/verdict': 'AI 횡단 판정 수신 대기',
    'Waiting for curb traffic clearance': '진입 전 측면 위험 · 정차 및 안전 확인 대기',
    'Waiting for fresh grant after curb stop': '위험 해소 · 새 횡단 허가 필요',
    'Waiting for manual crossing grant': '수동 시험 · 횡단 허가를 기다리고 있습니다.',
    'Waiting for AI or manual crossing grant': 'AI 또는 수동 · 허가 OFF여도 AI 충족 시 출발 가능',
    'Manual crossing blocked by safety veto': '불충족 또는 안전 정지로 출발 보류',
    'Crossing verdict requires HOLD': '횡단 중 AI 정지 요청 또는 판정에 따라 정지',
    'Waiting for fresh crossing verdict': '현재 대기점의 새 AI 판정을 기다리고 있습니다.',
    'Reached wait landmark': '대기점 도착',
    'Face wait landmark heading': '랜드마크에 저장된 방향으로 회전 중',
    'Approach selected wait candidate': '선택한 대기점으로 이동 중',
    'Stopped before next wait candidate': '다음 순위 대기점으로 전환 중',
    'Traverse approved crossing': '횡단 허가 확인 · 반대편으로 이동 중',
    'Awaiting completion status acknowledgement': '로봇의 완료 상태 발행 확인 대기',
    'Exit and published completion confirmed': '반대편 도착 및 완료 상태 발행 확인',
    'No accessible crosswalk wait candidate': '진입 가능한 대기점 없음',
    'Insufficient remaining walk time': '보행신호 잔여 시간 부족',
    'Active protective stop': '보호 정지 중',
}

NAV_PHASES = {'PLANNING': '경로 생성 중', 'PLAN_FAILED': '경로 생성 실패',
              'FOLLOWING': '경로 추종 중', 'FOLLOW_FAILED': '경로 생성 후 제어기 추종 실패'}


def speed(value):
    if type(value) not in (float, int):
        return '—'
    try:
        if not math.isfinite(value * 3.6):
            return '—'
    except OverflowError:
        return '—'
    return f'{value:.3f} m/s · {value * 3.6:.2f} km/h'


def configured_cruise(m, params, now):
    active = m.recent(SAFETY, now, 1.5).get('crosswalk_speed_active')
    if type(active) is not bool or params is None or now - params[0] > 3:
        return '—'
    normal, crossing = params[1]
    return speed(crossing if active else normal)


def manual_applied(m, now):
    p = m.recent(PROGRESS, now, 1.5)
    return (p.get('robot_id') == 'LKR-T2-001' and p.get('active') is True
            and p.get('stage') == 'CROSS' and p.get('directive') == 'MOVE'
            and p.get('crossing_verdict_source') == 'manual')


def header_speeds(m, odom, now):
    cruise = m.recent(SAFETY, now, 1.5).get('cruise_target_mps')
    measured = odom[1] if odom and now - odom[0] <= 0.5 else None
    return speed(cruise), speed(measured)


def curb_status(m, now):
    """Explain a curb HOLD without treating a single clear frame as permission."""
    p = m.recent(PROGRESS, now, 1.5)
    robot = m.recent(STATUS, now, 3)
    if (not p.get('active') or p.get('stage') != 'CROSS' or p.get('directive') != 'HOLD'
            or robot.get('operation_state') in ('IDLE', 'PAUSED') or p.get('stop_id')
            or p.get('rqt_stop_id') or (robot.get('task_id') and p.get('task_id') != robot['task_id'])
            or p.get('reason') not in ('Waiting for curb traffic clearance',
                                       'Waiting for fresh grant after curb stop')):
        return None
    v = m.recent(VERDICT, now, 1.5)
    if v.get('verdict') not in ('충족', '불충족', '판정 불가') or m.verdict_context(now):
        return '판정 확인 중', '현재 대기점 AI 수신 대기'
    if v.get('lateral_blocked') is True:
        return '측면 위험 감지', 'AI 측면 차단 · 정지 유지'
    if v.get('lidar_available') is not True:
        return '정지 유지', '라이다 수신 확인 필요'
    if v.get('lateral_blocked') is not False or v.get('verdict') == '불충족':
        return '판정 확인 중', 'AI 안전 확인 대기'
    if p['reason'] == 'Waiting for fresh grant after curb stop' and p.get('curb_regrant'):
        return '재허가 대기', ('새 수동 허가 필요' if p.get('decision_mode') == 'MANUAL'
                          else '새 AI 또는 수동 허가 필요')
    return '정지 유지', '측면 미감지 · 정차 및 안전 확인 중'


def guard_report(m, now):
    """Report only a current robot acknowledgement, including from another panel."""
    p = m.recent(PROGRESS, now, 1.5)
    robot = m.recent(STATUS, now, 3)
    if (p.get('active') is not True or p.get('robot_id') != 'LKR-T2-001'
            or not m.session or p.get('session_id') != m.session
            or robot.get('task_id') != p.get('task_id') or not robot.get('task_id')
            or robot.get('operation_state') == 'IDLE'):
        return None
    flag = p.get('lateral_ignore')
    return flag if type(flag) is bool else None


def policy_readout(safety):
    policies = safety.get('policies')
    def flag(name):
        value = policies.get(name) if isinstance(policies, dict) else None
        return 'ON' if value is True else 'OFF' if value is False else '—'
    return f"사람 정지 {flag('person_proximity')} · 장애물 정책 {flag('obstacle')}"


def header_reason(m, now):
    robot = m.recent(STATUS, now, 3)
    safety = m.recent(SAFETY, now)
    if m.recent('/robot/safety/estop', now).get('active'):
        return '비상정지'
    if safety.get('safety_stop'):
        why = str(safety.get('safety_stop_reason') or '')
        # A missing route is expected after the BT cancels a goal for a hazard.
        if why in ('normal_route_proof_pending', 'PATH_PROOF_PENDING', 'crosswalk_zone_unavailable'):
            progress = m.recent(PROGRESS, now, 1.5)
            if (progress.get('active') and progress.get('hold_cause')
                    and robot.get('operation_state') != 'IDLE'
                    and (not robot.get('task_id') or progress.get('task_id') == robot['task_id'])):
                return str(progress['hold_cause'])
            return '횡단구역 개방 확인 대기' if why == 'crosswalk_zone_unavailable' else '경로 안전 확인 대기'
        return '보행자 근접 정지' if 'person' in why else '안전 정지 · ' + (why or '사유 미확인')
    if robot.get('human_blocked'):
        return '보행자 감지'
    state = robot.get('operation_state')
    if state == 'IDLE':
        return '미션 대기'
    p = m.recent(PROGRESS, now, 1.5)
    if not p.get('active') or (robot.get('task_id') and p.get('task_id') != robot['task_id']):
        return '일시 정지' if state == 'PAUSED' else ''
    if p.get('hold_cause') and p['hold_cause'] != '실제 AI 횡단 승인 대기':
        return str(p['hold_cause'])
    if (p.get('stage') == 'PERMIT' and p.get('directive') == 'HOLD'
            and p.get('reason') in ('Waiting for /crosswalk_ai/verdict',
                                    'Waiting for onboard crossing approval')):
        frame = m.recent(VERDICT, now, 1.5)
        if (frame.get('simulated') or frame.get('source') == 'rqt_preview') and frame.get('verdict') == '충족':
            return '가상 충족 수신 · 실제 AI 승인 대기'
    if p.get('hold_cause'):
        return str(p['hold_cause'])
    if p.get('rqt_stop_id'):
        return '수동 정지'
    reason = str(p.get('reason') or '')
    if reason in ('Waiting for curb traffic clearance', 'Waiting for fresh grant after curb stop'):
        return REASONS[reason]
    verdict = m.recent(VERDICT, now, 1.5)
    if not m.verdict_context(now) and p.get('directive') == 'HOLD':
        if verdict.get('lateral_blocked') is True:
            return '측면 교통 위험 감지'
        if verdict.get('verdict') == '불충족':
            return 'AI 불충족 · ' + str(verdict.get('reason') or '허가 대기')
    block = str(p.get('block_reason') or '')
    if block:
        return EVENTS.get(block, block)
    if state == 'PAUSED':
        return '일시 정지'
    return NAV_PHASES.get(str(p.get('nav_phase')), REASONS.get(reason, reason))


AI_FLAGS = (('혼잡', 'crowd_blocked'), ('전방 차량', 'front_vehicle_blocked'), ('유리', 'glass_blocked'))


def side_comparison(verdict, ignore_side):
    """Summarize the live verdict next to the applied lateral-ignore state."""
    flags = (*AI_FLAGS, ('정지 요청', 'stop_requested'))
    others = [label for label, key in flags if verdict.get(key) is True]
    if verdict.get('verdict') == '불충족':
        others.append('AI 불충족')
    if any(type(verdict.get(key)) is not bool for _, key in flags):
        others.append('미확인 항목 있음')
    lateral = verdict.get('lateral_blocked')
    side = '감지' if lateral is True else '미감지' if lateral is False else '미확인'
    return ('AI 판정 무시 중 · 측면 ' + side if ignore_side else '측면 ' + side) + \
        '  │  실제 AI 경고  ' + (', '.join(others) or '표시 없음')


def grant_source(p):
    return {'manual': '수동 허가', 'real': 'AI 허가', 'lateral_ignore': 'AI 판정 미적용'}.get(str(p.get('crossing_verdict_source')), '')


def reported_mode(p):
    mode, seq = p.get('decision_mode'), p.get('mode_seq')
    if mode in ('AUTO', 'MANUAL', 'OR') and type(seq) is int and seq >= 0:
        return mode
    return None


def command(monitor, button, now):
    """Construct a Web Viz input only for the currently displayed crossing."""
    from uuid import uuid4
    p = monitor.recent(PROGRESS, now, 1.5)
    if (p.get('robot_id') != 'LKR-T2-001' or p.get('active') is not True
            or p.get('session_id') != monitor.session):
        return None
    session = monitor.session
    if button in ('LATERAL_ON', 'LATERAL_OFF'):
        if (p.get('manual_go_enabled') is True
                and p.get('stage') in ('ENTRY', 'TURN', 'PERMIT', 'CROSS')):
            return dict(session_id=session, kind='SIGNAL', state='UNKNOWN',
                        cycle_id='rqt:lateral:' + ('on' if button == 'LATERAL_ON' else 'off'))
        return None
    if button in ('MANUAL', 'AUTO', 'OR'):
        if (p.get('stage') in ('ENTRY', 'TURN', 'PERMIT') and p.get('manual_go_enabled') is True
                and not p.get('stop_id') and reported_mode(p) and reported_mode(p) != button):
            return dict(session_id=session, kind='SIGNAL', state='UNKNOWN', cycle_id='rqt:mode:' + button)
        return None
    if p.get('stage') in ('CROSS', 'EXIT_DONE'):
        stop = p.get('rqt_stop_id')
        if button == 'STOP' and not stop and p['stage'] == 'CROSS':
            return dict(session_id=session, kind='STOP', stop_id='rqt:' + uuid4().hex)
        if button == 'GO' and isinstance(stop, str) and stop.startswith('rqt:'):
            return dict(session_id=session, kind='RESUME', stop_id=stop)
    entry = p.get('selected_entry_id')
    cycle = p.get('manual_cycle_id')
    retry = (p.get('stage') == 'CROSS' and p.get('directive') == 'HOLD'
             and p.get('curb_regrant') is True and not p.get('rqt_stop_id') and not p.get('stop_id'))
    if (button == 'GO' and (p.get('stage') == 'PERMIT' or retry) and p.get('manual_go_enabled') is True
            and reported_mode(p) in ('MANUAL', 'OR') and p['mode_seq'] > 0
            and isinstance(entry, str) and entry and isinstance(cycle, str) and 0 < len(cycle) <= 117):
        return dict(session_id=session, kind='GO', cycle_id=cycle)
    return None
