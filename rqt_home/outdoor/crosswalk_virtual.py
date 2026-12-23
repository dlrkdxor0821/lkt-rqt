"""Panel-driven verdict source published into the live robot graph.

Inherits the panel's ROS environment (domain and discovery config), so the
verdicts land on the same /crosswalk_ai/verdict path the real AI uses. The
panel gates startup: the real AI publisher must be absent, and frames are
only published while the panel streams a live crossing context (entry,
phase, mode, session) that the robot's verdict validation will accept.
"""
import json
import sys
import time

TOPIC = '/crosswalk_ai/verdict'


def main():
    import rclpy
    from std_msgs.msg import String

    rclpy.init(args=[])
    node = rclpy.create_node('crosswalk_virtual_preview', enable_rosout=False,
                             start_parameter_services=False)
    try:
        pub = node.create_publisher(String, TOPIC, 1)
        for seq, line in enumerate(sys.stdin, 1):
            try:
                req = json.loads(line)
            except ValueError:
                continue
            sent = req.get('sent')
            if type(sent) is not int or not 0 <= time.monotonic_ns() - sent < 300_000_000:
                continue
            entry, phase, mode = req.get('entry'), req.get('phase'), req.get('mode')
            if (not entry or phase not in ('WAITING', 'CROSSING')
                    or mode not in ('signalized', 'unsignalized')):
                print(f'{sent} 세션 대기', flush=True)
                continue
            grant, lidar = bool(req.get('grant')), bool(req.get('lidar'))
            blocked = bool(req.get('side'))
            verdict = '불충족' if blocked or lidar else '충족' if grant else '판정 불가'
            clear = not (blocked or lidar)
            data = dict(source='rqt_preview', simulated=True, verdict=verdict,
                        manual_grant=grant, lidar_stop=lidar,
                        lateral_blocked=blocked,
                        front_vehicle_blocked=False, crowd_blocked=False, glass_blocked=False,
                        lidar_available=True, stop_requested=bool(lidar or blocked),
                        midcross_traffic_available=True, midcross_traffic_clear=clear,
                        sequence=seq, capture_ns=time.time_ns(),
                        crosswalk_session_id=req.get('session') or 'preview',
                        crosswalk_entry_id=entry, crosswalk_phase=phase, mode=mode)
            pub.publish(String(data=json.dumps(data, ensure_ascii=False)))
            print(f'{sent} {verdict}', flush=True)
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
