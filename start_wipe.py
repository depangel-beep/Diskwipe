import subprocess
import os
import json
import urllib.request
from datetime import datetime
import locale
import sys
import configparser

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
        url = config.get('server', 'url')
        return url
    except Exception as e:
        print(f"[오류] 'server.ini' 파일 읽기 실패: {e}")
        return None

def run_command(command, use_powershell=False):
    """주어진 명령어를 실행하고 결과를 텍스트로 반환합니다."""
    try:
        if use_powershell:
            full_command = f'powershell -Command "{command} | ConvertTo-Json -Compress"'
        else:
            full_command = command

        result = subprocess.run(
            full_command, capture_output=True, text=True,
            encoding='cp949', check=True, shell=True
        )
        return result.stdout.strip()
    except (FileNotFoundError, subprocess.CalledProcessError) as e:
        print(f"[오류] 명령어 실행 실패: {e.cmd if hasattr(e, 'cmd') else command}")
        return ""

def get_system_info():
    """WMIC을 사용하여 시스템 정보를 수집합니다."""
    print("1. PC 정보 수집 중...")
    info = {}
    try:
        # 제조사, 모델명
        manufacturer = run_command('wmic computersystem get Manufacturer /value').strip()
        model = run_command('wmic computersystem get Model /value').strip()
        
        if manufacturer:
            info['pc_manufacturer'] = manufacturer.split('=')[1].strip() if '=' in manufacturer else 'N/A'
        if model:
            info['pc_model'] = model.split('=')[1].strip() if '=' in model else 'N/A'

        # 시리얼 번호
        serial = run_command('wmic bios get SerialNumber /value').strip()
        if serial:
            info['pc_serial'] = serial.split('=')[1].strip() if '=' in serial else 'N/A'
            
    except Exception as e:
        print(f"  - WMIC로 PC 정보 수집 중 오류 발생: {e}")
    
    print("  - PC 정보 수집 완료.")
    return info

def parse_disks_from_wmic():
    """WMIC을 사용하여 디스크 목록을 가져옵니다."""
    # index 0번 디스크의 정보만 직접 가져오도록 수정
    try:
        disk_output = run_command('wmic diskdrive where index=0 get Index,Manufacturer,Model,SerialNumber /format:list')

        if not disk_output:
            print("[오류] WMIC로 디스크(index=0) 정보를 가져올 수 없습니다.")
            return None

        disk_info = {}
        for line in disk_output.strip().split('\n'):
            if '=' in line:
                key, value = line.split('=', 1)
                disk_info[key.strip()] = value.strip()

        return {
            'index': disk_info.get('Index', '0'),
            'disk_manufacturer': disk_info.get('Manufacturer', 'N/A'),
            'disk_model': disk_info.get('Model', 'N/A'),
            'disk_serial': disk_info.get('SerialNumber', 'N/A')
        }
    except Exception as e:
        print(f"[오류] WMIC로 디스크 정보 수집 실패: {e}")
        return None

def get_disk_info():
    """디스크 정보를 수집하고 사용자에게 선택을 요청합니다."""
    print("\n2. 디스크 정보 자동 선택")
    try:
        disks = parse_disks_from_wmic()

        if not disks or disks.get('index') != '0':
            print("  - 삭제할 첫 번째 디스크(index 0)를 찾을 수 없습니다.")
            return None
        selected_disk = disks

        print(f"  - 자동 선택된 디스크: 인덱스 {selected_disk['index']}, 모델: {selected_disk['disk_model']}")
        return selected_disk

    except Exception as e:
        print(f"  - 디스크 정보 수집 중 오류 발생: {e}")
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
        response = urllib.request.urlopen(req, jsondataasbytes)
        print("  - 서버 응답 성공.")
        return json.loads(response.read().decode('utf-8'))
    except Exception as e:
        print(f"[오류] 서버 통신 실패: {e}")
        return None

def main():
    print("="*50)
    print("== Step 1: Start Wipe Session ==")
    print("="*50)

    server_url = get_server_url()
    if not server_url:
        input("아무 키나 눌러 종료하세요...")
        return

    system_info = get_system_info()
    selected_disk = get_disk_info()

    if not selected_disk:
        print("\n작업을 종료합니다.")
        input("아무 키나 눌러 종료하세요...")
        return

    start_time = datetime.now()
    
    # 서버에 보낼 데이터 (Payload)
    start_payload = {
        **system_info,
        **selected_disk,
        'mac_address': system_info.get('pc_serial'), # MAC 대신 시리얼을 고유 ID로 사용
        'start_time': start_time.isoformat(),
        'wipe_method': "3 Passes DiskWipe",
        'message': f"Wipe started on disk {selected_disk['index']} with SDelete64."
    }
    
    # 로컬 세션 파일에 저장할 데이터
    session_data = {
        'pc_serial': system_info.get('pc_serial'),
        'start_time': start_time.isoformat(),
        'pc_manufacturer': system_info.get('pc_manufacturer'),
        'pc_model': system_info.get('pc_model'),
        'disk_manufacturer': selected_disk.get('disk_manufacturer'),
        'disk_model': selected_disk.get('disk_model'),
        'disk_serial': selected_disk.get('disk_serial'),
        'wipe_method': "3 Passes DiskWipe"
    }

    # 1. 서버에 작업 시작 보고
    print("\n3. 서버에 작업 시작을 보고합니다...")
    if not send_request(f"{server_url}/api/start_wipe", start_payload):
        print("[경고] 서버에 작업 시작을 보고하지 못했습니다. 로컬에만 기록됩니다.")

    # 2. 로컬에 세션 정보 저장 (XML 대신 JSON 사용)
    try:
        session_path = os.path.join(get_application_path(), SESSION_FILE)
        with open(session_path, 'w', encoding='utf-8') as f:
            json.dump(session_data, f, indent=4)
        print(f"\n4. 세션 정보가 '{SESSION_FILE}' 파일에 저장되었습니다.")
    except Exception as e:
        print(f"[오류] '{SESSION_FILE}' 파일 저장 실패: {e}")

    print("\n시작 단계가 완료되었습니다.")

if __name__ == '__main__':
    main()