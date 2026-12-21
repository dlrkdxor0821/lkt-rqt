"""Run inside Jetson-004 Web Viz. stdout is a private pipe to the rqt process."""
import http.client
import json
import os
import sys


def login():
    api = http.client.HTTPConnection('127.0.0.1', 8888, timeout=3)
    try:
        credentials = dict(username=os.environ['ADMIN_USERNAME'], password=os.environ['ADMIN_PASSWORD'])
        api.request('POST', '/api/v1/auth/login', json.dumps(credentials).encode(),
                    {'Content-Type': 'application/json'})
        response = api.getresponse()
        if response.status != 200:
            return None
        data = json.loads(response.read(65536))
        if not isinstance(data, dict) or 'ROBOT_ADMIN' not in (data.get('roles') or []):
            return None
        token = data.get('access_token')
        if isinstance(token, str) and token.isascii() and token.isprintable() and 0 < len(token) < 8192:
            return token
    finally:
        api.close()


if __name__ == '__main__':
    if sys.stdout.isatty():
        sys.exit('Run through the crosswalk launcher.')
    try:
        token = login()
    except (OSError, http.client.HTTPException, KeyError, ValueError, TypeError):
        token = None
    if token:
        print(token)
