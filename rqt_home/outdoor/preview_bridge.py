"""Forward one private preview stream to a fixed, non-actuating policy replay."""
import os
import socket
import subprocess
import sys


def serve(path):
    os.umask(0o077)
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(path)
        listener.listen(1)
        while True:
            conn, _ = listener.accept()
            with conn:
                subprocess.run([
                    'ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                    '-o', 'ConnectTimeout=4', '-o', 'ServerAliveInterval=5',
                    '-o', 'ServerAliveCountMax=2', 'jetson@10.192.1.3',
                    "docker exec -i -w /data/workspaces/jetson-004-outdoor "
                    "lk_tron_ros2_outdoor bash -c 'source /opt/ros/humble/setup.bash && "
                    "source install/local_setup.bash >/dev/null && "
                    "exec python3 -B -m tron2_bringup.crosswalk_preview'"
                ], stdin=conn, stdout=conn, check=False)


if __name__ == '__main__':
    serve(sys.argv[1])
