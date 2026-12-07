"""Shared tuning fields used by the default and outdoor presets."""

# 그룹 → knob 리스트.
#   double: ("d", label, [param...동일값], lo, hi, step, decimals, is_yaw, live)
#   bool  : ("b", label, param, live)
ANCHOR_GROUPS = [
    ("활성", [
        ("b", "enabled", "enabled", True),
        ("b", "yaw_hold_enabled", "yaw_hold_enabled", True),
        ("b", "heading_align_enabled", "heading_align_enabled", True),
        ("b", "odom_anchor_fallback_enabled", "odom_anchor_fallback_enabled", True),
    ]),
    ("위치", [
        ("d", "anchor_engage_m  보상시작[m]",       ["anchor_engage_m"],      0.02, 0.40, 0.01, 2, False, True),
        ("d", "anchor_settle_m  보상완료[m]",       ["anchor_settle_m"],      0.01, 0.40, 0.01, 2, False, True),
        ("d", "max_lateral_error_m  옆오차한계[m]", ["max_lateral_error_m"],  0.0,  0.50, 0.01, 2, False, True),
        ("d", "kp_x  전후 위치 P",                  ["kp_x"],                 0.0,  3.0,  0.05, 2, False, True),
        ("d", "min_hold_speed_forward [m/s]",       ["min_hold_speed_forward"], 0.0, 0.5, 0.01, 2, False, True),
        ("d", "min_hold_speed_reverse [m/s]",       ["min_hold_speed_reverse"], 0.0, 0.5, 0.01, 2, False, True),
        ("d", "max_hold_speed_forward/reverse [m/s]", ["max_hold_speed_forward", "max_hold_speed_reverse"], 0.1, 0.8, 0.01, 2, False, True),
    ]),
    ("yaw 보상", [
        ("d", "yaw_engage_rad  보상시작[rad]",       ["yaw_engage_rad"],       0.01, 0.50, 0.005, 3, True, True),
        ("d", "yaw_settle_rad  보상완료[rad]",       ["yaw_settle_rad"],       0.005, 0.30, 0.005, 3, True, True),
        ("d", "kp_yaw  yaw P게인",                   ["kp_yaw"],               0.0,  2.0,  0.05, 2, False, True),
        ("d", "min_hold_yaw_rate  최소각속도[rad/s]", ["min_hold_yaw_rate"],   0.0,  1.0,  0.05, 2, False, True),
        ("d", "max_hold_yaw_rate  최대각속도[rad/s]", ["max_hold_yaw_rate"],   0.0,  1.5,  0.05, 2, False, True),
        ("d", "yaw_release_rad  보정포기[rad]",      ["yaw_release_rad"],      0.1,  1.5,  0.01, 3, True,  True),
        ("d", "post_yaw_cooldown_sec  재진입금지[s]", ["post_yaw_cooldown_sec"], 0.0, 3.0, 0.1,  2, False, True),
    ]),
    ("odom", [
        ("d", "odom_timeout_sec  [s]",              ["odom_timeout_sec"],     0.1,  3.0,  0.1,  2, False, True),
    ]),
]

LOCAL_GROUPS = (
    ('MPPI CostCritic', '/controller_server', 'FollowPath.CostCritic.', (
        ('cost_weight', float), ('cost_power', int),
        ('critical_cost', float), ('collision_cost', float),
        ('consider_footprint', bool), ('near_goal_distance', float),
    )),
    ('로컬 코스트맵 Inflation', '/local_costmap/local_costmap', 'inflation_layer.', (
        ('inflation_radius', float), ('cost_scaling_factor', float),
    )),
)
