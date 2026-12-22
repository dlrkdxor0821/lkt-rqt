# lkt-rqt

로봇(ROS 2 humble) 파라미터·토픽을 **CycloneDDS unicast** 로 붙어 라이브로 보는 dockerized rqt.
호스트 distro(jazzy 등) 와 무관하게 컨테이너는 humble 로 고정 → 로봇과 타입/DDS 완전 호환.

[lkt-rviz](../lkt-rviz) 와 **동일 운영 방식**: 장수 컨테이너를 띄워두고 호스트 런처가 `docker exec` 로 프리셋을 연다.

## 설정 (env 방식)

`rqt_home/config.env` **한 파일**만 고친다 (Wi-Fi SSID, `ROS_DOMAIN_ID`, 로봇 IP(DDS peer)).
`launch.sh` 가 이 값으로 CycloneDDS unicast xml 을 만들어 `CYCLONEDDS_URI` 로 쓴다.

```bash
cp rqt_home/config.env.example rqt_home/config.env
nano rqt_home/config.env        # ROBOT_IP / ROS_DOMAIN_ID / WIFI_SSID
```

| 키 | 용도 |
|---|---|
| `WIFI_SSID` | 로봇 AP. 비우면 Wi-Fi 전환 생략(이미 로봇망일 때) |
| `LAPTOP_IFACE` | 노트북 Wi-Fi 인터페이스 (`nmcli device status`) |
| `ROS_DOMAIN_ID` | 로봇과 동일해야 노드/토픽이 보임 (기본 43) |
| `ROBOT_IP` | DDS unicast peer (PF망 10.192.1.x / tailscale 100.x) |

## 사용

```bash
./lkt-rqt                   # 바닐라 rqt (기본) — 플러그인 직접 선택
./lkt-rqt rqt-reconfigure   # 전체 파라미터 튜너 (모든 노드)
./lkt-rqt rqt-anchor        # anchor/estop 커스텀 튜너 GUI
./lkt-rqt rqt-cmd_vel-plot  # 속도 추종 진단 plot (명령 vs odom)
./lkt-rqt -p outdoor        # 후진 / 속도 / anchor / local params 세로 섹션
./lkt-rqt -p outdoor fullstack  # Outdoor 파라미터 화면
./lkt-rqt -p outdoor crosswalk  # 횡단보도 BT·AI 판정·관제 JSON 모니터
./lkt-rqt --net-only        # 네트워크만 확인
```

프리셋은 `rqt_home/<SET>/`의 실행 파일. 처음 실행 시 `docker compose up -d` 로 이미지 빌드 + 컨테이너 생성, 이후 재사용.

**Outdoor 횡단보도 모니터**에서 Jetson-004의 진행 상황과 MQTT 시험 입력을 관리한다. `/crosswalk/progress`를 기준으로 대기점 이동 → 방향 정렬 → AI 신호 대기 → 반대편 이동 → 횡단 완료를 표시한다. 초록은 완료, 파랑은 진행, 주황은 대기, 빨강은 중단이다. `/crosswalk_ai/verdict`의 판정과 BT가 내린 지시를 따로 표시한다. 보행신호 전환과 혼잡 여부는 AI에서 받은 값만 보여준다.

호스트에서 `./lkt-rqt -p outdoor crosswalk`를 실행한다. Jetson-004 SSH로 접속해 로봇 안에서 Web Viz 관리자 로그인을 자동으로 수행한다. 비밀번호는 로봇에 유지하고 발급된 토큰만 표준 입력으로 받아 관리자 역할을 확인한다. 자동 로그인 실패 시 다시 로그인 버튼을 사용한다. 토큰 만료 시 창을 다시 열면 자동 로그인한다. 조회에는 로그인이 필요 없다. 전송은 SSH 터널을 통해 Web Viz의 `/api/v1/lkt/crosswalk/input`을 사용한다. 브로커 확인은 MQTT 발행 결과이며 BT 반응은 단계와 동작 지시에서 확인한다.

**Web Viz 미션**에서 Jetson-004에 저장된 TRON2 작업을 선택한다. 새로고침으로 목록을 갱신한다. **미션 실행…**은 전송 미리보기만 열고 **실기 실행**을 눌러야 Web Viz가 실제 미션을 발행한다. 대상은 FULL 관제 `robot/task/LKR-T2-001`이다. 발행 후 표시되는 실행 ID로 Web Viz 이력과 로봇 상태를 대조한다. 응답이 불확실할 때는 재전송 전에 이력을 확인한다. **횡단 정지**는 횡단 중에만 동작한다.

**작업 취소…**는 최근 3초 이내 로봇 상태에 실행 ID가 있고 WORKING 또는 PAUSED일 때 활성화된다. 작업 목록에서 고른 항목과 관계없이 현재 Web Viz 실행 이력과 FULL 전송 대상을 확인한다. **작업 취소**를 확정하면 현재 작업과 대기 작업이 모두 취소된다. **유지**를 선택하면 명령을 보내지 않는다. 관제에서 직접 보낸 작업처럼 Web Viz 실행 이력이 없는 경우에는 해당 관제에서 취소한다. 작업 취소는 비상정지 기능을 대신하지 않는다.

- **횡단 판단 모드**는 미션 대기 중에도 선택할 수 있다. 기본값은 **AI 자동**이다. **수동 시험** 또는 **AI 또는 수동**을 선택하고 예약을 확인하면 이 창에서 다음 횡단 한 번에만 전환을 요청한다. 대기 중 AI 자동을 누르거나 창을 닫으면 예약이 해제된다. 새 횡단에 적용된 모드를 반드시 확인한다. 전환 응답 전에는 AI 자동이 유효하고, 로그인 또는 통신 실패 시 예약이 적용되지 않을 수 있다. 예약만으로 GO를 보내지 않는다. 횡단 중에는 로봇이 보고한 모드가 표시된다. 시험 기능이 켜진 장비의 대기점 이동·방향 정렬·AI 신호 대기 단계에서 관리자 로그인 후 전환할 수 있다. 전환 요청 후 로봇 진행 메시지에서 모드와 요청 번호가 일치해야 적용이 확인된다. 횡단 중에는 모드가 잠긴다.
- **수동 시험**은 통제된 실내에서만 사용한다. 모드 전환과 횡단 허가는 별개다. 실제 AI 판정은 계속 표시된다. 판정 불가 시 수동 허가가 가능하며, 불충족 또는 명시적 위험 정지 중에는 출발하지 않는다. 신호 대기 단계에서 **횡단 허가**를 켜면 현재 허가 ID로 GO를 반복 전송하고 **허가 전송 중**으로 표시한다. 로봇이 수동 허가로 반대편 이동을 보고하면 전송을 중단하고 **수동 허가 적용 중**으로 표시한다. OFF는 반복 발행을 끊고 대기 중인 허가 철회를 요청한다. 이미 출발했으면 횡단 정지를 사용한다. AI 자동으로 복귀하면 새 AI 허가에 따라 출발할 수 있다.
- **AI 또는 수동**은 통제된 실내 시험에서 AI 충족과 수동 허가 중 하나로 출발할 수 있다. **횡단 허가가 OFF여도 AI 충족만으로 출발할 수 있다.** AI 불충족과 안전 정지가 우선한다. 로봇이 보고한 실제 출발 허가 출처는 BT 동작 지시와 신호 이력의 AI 허가 또는 수동 허가로 확인한다.
- **순항 목표**는 `/navigation_safety_governor`의 `cruise_target_velocity`와 `crosswalk_cruise_target_velocity`를 초당 한 번 조회하고 `crosswalk_speed_active`로 선택한다. 3초가 지나거나 활성 프로필이 불명확하면 `—`로 표시한다. **적용 순항**은 `/navigation/speed_policy_state`의 `cruise_target_mps`, **현재 속도**는 `/tron/odom`의 `twist.twist.linear.x`를 m/s 및 km/h로 표시한다. 후진은 음수다. 적용 순항 및 프로필은 1.5초, 실측은 0.5초 동안 새 수신이 없으면 각각 `—`로 표시한다.
- 화면 상단에는 최근 보호정지·보행자 감지·BT 대기 사유와 경로 생성 실패 또는 생성 후 제어기 추종 실패를 구분해 표시한다. 측면 위험 정지 후 로봇이 `CROSS` 단계에서 `HOLD`와 `curb_regrant=true`를 보고하고 새 수동 허가 ID를 보낼 때만 수동 재허가가 가능하다. 기존 허가는 반복하지 않는다.
- **정지 상태**는 측면 위험 감지, 위험 감지 이후 정지 유지, 재허가 대기를 구분한다. 실기 측면 설정은 현재 로봇과 미션에 일치하는 진행 메시지만 사용한다. 응답 필드가 없거나 오래됐으면 미확인으로 표시한다. 아래의 사람 정지 및 장애물 정책 표시는 안전 제어기에서 받은 값이며 Nav2 전체 상태와 별개다.
- **측면 교통**은 최근 1.5초 안에 받은 AI의 `lateral_blocked`를 표시한다. 상단 **측면 무시 OFF · 모의**를 ON으로 바꾸면 하단 모의 비교에서만 측면 감지를 제외한다. 실제 AI 판정과 다른 경고는 그대로 표시한다. 실제 AI 경고와 비교하는 용도로, 센서·허가·정지 명령을 전송하지 않는다. 실기 보호는 유지되며 미감지 표시는 출발 허가를 뜻하지 않는다. **AI MQTT · 하트비트 미수신**은 `/crosswalk/link`가 하트비트 만료를 보고한 상태다. 이 정보만으로 인터넷 단절을 판단할 수 없다. 진입 전 측면 위험으로 정지한 뒤에는 위험이 해소되어도 새 허가가 필요하다.
- **횡단 정지**는 반대편 이동 중 같은 ID의 STOP을 반복한다. 허가보다 정지가 우선이다. OFF는 해당 수동 정지만 RESUME으로 해제하며 로봇이 다시 움직일 수 있다. 라이다·AI·비상정지는 독립적으로 유지한다. 앱 종료나 통신 단절 시 자동으로 해제하지 않는다. 재접속하면 현재 수동 정지를 확인해 해제할 수 있다.
- MQTT 입력은 `test/crosswalk/jetson-004/input`이다. 세션 변경, 진행 정보 만료, 전송 실패 시 반복 발행을 중단한다. 관제 상태 `robot/status/LKR-T2-001`의 `crosswalk`에 출발측 진입 랜드마크 `entry_id`(전용 진입점이 없으면 현재 대기점 ID), 신호등 `signal`(PRESENT/ABSENT), 단계 `phase`가 담긴다. 그룹이 있으면 `group_id`와 후보 목록 `nodes`도 담긴다.

상단 **AI 발행 상태**는 `/crosswalk_ai/verdict`의 ROS 발행자 수와 마지막 수신 경과 시간을 표시한다. 발행자가 연결돼도 첫 메시지 전에는 메시지 대기, 정상 판정 수신 후 1.5초까지는 수신 중, 이후에는 수신 지연으로 표시한다. 발행자가 보이지 않고 최근 메시지도 없으면 발행자 없음으로 표시한다. 판정 값이 잘못되면 형식 오류로 표시한다. 발행자 수는 rqt에서 발견한 수이며 AI 프로세스의 실행 여부와 다를 수 있다.

JSON 영역 왼쪽은 `robot/status/LKR-T2-001`, 오른쪽은 `robot/trial_event/LKR-T2-001`의 누적 로그다. 왼쪽 상태는 최신 한 건만 표시한다. 세로 구분선을 드래그해 두 칸의 너비를 조절한다. Outdoor의 `lk-tron-outdoor-trial.service`가 브로커에서 다시 받은 두 메시지만 각각 `/crosswalk/mqtt/status`와 `/crosswalk/mqtt/trial_event`로 전달한다. 시간은 rqt 수신 기준이며 관제 앱의 처리 완료는 별도 확인이 필요하다. 패널을 열기 전의 이벤트는 재생하지 않는다.

관제 연결 상태와 통행 차단 사유, 경과 시간, 정지 ID를 함께 확인한다. 30초 전 통행이 가능해지면 자동으로 재시도한다. 보호정지 이후에는 관제 RESUME을 기다린다. 로그 초기화는 화면에 쌓인 기록만 지운다.

오른쪽 시험 이벤트 로그에는 MQTT로 받은 건마다 순번, 한국 시각, JSON이 쌓인다. 같은 내용도 수신 횟수만큼 기록한다. **초기화**는 현재 창의 오른쪽 로그와 건수만 지우고 왼쪽 상태와 신호 이력은 유지한다. **복사**는 로그 전체를 복사한다. 창을 닫으면 로그가 사라진다.

왼쪽 JSON 선택기에서 **MQTT · 횡단 정보만**을 고르면 브로커에서 받은 상태의 횡단 관련 필드만 볼 수 있다. 송신 전 ROS 원본은 `/robot/status_enriched`, 이동 전 마지막 횡단 목표는 `/crosswalk/target`에서 확인한다. **시험 이벤트만**으로 이력을 걸러 ROS 발생과 MQTT 수신을 비교한다. 이력을 클릭하면 왼쪽 JSON만 고정되고 오른쪽 이벤트는 계속 갱신된다. **실시간 복귀**로 고정을 해제하고 양쪽의 **복사**로 각각의 JSON을 복사한다.


outdoor fullstack의 **불러오기**는 편집값을 로봇의 현재 ROS 값으로 되돌린다. 체크박스나 숫자를 바꾸면 **미저장**으로 표시되고, **저장**을 눌렀을 때만 변경한 항목을 전송하고 다시 읽어 확인한다. 저장 대상은 실행 중인 노드다. 재시작하면 시작 설정이 적용된다. Jetson-004의 순항 목표는 `/navigation_safety_governor.cruise_target_velocity`에서 바꾸며 지도·안전 상한이 계속 적용된다. 스무더 5개 설정과 anchor의 odom 폴백도 실행 중 저장할 수 있다.

fullstack 최상단의 **비상정지**에는 조회 시각, 물리 ESTOP, 제어 모드, 운영 상태가 표시된다. **AUTO 요청** 또는 **MANUAL 요청**을 누르면 `/robot/set_mode`에 해당 모드를 한 번 요청하고, `/robot/state`에서 전환 결과를 확인한다. 물리 버튼이 눌렸거나 상태가 확인되지 않으면 AUTO 요청은 비활성화된다.

그 아래 **비상정지 반응 모드**는 `/tron_robot_client`의 `estop_reaction`을 세 가지 중 하나로 고르는 상호배타 체크박스다. `없음`은 비상정지 중 부가 동작 없이 선 채 interlock만 유지한다. `위치 유지`는 비상정지 중 진입 지점으로 위치 보정을 홀드한다(기존 estop_hold). `앉기→기립`은 버튼을 누르면 앉고(`request_sitdown`), 앉음 확인 후 `estop_sit_rise_delay_s`(기본 2.5초) 뒤 중간자세(`request_stand_mode`)로 올라와 유지하며, 풀면 `estop_sit_standup_delay_s`(기본 2초) 뒤에 일어선다(`request_walk_mode`, 완전 기립·주행가능). 대기 중 다시 누르면 앉기부터 다시 시작한다. 어느 모드든 제어 모드 MANUAL 전환·경로 중단·미션 비수락은 그대로다. 체크는 **미저장 상태로만 표시**되고, 상단 **저장**을 눌러야 로봇에 적용되며 **불러오기**는 체크를 로봇의 현재값으로 되돌린다.

**홈에 저장** 및 **홈에서 불러오기**의 기본 폴더는 노트북 사용자의 `~/lkt-rqt/params`다. `LKT_HOST_PARAMETER_HOME`으로 폴더를 지정할 수도 있다. 호스트 런처가 폴더를 만들고, 컨테이너에는 이 폴더만 `/root/lkt-params`로 연결한다. 기존 컨테이너에 이 연결이 없으면 다음 outdoor 실행은 별도 일회용 컨테이너에서 열려 이전 창의 편집값을 유지한다.

**속도 프리셋**에서 `outdoor/param`의 YAML을 고르면 파일에 지정된 값이 화면에 채워진다. **저장**을 누르면 로봇 현재값과 다른 항목만 전송한다. **현재 적용**은 3개 노드에서 읽은 값과 각 파일의 항목을 비교한 결과다. 여러 파일의 값이 같으면 모두 표시하고, 이 창에서 하나를 선택해 저장까지 확인하면 그 이름을 표시한다. `직접 설정`은 일치하는 파일이 없다는 뜻이다.

E-stop 중 위치 보정(anchor) on/off 는 위 **비상정지 반응 모드**의 `위치 유지`로 이관됐다(기존 `estop_hold_enabled` 체크박스 제거 — robot 측 estop_hold 로직은 `위치 유지` 모드로 잔존). 평상시 앵커(`/tron_idle_anchor_hold`)의 `enabled`는 이와 독립적으로 편집한다.

### 사람 근접 정지와 각속도

사람 근접 정지 패널에서는 카메라 정지 활성 여부, 정지 거리, 연속 미감지 대기시간(`person_clear_confirm_sec`, 초)을 편집한다. 대기시간을 변경하면 이미 기다린 시간을 새 기준과 비교한다. 다시 감지하거나 보고의 유효 시간이 지나면 대기시간을 다시 센다. 속도 패널에서는 MPPI의 `wz_std`, `wz_max`, `az_max` 및 SDK 스무더의 `twist_angular_accel_alpha`, `twist_angular_decel_alpha`를 편집한다. 모두 **저장**으로 적용한다. 실행 중 변경을 지원하지 않는 governor 또는 SDK 버전의 해당 항목은 조회 전용으로 표시된다. 속도 프리셋은 선속도 관련 13개를 관리한다. 기본 프리셋은 회전 샘플링 폭 `FollowPath.wz_std=1.0`과 자동 후진 허용 여부 `FollowPath.CruiseVelocityCritic.allow_path_reverse=false`도 설정한다. 전체 편집값은 **홈에 저장**으로 보관한다.

### 프리셋

| 프리셋 | 내용 |
|---|---|
| `rqt` | 바닐라 rqt (기본). 원하는 플러그인 직접 로드 |
| `rqt-reconfigure` | `rqt_reconfigure` — 모든 노드 파라미터 |
| `rqt-anchor` | `/tron_idle_anchor_hold` 표+yaw보상 param 커스텀 튜너. 편집→노랑, **[적용]**→`ros2 param set` 후 읽어 대조→초록(확인)/빨강(실패) |
| `rqt-local-costmap-tunner` | 로컬회피 패널. MPPI CostCritic과 로컬 코스트맵 Inflation의 현재 값을 읽고 그룹별로 적용한다. |
| `rqt-cmd_vel-plot` | 속도 추종 진단 `rqt_plot` — 명령 vs 측정 linear.x 동시 표시 |

### rqt-cmd_vel-plot 토픽

| 토픽 (field) | 의미 |
|---|---|
| `/navigation/target_velocity/data` | 목표 전진 속도 |
| `/cmd_vel_nav/linear/x` | 평지 Nav2 MPPI가 낸 전진 명령 |
| `/cmd_vel/linear/x` | `twist_mux`가 선택한 명령. 로봇 내부 스무더의 입력 |
| `/tron/odom/twist/twist/linear/x` | `tronspeed`에 표시되는 로봇의 전진 속도 추정값 |
| `/debug/tron_robot_client/request_twist/twist/linear/x` | 로봇 클라이언트가 SDK에 송신한 전진 속도 명령 |

그래프 위 `tronspeed` 줄에는 `/tron/odom` 메시지의 UTC 시각과 전진 속도가 m/s, km/h로 표시된다. 후진은 음수다. 첫 메시지 전에는 `NO DATA`, 수신이 0.5초 넘게 끊기면 `STALE`로 표시된다.

`./lkt-rqt -p outdoor rqt-cmd_vel-plot` 우측 상단의 **녹화 시작/중지**는 `/home/bds0619/leekt/personal_repo/daegu-log/YYYYMMDD-HHMMSS/` 폴더를 만들고, 그 안에 `YYYYMMDD-HHMMSS-2초평균.csv`, `YYYYMMDD-HHMMSS-평균.csv`, `YYYYMMDD-HHMMSS-1초평균.csv`를 저장한다. `평균.csv`는 요청한 이름을 쓰되 내용은 최신 속도값이다. 시작부터 중지까지 15 Hz로 같은 시각의 최신 속도, 최근 1초 평균, 최근 2초 평균을 각각 기록한다. `timestamp_kst`는 `+09:00`이 포함된 시각이며 속도는 `speed_mps`, `speed_kmh` 열에 저장된다. `START`/`STOP` 행도 기록하고, 토픽이 끊기면 `status=STALE`과 빈 속도 칸을 남긴다.

단위는 m/s다. 연파란색 `Target 90%`와 `Target 110%` 선은 목표 토픽 값이 바뀔 때 함께 움직인다. 목표가 3 km/h이면 두 선은 0.750 m/s와 0.917 m/s다.
가로축은 실행할 때마다 최근 2.4초를 표시하도록 설정된다. 3 km/h로 2 m를 이동하는 시간이다.

## 구조

```
docker/Dockerfile      humble-desktop + rqt-reconfigure + rqt-plot + cyclonedds + PyQt5 + 한글폰트
docker-compose.yml     host net + X11 + rqt_home bind-mount
rqt_home/
  config.env(.example) 현장 설정 (config.env 는 gitignore)
  cyclonedds.unicast.xml.tmpl   DDS peer 템플릿
  launch.sh            컨테이너 공통 런처 — config.env 로 DDS env 세팅 후 명령 exec
  default/             프리셋 (rviz 의 default/*.rviz 와 동일 위치 개념)
    rqt / rqt-reconfigure / rqt-anchor / rqt-cmd_vel-plot / rqt-local-costmap-tunner
    anchor_tune_gui.py anchor 커스텀 튜너 GUI
lkt-rqt                호스트 런처 (Wi-Fi→컨테이너→docker exec default/<PRESET>)
completion/lkt-rqt.bash
```

## 자동완성 (선택)

```bash
echo 'source /home/bds0619/leekt/personal_repo/lkt-rqt/completion/lkt-rqt.bash' >> ~/.bashrc
```
