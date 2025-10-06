import xml.etree.ElementTree as ET
from xml.dom import minidom
import pymysql
from getpass import getpass
import sys
import os

def show_existing_users(admin_host, admin_user, admin_password):
    """기존 MySQL 사용자 목록을 보여주는 함수"""
    try:
        conn = pymysql.connect(
            host=admin_host,
            user=admin_user,
            password=admin_password,
            cursorclass=pymysql.cursors.DictCursor
        )
        
        with conn.cursor() as cursor:
            cursor.execute("SELECT User, Host FROM mysql.user WHERE User NOT IN ('mysql.session', 'mysql.sys') ORDER BY User, Host")
            users = cursor.fetchall()
            
            print(f"\n현재 MySQL 사용자 목록:")
            print("-" * 30)
            for user in users:
                print(f"  {user['User']}@{user['Host']}")
        
        conn.close()
        return True
    except Exception as e:
        print(f"사용자 목록 조회 실패: {e}")
        return False

def get_mysql_admin_info():
    """MySQL 관리자 계정 정보를 입력받습니다."""
    print("\n1. MySQL 관리자 계정 정보")
    admin_host = input("MySQL 서버 호스트 [localhost]: ") or "localhost"
    admin_user = input("MySQL 관리자 사용자명 [root]: ") or "root"
    admin_password = getpass(f"MySQL '{admin_user}' 비밀번호: ")
    return admin_host, admin_user, admin_password

def create_db_xml():
    """사용자로부터 데이터베이스 연결 정보를 입력받아 db.xml 파일을 생성합니다."""
    print("\n2. 애플리케이션 데이터베이스 설정")
    print("기본값을 사용하려면 각 항목에서 Enter를 누르세요.")

    host = input("데이터베이스 호스트 [localhost]: ") or "localhost"
    user = input("애플리케이션 DB 사용자 이름 [pxe_user]: ") or "pxe_user"
    password = getpass("애플리케이션 DB 사용자 비밀번호: ")
    database = input("데이터베이스 이름 [pxe_format_log]: ") or "pxe_format_log"

    # XML 구조 생성
    root = ET.Element("database")
    ET.SubElement(root, "host").text = host
    ET.SubElement(root, "user").text = user
    ET.SubElement(root, "password").text = password
    ET.SubElement(root, "database").text = database

    # 예쁘게 포맷된 XML 문자열 생성
    rough_string = ET.tostring(root, 'utf-8')
    reparsed = minidom.parseString(rough_string)
    pretty_xml_as_string = reparsed.toprettyxml(indent="    ")

    try:
        with open("db.xml", "w", encoding="utf-8") as f:
            f.write(pretty_xml_as_string)
        print("✓ 'db.xml' 파일이 생성되었습니다.")
        return {'host': host, 'user': user, 'password': password, 'database': database}
    except IOError as e:
        print(f"오류: 'db.xml' 파일을 쓸 수 없습니다. {e}")
        return None

def setup_database(db_config, admin_host, admin_user, admin_password):
    """MySQL에 관리자 계정으로 접속하여 데이터베이스와 사용자를 생성하고 권한을 부여합니다."""
    try:
        print(f"\n3. MySQL 서버 '{admin_host}'에 연결 중...")
        
        # MySQL 서버에 연결
        conn = pymysql.connect(
            host=admin_host,
            user=admin_user,
            password=admin_password,
            cursorclass=pymysql.cursors.DictCursor
        )
        print(f"✓ MySQL에 '{admin_user}'로 연결되었습니다.")

        with conn.cursor() as cursor:
            # 데이터베이스 생성
            print(f"데이터베이스 '{db_config['database']}' 생성 중...")
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{db_config['database']}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
            print("✓ 데이터베이스가 생성되었습니다.")

            # 사용자 생성 및 권한 부여
            print(f"사용자 '{db_config['user']}'@'localhost' 생성 중...")
            cursor.execute(f"CREATE USER IF NOT EXISTS '{db_config['user']}'@'localhost' IDENTIFIED BY '{db_config['password']}';")
            print("✓ 사용자가 생성되었습니다.")
            
            print("권한 부여 중...")
            cursor.execute(f"GRANT ALL PRIVILEGES ON `{db_config['database']}`.* TO '{db_config['user']}'@'localhost';")
            cursor.execute("FLUSH PRIVILEGES;")
            print("✓ 권한이 부여되고 적용되었습니다.")
            
            # 생성된 사용자 확인
            cursor.execute(f"SELECT User, Host FROM mysql.user WHERE User = '{db_config['user']}'")
            users = cursor.fetchall()
            print(f"\n생성된 사용자:")
            for user in users:
                print(f"  - {user['User']}@{user['Host']}")

        conn.close()
        return True

    except pymysql.err.OperationalError as e:
        error_code, error_message = e.args
        print(f"\n[오류] MySQL 연결 실패: {error_message}")
        if error_code == 1045:
            print("관리자 계정의 비밀번호가 올바른지 확인해주세요.")
        elif error_code == 2003:
            print("MySQL 서버가 실행 중인지 확인해주세요.")
        return False
    except pymysql.err.ProgrammingError as e:
        error_code, error_message = e.args
        print(f"\n[오류] SQL 실행 오류: {error_message}")
        if error_code == 1396:
            print("사용자가 이미 존재합니다. 기존 사용자 권한이 업데이트되었습니다.")
        return False
    except Exception as e:
        print(f"예상치 못한 오류: {e}")
        return False

def create_tables(db_config):
    """Flask 애플리케이션 컨텍스트 내에서 SQLAlchemy 모델에 정의된 테이블을 생성합니다."""
    try:
        print("\n4. 애플리케이션 테이블 생성 중...")
        # app.py에서 필요한 부분만 임포트
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from app import app, db
        
        with app.app_context():
            db.create_all()
            print("✓ 테이블이 성공적으로 생성되었습니다.")
        return True
    except Exception as e:
        print(f"테이블 생성 오류: {e}")
        print("app.py 파일과 데이터베이스 연결 설정을 확인해주세요.")
        return False

def main():
    print("=" * 70)
    print("IT 자산 포맷 로그 관리 시스템 - 완전 자동화 데이터베이스 설정")
    print("=" * 70)
    
    try:
        # 1. MySQL 관리자 계정 정보 입력
        admin_host, admin_user, admin_password = get_mysql_admin_info()
        
        # 기존 사용자 목록 표시
        print("\n기존 MySQL 사용자를 확인합니다...")
        show_existing_users(admin_host, admin_user, admin_password)
        
        # 2. 애플리케이션 DB 설정 파일 생성
        db_config = create_db_xml()
        if not db_config:
            return
        
        # 3. 데이터베이스 및 사용자 생성
        if not setup_database(db_config, admin_host, admin_user, admin_password):
            return
        
        # 4. 테이블 생성
        if create_tables(db_config):
            print("\n" + "=" * 70)
            print("🎉 데이터베이스 설정이 완료되었습니다!")
            print("\n다음 단계:")
            print("  1. sudo systemctl restart apache2")
            print("  2. 웹 브라우저에서 http://localhost 접속")
            print("=" * 70)
        else:
            print("\n⚠️  테이블 생성에 실패했습니다.")
            print("수동으로 'python3 app.py'를 실행해보세요.")
            
    except KeyboardInterrupt:
        print("\n\n❌ 작업이 취소되었습니다.")
    except Exception as e:
        print(f"\n❌ 예상치 못한 오류: {e}")

if __name__ == '__main__':
    main()