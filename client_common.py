import configparser
import json
import os
import sys
import urllib.request

SESSION_FILE = "session.json"


def get_application_path():
    """실행 파일(.py 또는 .exe)이 위치한 디렉터리 경로를 반환합니다."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_server_url():
    """server.ini 파일에서 서버 URL을 읽어옵니다."""
    try:
        config = configparser.ConfigParser()
        config_path = os.path.join(get_application_path(), 'server.ini')
        if not os.path.exists(config_path):
            print("[오류] 'server.ini' 파일을 찾을 수 없습니다.")
            print("       실행 파일과 같은 경로에 다음 내용으로 파일을 생성해주세요:")
            print("       [server]\n       url = http://your-server-ip:5000")
            return None

        config.read(config_path, encoding='utf-8')
        return config.get('server', 'url')
    except Exception as e:
        print(f"[오류] 'server.ini' 파일 읽기 실패: {e}")
        return None


def send_request(url, data):
    """서버에 POST 요청을 보냅니다."""
    try:
        req = urllib.request.Request(url)
        req.add_header('Content-Type', 'application/json; charset=utf-8')
        jsondataasbytes = json.dumps(data).encode('utf-8')
        req.add_header('Content-Length', len(jsondataasbytes))

        print(f"  - 서버로 데이터 전송 중... ({url})")
        response = urllib.request.urlopen(req, jsondataasbytes, timeout=15)
        print("  - 서버 응답 성공.")
        return json.loads(response.read().decode('utf-8'))
    except Exception as e:
        print(f"[오류] 서버 통신 실패: {e}")
        return None
