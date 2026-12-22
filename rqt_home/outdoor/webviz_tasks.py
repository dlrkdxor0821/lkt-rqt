"""Saved TRON2 missions over the same private Web Viz connection as rqt controls."""
import json
import re
from http.client import HTTPException

ROBOT = 'LKR-T2-001'
TOPIC = 'robot/task/' + ROBOT


class Tasks:
    def __init__(self, connection, token):
        self.connection = connection
        self.headers = {'Authorization': 'Bearer ' + token}

    def request(self, method, path):
        api = self.connection('localhost')
        try:
            api.request(method, '/api/v1/tasks' + path, headers=self.headers)
            if '/cancel?' in path:
                # The server waits for the robot acknowledgement after MQTT retries.
                api.sock.settimeout(12)
            response = api.getresponse()
            data = json.loads(response.read(4 * 1024 * 1024))
            if not isinstance(data, dict):
                raise ValueError('응답 형식 오류')
            if response.status != 200:
                detail = data.get('detail')
                if response.status in (401, 403):
                    raise PermissionError('Web Viz에 다시 로그인하세요')
                raise ValueError(detail if isinstance(detail, str) else f'HTTP {response.status}')
            return data
        finally:
            api.close()

    def listing(self):
        rows = self.request('GET', '?robot_type=tron2')['tasks']
        return [t for t in rows if t.get('robot_type') == 'tron2'
                and re.fullmatch(r'[A-Za-z0-9_-]+', t['id'])]

    def preview(self, task):
        tid = task['id']
        if not re.fullmatch(r'[A-Za-z0-9_-]+', tid):
            raise ValueError('미션 ID 오류')
        preview = self.request('GET', f'/{tid}/preview-publish')
        payload = preview['payload'].copy()
        if (preview.get('task_id') != tid or payload.get('task_id') != tid
                or preview.get('robot_type') != 'tron2' or preview.get('robot_id') != ROBOT
                or payload.get('robot_id') != ROBOT or preview.get('topic') != TOPIC):
            raise ValueError('미션 ID 또는 FULL 전송 대상 불일치')
        if not payload.get('steps'):
            raise ValueError('실행할 스텝이 없습니다')
        payload.pop('issued_at', None)
        return payload

    def start(self, task, confirmed):
        if self.preview(task) != confirmed:
            raise ValueError('미션이 변경됐습니다. 새로고침 후 다시 확인하세요')
        try:
            run = self.request('POST', '/' + task['id'] + '/start')
            if run.get('id') and run.get('task_id') == task['id']:
                return run['id']
        except PermissionError:
            raise
        except (HTTPException, OSError, json.JSONDecodeError):
            pass
        raise RuntimeError('실행 응답 미확인 · 재전송 전 Web Viz 실행 이력을 확인하세요')

    def lookup_run(self, rid):
        if not re.fullmatch(r'[A-Za-z0-9_-]+', rid):
            raise ValueError('실행 ID 오류')
        run = self.request('GET', '/runs/' + rid)
        tid = run.get('task_id')
        if (run.get('id') != rid or not isinstance(tid, str)
                or not re.fullmatch(r'[A-Za-z0-9_-]+', tid)
                or run.get('status') not in ('running', 'pending', 'paused')):
            raise ValueError('실행 중인 Web Viz 작업을 확인할 수 없습니다')
        return run

    def cancel(self, run, live_id):
        rid, tid = run['id'], run['task_id']
        self.preview({'id': tid})  # Validate the robot and broker route before a global CANCEL.
        if not re.fullmatch(r'[A-Za-z0-9_-]+', rid) or live_id() != rid:
            raise ValueError('로봇 작업 변경 또는 상태 수신 지연 · 전송하지 않음')
        try:
            reply = self.request('POST', f'/{tid}/cancel?run_id={rid}')
            if (reply.get('success') is True and reply.get('confirmed') is True
                    and reply.get('task_id') == tid and reply.get('run_id') == rid):
                return rid
        except PermissionError:
            raise
        except (HTTPException, OSError, json.JSONDecodeError):
            pass
        raise RuntimeError('취소 응답 미확인 · Web Viz와 로봇 상태를 확인하세요')
