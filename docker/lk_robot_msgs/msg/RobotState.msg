# RobotState — 로봇 상태 단일 진실원천.
# Robot Status MQTT 명세 (robot/status/{robot_id}) 호환. robot_id/robot_type 은 wire 전용 (config 주입) 이라 메시지엔 없음.
# StatusPublisher 가 /robot/state (latched) publish + /robot/get_state 서비스 응답.
# Common robot state snapshot.

string map_id              # 현재 로드된 맵 디렉토리 이름 ({data_root}/{map_dir}/{map_id})
string building_id         # 다층/다건물 운영 (MQTT 명세엔 없음 — 내부 nav 용)
string floor               # 현재 층
geometry_msgs/Pose2D pose  # 직렬화 시 posx/posy/postheta 매핑

string control_mode        # AUTO / MANUAL
string operation_state     # IDLE / CHARGING / WORKING / ESTOP / ERROR. 명세 enum 외 set 금지 — 명령/작업 수행상태는 RobotResponse(JSON) 의 command_status/status 로 분리.
string mobility_state      # 로봇별 기계 상태 문자열.

string connection_status   # ONLINE / OFFLINE
uint8 battery              # 1~100 (%)
string charging_status     # TRUE / FALSE

string last_updated        # ISO8601
