"""Adapt the default preset's anchor and local tuning groups to fullstack."""

from default.tuning_catalog import ANCHOR_GROUPS, LOCAL_GROUPS
from outdoor_field import Field


DESCRIPTIONS = {
    "enabled": "평상시 앵커 활성화",
    "yaw_hold_enabled": "방향각 유지",
    "heading_align_enabled": "진행 방향 정렬",
    "odom_anchor_fallback_enabled": "지도 측위가 없을 때 오도메트리 기준 유지",
    "anchor_engage_m": "위치 보상 시작 거리 [m]",
    "anchor_settle_m": "위치 보상 완료 거리 [m]",
    "max_lateral_error_m": "허용 가로 오차 [m]",
    "kp_x": "전후 위치 비례 게인",
    "min_hold_speed_forward": "유지 보정 최소 전진 속도 [m/s]",
    "min_hold_speed_reverse": "유지 보정 최소 후진 속도 [m/s]",
    "max_hold_speed_forward": "유지 보정 최대 전진 속도 [m/s]",
    "max_hold_speed_reverse": "유지 보정 최대 후진 속도 [m/s]",
    "yaw_engage_rad": "방향 보상 시작 각도 [rad]",
    "yaw_settle_rad": "방향 보상 완료 각도 [rad]",
    "kp_yaw": "방향각 비례 게인",
    "min_hold_yaw_rate": "최소 보정 각속도 [rad/s]",
    "max_hold_yaw_rate": "최대 보정 각속도 [rad/s]",
    "yaw_release_rad": "방향 보상 해제 각도 [rad]",
    "post_yaw_cooldown_sec": "방향 보상 후 재진입 대기 시간 [s]",
    "odom_timeout_sec": "오도메트리 수신 제한 시간 [s]",
    "cost_weight": "장애물 비용 가중치",
    "cost_power": "장애물 비용 지수",
    "critical_cost": "위험 구간 비용",
    "collision_cost": "충돌 비용",
    "consider_footprint": "충돌 검사에 로봇 외곽선 사용",
    "near_goal_distance": "목표 근접 판정 거리 [m]",
    "inflation_radius": "장애물 팽창 반경 [m]",
    "cost_scaling_factor": "거리에 따른 장애물 비용 감쇠 계수",
}


def anchor_fields(rows):
    fields = []
    for kind, _, *definition in rows:
        if kind == "b":
            name, live = definition
            note = "" if live else "시작할 때만 읽음 · 변경하려면 시작 설정 수정 후 재시작"
            fields.append(Field(name, bool, DESCRIPTIONS[name], editable=live, note=note))
        else:
            names, low, high, step, decimals, _, live = definition
            for name in names:
                fields.append(Field(name, float, DESCRIPTIONS[name], low, high, step, decimals, editable=live))
    return fields


DEFAULT_GROUPS = [
    ("anchor", title, "/tron_idle_anchor_hold", anchor_fields(rows))
    for title, rows in ANCHOR_GROUPS
] + [
    # [261204] E-stop 중 위치 보정(anchor) on/off 는 상단 "비상정지 반응 모드" 셀렉터로 이관.
    # estop_hold_enabled 체크박스(배선) 제거 — robot 측 estop_hold 로직은 anchor 모드로 잔존.
] + [
    ("local params", title, node, [
        Field(prefix + name, kind, DESCRIPTIONS[name], low=(1 if name == 'cost_power' else 0))
        if kind is not bool else Field(prefix + name, bool, DESCRIPTIONS[name])
        for name, kind in rows
    ])
    for title, node, prefix, rows in LOCAL_GROUPS
]
