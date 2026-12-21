import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rqt_home' / 'outdoor'))
import webviz_session  # noqa: E402


@pytest.mark.parametrize('status,roles,token,expected', [
    (200, ['ROBOT_ADMIN'], 'example', 'example'),
    (401, ['ROBOT_ADMIN'], 'example', None),
    (200, [], 'example', None),
    (200, ['ROBOT_ADMIN'], 'bad\nheader', None),
])
def test_login_only_returns_valid_admin_session(monkeypatch, status, roles, token, expected):
    monkeypatch.setenv('ADMIN_USERNAME', 'test-user')
    monkeypatch.setenv('ADMIN_PASSWORD', 'test-password')
    api = Mock()
    response = api.getresponse.return_value
    response.status = status
    response.read.return_value = json.dumps(dict(roles=roles, access_token=token)).encode()
    monkeypatch.setattr(webviz_session.http.client, 'HTTPConnection', lambda *a, **kw: api)
    assert webviz_session.login() == expected
    api.request.assert_called_once()
    assert api.request.call_args.args[:2] == ('POST', '/api/v1/auth/login')
    api.close.assert_called_once()
