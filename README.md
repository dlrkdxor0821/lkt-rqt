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
| `PLOT_SSH_TARGET` | 다른 Wi-Fi에서 속도 그래프를 열 때 사용할 Jetson Tailscale SSH 주소. 설정하면 `rqt-cmd_vel-plot` 계열만 Jetson의 ROS 컨테이너에서 실행하고 창을 이 PC로 전달함 |

## 사용

```bash
./lkt-rqt                   # 바닐라 rqt (기본) — 플러그인 직접 선택
./lkt-rqt rqt-reconfigure   # 전체 파라미터 튜너 (모든 노드)
./lkt-rqt rqt-anchor        # anchor/estop 커스텀 튜너 GUI
./lkt-rqt rqt-cmd_vel-plot  # 속도 추종 진단 plot (명령 vs odom)
./lkt-rqt --net-only        # 네트워크만 확인
```

다른 Wi-Fi에서 속도 그래프를 보려면 `rqt_home/config.env`에 `PLOT_SSH_TARGET="jetson@100.67.230.85"`를 설정하고 `./lkt-rqt -p outdoor rqt-cmd_vel-plot`을 실행한다. Tailscale, SSH X11 전달, 실행 중인 Jetson의 `lk_tron_ros2_cheongju` 컨테이너가 필요하다. 그래프 창은 1200×700 크기로 열린다.

프리셋은 `rqt_home/default/` 의 실행 파일. 처음 실행 시 `docker compose up -d` 로 이미지 빌드 + 컨테이너 생성, 이후 재사용.

### 프리셋

| 프리셋 | 내용 |
|---|---|
| `rqt` | 바닐라 rqt (기본). 원하는 플러그인 직접 로드 |
| `rqt-reconfigure` | `rqt_reconfigure` — 모든 노드 파라미터 |
| `rqt-anchor` | `/tron_idle_anchor_hold` 표+yaw보상 param 커스텀 튜너. 편집→노랑, **[적용]**→`ros2 param set` 후 읽어 대조→초록(확인)/빨강(실패) |
| `rqt-cmd_vel-plot` | 속도 추종 진단 `rqt_plot` — 명령 vs 측정 linear.x 동시 표시 |

### rqt-cmd_vel-plot 토픽

| 토픽 (field) | 의미 |
|---|---|
| `/cmd_vel_nav/linear/x` | Nav2(MPPI) 명령 (collision_monitor 통과분) |
| `/cmd_vel/linear/x` | twist_mux 중재 후 로봇에 가는 최종 명령 |
| `/Odometry/twist/twist/linear/x` | 측정 속도 (FAST-LIO 라이다 odom = 실제 지면) |
| `/tron/odom/twist/twist/linear/x` | 측정 속도 (바퀴 dq synth odom) |

> 이 시스템엔 Nav2 `velocity_smoother`(/cmd_vel_smoothed) 가 없다. 속도 smoothing 은
> `tron_robot_client` 내부 EMA(토픽 미발행)로 처리되므로 그 대신 `/cmd_vel`(최종 명령) 을 본다.

**진단:** 명령(`/cmd_vel*`)은 평평한데 odom 만 출렁 → 하위 보행/모터 추종 문제. 명령 자체가 출렁 → MPPI 튜닝(`vx_std`↓, `PathFollowCritic` weight↑, `batch_size`↑/`temperature`↓ 등).

그래프 우측 상단에는 `/tron/odom` 속도가 `속도: ... km/h / ... m/s` 형식으로 크게 표시된다. outdoor 그래프는 최근 2초 평균을 사용한다. 메시지가 없으면 `속도: 데이터 없음`, 0.5초 넘게 끊기면 `속도: 수신 중단`으로 표시된다.

## 구조

```
docker/Dockerfile      humble-desktop + rqt-reconfigure + rqt-plot + cyclonedds + PyQt5 + 한글폰트
docker-compose.yml     host net + X11 + rqt_home bind-mount
rqt_home/
  config.env(.example) 현장 설정 (config.env 는 gitignore)
  cyclonedds.unicast.xml.tmpl   DDS peer 템플릿
  launch.sh            컨테이너 공통 런처 — config.env 로 DDS env 세팅 후 명령 exec
  default/             프리셋 (rviz 의 default/*.rviz 와 동일 위치 개념)
    rqt / rqt-reconfigure / rqt-anchor / rqt-cmd_vel-plot
    anchor_tune_gui.py anchor 커스텀 튜너 GUI
lkt-rqt                호스트 런처 (Wi-Fi→컨테이너→docker exec default/<PRESET>)
completion/lkt-rqt.bash
```

## 자동완성 (선택)

```bash
echo 'source /home/bds0619/leekt/personal_repo/lkt-rqt/completion/lkt-rqt.bash' >> ~/.bashrc
```
