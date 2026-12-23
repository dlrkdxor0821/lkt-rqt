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
