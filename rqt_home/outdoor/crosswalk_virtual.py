"""Local ROS 2 verdict source for the RQT walkthrough. No robot session data."""
import json
import os
import sys
import time
import uuid

DOMAIN = 178
TOPIC = '/crosswalk_ai/verdict'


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
        for seq, line in enumerate(sys.stdin, 1):
            stage, paused, sent = map(int, line.split())
            if not 0 <= time.monotonic_ns() - sent < 300_000_000:
                continue
            verdict = '불충족' if paused else '충족' if stage == 3 else '판정 불가'
            data = dict(source='rqt_preview', simulated=True, verdict=verdict,
                        stop_requested=bool(paused), sequence=seq, capture_ns=time.time_ns(),
                        crosswalk_session_id=session, crosswalk_entry_id='preview-entry',
                        crosswalk_phase='CROSSING' if stage == 3 else 'WAITING',
                        mode='signalized')
            pub.publish(String(data=json.dumps(data, ensure_ascii=False)))
            print(verdict, flush=True)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
