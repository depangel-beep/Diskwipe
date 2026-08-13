import os
import json
from datetime import datetime
import sys
import configparser
import urllib.request

# PDF 생성을 위한 새로운 모듈 임포트
# from certificate_generator import generate_pdf_certificate # 서버에서 생성하므로 주석 처리

SESSION_FILE = "session.json"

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

def get_application_path():
    """실행 파일(.py 또는 .exe)이 위치한 디렉터리 경로를 반환합니다."""
    if getattr(sys, 'frozen', False):
        # PyInstaller로 빌드된 .exe 파일일 경우
        return os.path.dirname(sys.executable)
    else:
        # 일반 .py 스크립트로 실행될 경우
        return os.path.dirname(os.path.abspath(__file__))

def send_request(url, data):
    """서버에 POST 요청을 보냅니다."""
    try:
        req = urllib.request.Request(url)
        req.add_header('Content-Type', 'application/json; charset=utf-8')
        jsondata = json.dumps(data)
        jsondataasbytes = jsondata.encode('utf-8')
        req.add_header('Content-Length', len(jsondataasbytes))
        
        print(f"  - 서버로 데이터 전송 중... ({url})")
        response = urllib.request.urlopen(req, jsondataasbytes, timeout=15)
        print("  - 서버 응답 성공.")
        return json.loads(response.read().decode('utf-8'))
    except Exception as e:
        print(f"[오류] 서버 통신 실패: {e}")
        return None

def main():
    print("="*50)
    print("== Step 2: End Wipe Session ==")
    print("="*50)

    server_url = get_server_url()
    if not server_url:
        print("[경고] 서버 URL을 찾을 수 없어 작업 완료 보고를 건너뜁니다.")
        # 서버 통신 실패해도 로컬 파일은 정리하도록 계속 진행
    
    print("1. 로컬 세션 파일을 읽습니다...")
    session_path = os.path.join(get_application_path(), SESSION_FILE)
    if not os.path.exists(session_path):
        print(f"[오류] 세션 파일 '{SESSION_FILE}'을 찾을 수 없습니다.")
        print("       먼저 'start_wipe.py'를 실행해주세요.")
        input("아무 키나 눌러 종료하세요...")
        return

    with open(session_path, 'r', encoding='utf-8') as f:
        session_data = json.load(f)

    end_time = datetime.now()

    # 2. 서버에 Wiping PDF 삭제 및 작업 완료 보고
    if server_url:
        print("\n2. 서버에서 진행 중(Wiping) PDF를 삭제하고 완료 PDF 생성을 요청합니다...")
        
        # Wiping PDF 삭제 요청 (start_time과 pc_serial을 이용)
        delete_payload = {
            'pc_serial': session_data.get('pc_serial'),
            'start_time': session_data.get('start_time'),
            'pc_model': session_data.get('pc_model')
        }
        del_result = send_request(f"{server_url}/api/delete_wiping_certificate", delete_payload)
        if del_result and del_result.get('status') == 'success':
            print("  - Wiping PDF 삭제 완료.")
        else:
            print("  - Wiping PDF 삭제 건너뜀 (이미 없거나 실패).")

    end_payload = {
        **session_data,
        'end_time': end_time.isoformat(),
        'message': "Wipe process completed successfully."
    }
    
    if server_url:
        if not send_request(f"{server_url}/api/create_certificate", end_payload):
            print("[경고] 서버에 작업 완료를 보고하지 못했습니다.")
    
    # 3. 세션 파일 삭제
    try:
        os.remove(session_path)
        print(f"\n3. 사용된 로컬 세션 파일 '{SESSION_FILE}'을 삭제했습니다.")
    except OSError as e:
        print(f"[오류] 세션 파일 삭제 실패: {e}")

    print("\n종료 단계가 완료되었습니다.")

if __name__ == '__main__':
    main()
    