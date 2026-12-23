"""Read-only snapshot of the active crossing plan, in map coordinates."""
from math import isfinite
from typing import NamedTuple

from crosswalk_monitor import PROGRESS, STATUS


class Route(NamedTuple):
    rank: int
    wait: str
    exit: str
    point: tuple


def xy(point, x='x', y='y'):
    if isinstance(point, dict):
        values = point.get(x), point.get(y)
        if all(type(v) in (int, float) and abs(v) < 1e6 and isfinite(v) for v in values):
            return values


def active_routes(monitor, now):
    plan = monitor.recent('/crosswalk/request', now, 1.5)
    progress = monitor.recent(PROGRESS, now, 1.5)
    if (plan.get('action') != 'TICK' or progress.get('active') is not True
            or progress.get('stage') not in ('ENTRY', 'TURN', 'PERMIT')
            or progress.get('robot_id') != 'LKR-T2-001'
            or plan.get('session_id') != monitor.session):
        return None
    identity = ('robot_id', 'task_id', 'step_id', 'map_id', 'session_id')
    if any(not plan.get(k) or plan[k] != progress.get(k) for k in identity):
        return None
    waits = plan.get('waits')
    exits = plan.get('exit_by_wait')
    if not isinstance(waits, list) or not 0 < len(waits) <= 128:
        return None
    if 'exit_by_wait' in plan and not isinstance(exits, dict):
        return None
    routes = []
    for wait in waits:
        if not isinstance(wait, dict):
            return None
        key, rank = wait.get('id'), wait.get('rank')
        if not isinstance(key, str) or not key or type(rank) is not int or rank < 1:
            return None
        target = exits.get(key) if exits is not None else plan.get('exit')
        if not xy(target) or not isinstance(target.get('id'), str) or not target['id']:
            return None
        routes.append(Route(rank, key, target['id'], xy(target)))
    if any(len({getattr(r, field) for r in routes}) != len(routes) for field in ('wait', 'rank')):
        return None
    status = monitor.recent(STATUS, now, 2)
    pose = None
    if (all(status.get(k) == plan[k] for k in ('robot_id', 'task_id', 'map_id'))
            and status.get('operation_state') == 'WORKING'):
        pose = xy(status.get('pose'), 'posx', 'posy')
    return tuple(plan[k] for k in identity), tuple(sorted(routes)), pose


def exit_request(monitor, route, now):
    """Verify a wait on approach or select a different exit while awaiting a signal."""
    snapshot = active_routes(monitor, now)
    if not route or not snapshot or route not in snapshot[1] or not snapshot[2]:
        return None
    p = monitor.progress
    plan = monitor.recent('/crosswalk/request', now, .6)
    origin = p.get('selected_entry_id')
    waiting = p.get('stage') == 'PERMIT'
    if (p.get('stage') not in ('ENTRY', 'TURN', 'PERMIT')
            or p.get('exit_selection_supported') is not True
            or p.get('manual_go_enabled') is not True or p.get('exit_confirmed') is not True
            or any(p.get(k) for k in ('stop_id', 'lateral_ignore', 'rqt_stop_id', 'block_reason'))
            or not origin or (not waiting and p.get('wait_here_requested'))
            or not plan.get('floor') or type(plan.get('stamp_ns')) is not int
            or not plan.get('exit_by_wait')):
        return None
    request = {k: plan[k] for k in ('session_id', 'task_id', 'step_id', 'robot_id', 'map_id', 'floor')}
    if waiting:
        previous = p.get('exit_wait_id')
        motion = plan.get('motion')
        if (not previous or previous == route.wait or p.get('directive') != 'HOLD'
                or not isinstance(motion, dict) or motion.get('state') != 'TURNED'
                or motion.get('turn_candidate_id') != origin):
            return None
        request['previous_exit_wait_id'] = previous
    return dict(request, stage=p['stage'], wait_id=origin, exit_wait_id=route.wait, exit_id=route.exit,
                rank=route.rank, stamp_ns=plan['stamp_ns'])


def wait_diagnostics(monitor, now):
    """Estimate wait errors from the reported map pose. Only the BT confirms arrival."""
    from math import cos, degrees, hypot, remainder, sin, tau

    missing = '대기점·현재 자세 수신 대기'
    snapshot = active_routes(monitor, now)
    if not snapshot or not snapshot[2]:
        return missing
    robot = monitor.recent(STATUS, now, 2)
    yaw = robot['pose'].get('postheta')
    plan = monitor.recent('/crosswalk/request', now, 1.5)
    estimates = []
    for point in plan['waits']:
        angle = point.get('theta')
        if not xy(point) or not xy({'x': yaw, 'y': angle}):
            continue
        dx, dy = snapshot[2][0] - point['x'], snapshot[2][1] - point['y']
        distance = hypot(dx, dy)
        error = abs(degrees(remainder(yaw - angle, tau)))
        if 'arrival_width_m' in point:
            size = xy(point, 'arrival_width_m', 'arrival_height_m')
            if not size or min(size) <= 0:
                continue
            x, y = abs(dx*cos(angle) + dy*sin(angle)), abs(dy*cos(angle) - dx*sin(angle))
            width, height = size[0]/2, size[1]/2
            inside = x <= width and y <= height
            detail = f'전후 {x:.2f}/{width:.2f}m · 좌우 {y:.2f}/{height:.2f}m'
        else:
            radius = point.get('arrival_radius_m', 0.12)
            if type(radius) not in (int, float) or not 0 < radius < 1e6:
                continue
            inside = distance <= radius
            detail = f'거리 {distance:.2f}/{radius:.2f}m'
        why = '구역 밖' if not inside else '방향 불일치' if error > 5 else '실행기 확인 중'
        text = (f"{point['rank']}순위 기준 · {why} · 방향 {error:.1f}°/5°\n"
                f'{detail} (오차/허용)')
        estimates.append((not inside, inside and error > 5, distance, text))
    return min(estimates)[-1] if estimates else missing
