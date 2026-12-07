# lkt-rqt — 로봇(humble) 파라미터를 CycloneDDS unicast 로 라이브 튜닝하는 dockerized rqt.
# 호스트 distro(jazzy 등) 와 무관하게 컨테이너는 humble 로 고정 → 로봇과 타입/DDS 완전 호환.
# (lkt-rviz 와 동일 운영 방식: 장수 컨테이너 + host 런처가 docker exec)
FROM osrf/ros:humble-desktop

SHELL ["/bin/bash", "-c"]

# 런타임: ping/envsubst(gettext-base)/cyclone/rqt_reconfigure/PyQt5 + 한글 폰트 + GL
RUN apt-get update && apt-get install -y --no-install-recommends \
      nano less iputils-ping gettext-base \
      fonts-nanum fonts-noto-cjk \
      libgl1-mesa-dri mesa-utils \
      ros-humble-rmw-cyclonedds-cpp \
      ros-humble-rqt \
      ros-humble-rqt-common-plugins \
      ros-humble-rqt-reconfigure \
      ros-humble-rqt-plot \
      python3-pyqt5 \
    && rm -rf /var/lib/apt/lists/*

# Build the robot wire interfaces for this image's CPU architecture.
COPY docker/lk_robot_msgs/ /tmp/rqt-interfaces/src/lk_robot_msgs/
RUN source /opt/ros/humble/setup.bash \
    && cd /tmp/rqt-interfaces \
    && colcon build --merge-install --install-base /opt/lkt-rqt-interfaces --cmake-args -DBUILD_TESTING=OFF \
    && cd / && rm -rf /tmp/rqt-interfaces

COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

WORKDIR /root/rqt
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
# 장수 컨테이너로 띄워두고 host 런처가 docker exec 로 rqt 실행
CMD ["sleep", "infinity"]
