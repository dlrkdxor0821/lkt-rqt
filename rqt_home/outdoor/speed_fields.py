"""Outdoor speed test settings from the 12.03 TRON2 field log."""

from outdoor_field import Field


CONTROLLER = "/controller_server"
CRUISE = "FollowPath.CruiseVelocityCritic."
ALLOW_PATH_REVERSE = Field(CRUISE + "allow_path_reverse", bool, "후방 경로에서 후진 허용")
REVERSE_ONLY = Field("FollowPath.reverse_only", bool, "후진 전용", note="저장 후 다음 제어 명령에서 확인합니다.")
VX_MIN = Field("FollowPath.vx_min", float, "후진 속도 하한 [m/s]", low=-1.5, high=0.0, step=0.05,
               note="음수 = 후진 상한(절댓값). 현재 운영값 -0.8333 (3km/h).", show_kmh=True)

LINEAR_SPEED_GROUPS = [
    ("후진", "평지 MPPI", CONTROLLER, [
        REVERSE_ONLY,
        ALLOW_PATH_REVERSE,
        VX_MIN,
    ]),
    ("속도", "순항 목표", "/navigation_safety_governor", [
        Field("cruise_target_velocity", float, "순항 목표 속도 [m/s]", low=0.0, step=0.01,
              note="지도와 안전 속도 제한을 적용한 목표가 /navigation/target_velocity에 발행됩니다.", show_kmh=True),
    ]),
    ("속도", "지형 속도 정책 (governor)", "/navigation_safety_governor", [
        Field("max_speed", float, "평지 상한 [m/s]", low=0.0, step=0.01,
              note="clear_flat 타겟이자 모든 지형 캡의 상한. 순항 유지에는 max=default=cruise 정렬.", show_kmh=True),
        Field("default_speed", float, "입력 stale 시 기본 [m/s]", low=0.0, step=0.01,
              note="경사 입력이 끊기면 이 값으로 떨어집니다(reason=input_stale).", show_kmh=True),
        Field("uphill_speed", float, "오르막 상한 [m/s]", low=0.0, step=0.01, show_kmh=True),
        Field("downhill_speed", float, "내리막 상한 [m/s]", low=0.0, step=0.01, show_kmh=True),
    ]),
    ("속도", "MPPI 순항", CONTROLLER, [
        Field("FollowPath.vx_max", float, "전진 기본 상한 [m/s]", low=0.000001, step=0.05,
              note="운행 중 /speed_limit_governed 수신 시 실제 속도 제한이 갱신됩니다."),
        Field(CRUISE + "target_velocity", float, "순항 목표 속도 [m/s]", low=0.0, step=0.01,
              note="MPPI가 선호하는 순항 속도. governor 목표와 함께 올려야 실제 속도가 바뀝니다.", show_kmh=True),
        Field(CRUISE + "cost_weight", float, "순항 속도 가중치", low=0.0, step=0.5),
    ]),
    ("속도", "MPPI 샘플링", CONTROLLER, [
        Field("FollowPath.vx_std", float, "전진 속도 샘플링 폭 [m/s]", low=0.000001, step=0.05),
        Field("FollowPath.temperature", float, "궤적 가중 온도", low=0.000001, step=0.01),
        Field("FollowPath.batch_size", int, "주기당 후보 궤적 수", low=1, step=1),
    ]),
    ("속도", "MPPI 가속·감속", CONTROLLER, [
        Field("FollowPath.ax_max", float, "가속 한계 [m/s²]", low=0.0, step=0.05),
        Field("FollowPath.ax_min", float, "감속 한계 [m/s²]", high=0.0, step=0.05),
    ]),
    ("속도", "로봇 내부 스무더", "/tron_robot_client", [
        Field("twist_smoother_enabled", bool, "스무더 활성"),
        Field("twist_smoother_hz", float, "갱신 주파수 [Hz]", low=1.0, high=1000.0, step=1.0),
        Field("twist_accel_alpha", float, "가속 계수", low=0.000001, high=1.0, step=0.01),
        Field("twist_decel_alpha", float, "감속 계수", low=0.000001, high=1.0, step=0.01),
        Field("twist_enable_hs_limiter", bool, "고속 증가량 제한"),
    ]),
]

ANGULAR_SMOOTHER_NODE = "/tron_robot_client"
ANGULAR_SMOOTHER_FIELDS = (
    Field("twist_angular_accel_alpha", float, "같은 방향 회전 가속 응답 계수",
          low=0.000001, high=1.0, step=0.01),
    Field("twist_angular_decel_alpha", float, "회전 감속·방향 반전 응답 계수",
          low=0.000001, high=1.0, step=0.01),
)

YAW_SAMPLING = Field("FollowPath.wz_std", float, "좌우 회전 샘플링 폭 [rad/s]", low=0.000001, step=0.1)

PATH_ALIGN_WEIGHT = Field("FollowPath.PathAlignCritic.cost_weight", float, "경로 정렬 가중치", low=0.0, step=0.5,
                          note="경로에서 좌우로 벗어남 억제. 낮으면 직선에서 좌우로 휨(weave). 순항 가중치와 균형 필요.")
PATH_ANGLE_WEIGHT = Field("FollowPath.PathAngleCritic.cost_weight", float, "경로 heading 가중치", low=0.0, step=0.5,
                          note="경로 방향과 heading 정렬. 낮으면 heading이 흔들림.")

SPEED_GROUPS = LINEAR_SPEED_GROUPS + [
    ("경로", "전방 경로", "/bt_navigator", [
        Field("normal_forward_path_enabled", bool, "전방 경로 후보 생성",
              note="일반 구간에서 뒤쪽 시작 경로 대신 전방 경유 경로를 계산합니다."),
    ]),
    ("경로", "MPPI 전방 경로 추종", CONTROLLER, [
        Field("FollowPath.PathFollowCritic.forward_progress_enabled", bool, "전방 경로 진행 보정",
              note="경로를 따라 앞으로 진행하는 후보를 선호합니다. 전진 속도 강제 기능은 아닙니다."),
    ]),
    ("횡단보도", "횡단 중 속도", "/navigation_safety_governor", [
        Field("crosswalk_cruise_target_velocity", float, "횡단 순항 목표 [m/s]", low=0.0, step=0.01, show_kmh=True),
        Field("crosswalk_FollowPath.vx_max", float, "횡단 속도 상한 [m/s]", low=0.000001, step=0.01, show_kmh=True),
    ]),
    ("장애물 회피", "로컬 회피 CostCritic (MPPI)", CONTROLLER, [
        Field("FollowPath.CostCritic.enabled", bool, "로컬 장애물 회피 켜짐",
              note="costmap 비용을 MPPI 궤적 점수에 반영. 꺼지면 로컬 회피 없음."),
        Field("FollowPath.CostCritic.cost_weight", float, "회피 가중치", low=0.0, step=0.5,
              note="0 = 사실상 꺼짐. 과하면 직선에서도 사행(weave) 유발."),
    ]),
    ("속도", "경로 추종", CONTROLLER, [PATH_ALIGN_WEIGHT, PATH_ANGLE_WEIGHT]),
    ("속도", "MPPI 각속도", CONTROLLER, [
        YAW_SAMPLING,
        Field("FollowPath.wz_max", float, "각속도 상한 [rad/s]", low=0.0, step=0.1),
        Field("FollowPath.az_max", float, "각가속도 한계 [rad/s²]", low=0.0, step=0.1),
    ]),
    ("속도", "로봇 내부 스무더 · 각속도", ANGULAR_SMOOTHER_NODE, ANGULAR_SMOOTHER_FIELDS),
]
