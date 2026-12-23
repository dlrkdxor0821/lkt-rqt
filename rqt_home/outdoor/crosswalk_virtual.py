"""Local ROS 2 verdict source for the RQT walkthrough. No robot session data."""
import json
import os
import socket
import sys
import time
import uuid

DOMAIN = 178
TOPIC = '/crosswalk_ai/verdict'


def evaluate(stream, frame):
    stream.write((json.dumps(frame) + '\n').encode())
    result = stream.readline(64).decode().strip()
    if result not in ('MOVE', 'TURN', 'HOLD', 'COMPLETE', 'INVALID'):
        raise ValueError('no replay response')
    return result


def main():
    # Do not inherit robot peers, discovery servers, topic remaps or launch arguments.
    for key in list(os.environ):
        if key.startswith(('ROS_', 'RMW_', 'CYCLONEDDS_', 'FASTDDS_', 'FASTRTPS_')):
            del os.environ[key]
    os.environ.update(ROS_LOCALHOST_ONLY='1', ROS_DOMAIN_ID=str(DOMAIN),
                      RMW_IMPLEMENTATION='rmw_fastrtps_cpp')
    import rclpy
    from std_msgs.msg import String

    rclpy.init(args=[], domain_id=DOMAIN)
    node = rclpy.create_node('crosswalk_virtual_preview', enable_rosout=False,
                             start_parameter_services=False)
    try:
        if node.context.get_domain_id() != DOMAIN:
            raise RuntimeError('Unexpected preview domain')
        pub = node.create_publisher(String, TOPIC, 1)
        session = 'preview-' + uuid.uuid4().hex
        path = os.getenv('CROSSWALK_PREVIEW')
        stream = None
        if path:
            connection = socket.socket(socket.AF_UNIX)
            connection.settimeout(6)
            connection.connect(path)
            stream = connection.makefile('rwb', buffering=0)
        for seq, line in enumerate(sys.stdin, 1):
            stage, grant, lidar, side, ignore, sent = map(int, line.split())
            if not 0 <= time.monotonic_ns() - sent < 300_000_000:
                continue
            blocked = bool(side and not ignore)
            verdict = '불충족' if blocked or lidar else '충족' if grant else '판정 불가'
            data = dict(source='rqt_preview', simulated=True, verdict=verdict,
                        preview_step=stage, manual_grant=bool(grant), lidar_stop=bool(lidar),
                        lateral_blocked=blocked, lateral_ignore=bool(ignore),
                        stop_requested=bool(lidar or blocked), sequence=seq, capture_ns=time.time_ns(),
                        crosswalk_session_id=session, crosswalk_entry_id='preview-entry',
                        crosswalk_phase='WAITING',
                        mode='signalized')
            pub.publish(String(data=json.dumps(data, ensure_ascii=False)))
            result = evaluate(stream, data) if stream else 'LOCAL'
            print(f'{seq} {verdict} {result} {sent}', flush=True)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
