"""Feed the crosswalk launcher's private stdin pipe while the panel is open."""
import select
import subprocess
import sys
from pathlib import Path

# Jetson-004 Web Viz issues 24-hour tokens. Leave an hour for connection retries.
RENEW_MS = 23 * 3600 * 1000
RETRY_MS = 60 * 1000


def serve(pipe):
    closed = select.poll()
    closed.register(pipe, select.POLLERR | select.POLLHUP)
    script = Path(__file__).with_name('webviz_session.py').read_bytes()
    first = True
    while not closed.poll(0):
        try:
            token = subprocess.check_output(
                ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                 '-o', 'ConnectTimeout=4', 'jetson@100.67.230.85', 'docker', 'exec',
                 '-i', 'lk-web-viz-app', 'python', '-'], input=script, timeout=9).strip()
        except (OSError, subprocess.SubprocessError):
            token = b''
        if token or first:
            pipe.write(token + b'\n')
            pipe.flush()
        if first and not token:
            return
        first = False
        if closed.poll(RENEW_MS if token else RETRY_MS):
            return


if __name__ == '__main__':
    if sys.stdout.isatty():
        sys.exit('Run through the crosswalk launcher.')
    serve(sys.stdout.buffer)
