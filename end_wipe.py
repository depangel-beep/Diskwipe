import json
import os
from datetime import datetime

from client_common import SESSION_FILE, get_application_path, get_server_url, send_request


def main():
    print("=" * 50)
    print("== Step 2: End Wipe Session ==")
    print("=" * 50)

    server_url = get_server_url()
    if not server_url:
        print("[경고] 서버 URL을 찾을 수 없어 작업 완료 보고를 건너뜁니다.")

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
    end_payload = {
        **session_data,
        'end_time': end_time.isoformat(),
        'message': "Wipe process completed successfully."
    }

    if not server_url:
        print(f"[경고] 서버 URL이 없어 '{SESSION_FILE}'을 삭제하지 않고 유지합니다.")
        return

    print("\n2. 서버에 완료 PDF 생성을 요청합니다...")
    create_result = send_request(f"{server_url}/api/create_certificate", end_payload)
    if not create_result or create_result.get('status') != 'success':
        print(f"[경고] 완료 PDF 생성에 실패했습니다. 재시도를 위해 '{SESSION_FILE}'을 유지합니다.")
        return

    # 완료 PDF가 정상 생성된 뒤에만 Wiping PDF와 로컬 세션 파일을 정리한다.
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

    try:
        os.remove(session_path)
        print(f"\n3. 사용된 로컬 세션 파일 '{SESSION_FILE}'을 삭제했습니다.")
    except OSError as e:
        print(f"[오류] 세션 파일 삭제 실패: {e}")

    print("\n종료 단계가 완료되었습니다.")


if __name__ == '__main__':
    main()
