#!/usr/bin/env bash
# lkt-rqt 컨테이너 내부 공통 런처 — DDS/도메인 env 세팅 후 전달받은 명령 실행.
#   config.env 의 ROS_DOMAIN_ID / ROBOT_IP(unicast peer) 로 로봇 param 서비스에 직접 붙는다.
#   호출자(docker exec -e …)가 준 ROS_DOMAIN_ID/ROBOT_IP 가 config.env 기본값보다 우선.
# 사용(컨테이너): launch.sh ros2 run rqt_reconfigure rqt_reconfigure
#               launch.sh python3 /root/rqt/anchor_tune_gui.py
set -euo pipefail

RQT_HOME="/root/rqt"
CONF="$RQT_HOME/config.env"
TMPL="$RQT_HOME/cyclonedds.unicast.xml.tmpl"
GEN="$RQT_HOME/.generated/cyclonedds.xml"

[ -f "$CONF" ] || { echo "[lkt-rqt] config.env 없음: $CONF (config.env.example 복사)" >&2; exit 2; }
[ -f "$TMPL" ] || { echo "[lkt-rqt] DDS 템플릿 없음: $TMPL" >&2; exit 2; }
[ "$#" -ge 1 ] || { echo "[lkt-rqt] 실행할 명령이 없음" >&2; exit 2; }

_EXT_DOMAIN="${ROS_DOMAIN_ID:-}"
_EXT_ROBOT_IP="${ROBOT_IP:-}"
set -a; # shellcheck disable=SC1090
source "$CONF"; set +a
[ -n "$_EXT_DOMAIN" ]   && ROS_DOMAIN_ID="$_EXT_DOMAIN"
[ -n "$_EXT_ROBOT_IP" ] && ROBOT_IP="$_EXT_ROBOT_IP"
: "${ROS_DOMAIN_ID:?config.env 에 ROS_DOMAIN_ID 필요}"
: "${ROBOT_IP:?config.env 에 ROBOT_IP 필요}"
: "${LAPTOP_IFACE:=wlo1}"

mkdir -p "$(dirname "$GEN")"
export ROBOT_IP LAPTOP_IFACE
envsubst '${ROBOT_IP} ${LAPTOP_IFACE}' < "$TMPL" > "$GEN"

export ROS_DOMAIN_ID ROS_LOCALHOST_ONLY=0
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export CYCLONEDDS_URI="file://$GEN"
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${LKT_XAUTHORITY:-/dev/null}"
export QT_X11_NO_MITSHM=1

set +u
# shellcheck disable=SC1091
source /opt/ros/humble/setup.bash
set -u

echo "[lkt-rqt] domain=$ROS_DOMAIN_ID  peer=$ROBOT_IP  iface=$LAPTOP_IFACE"
echo "[lkt-rqt] CYCLONEDDS_URI=$CYCLONEDDS_URI"
exec "$@"
