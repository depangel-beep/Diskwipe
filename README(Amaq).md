# IT 자산 포맷 로그 관리 시스템

## 📋 프로젝트 개요
이 시스템은 **Windows Server 2025 DHCP/WDS**와 **Ubuntu Server MySQL/Apache** 환경에서 다수의 PC에 대한 디스크 삭제(Wipe) 작업을 자동화하고 관리하는 중앙 집중형 솔루션입니다.

## 🏗️ 시스템 아키텍처

```
┌─────────────────────┐    ┌─────────────────────┐    ┌─────────────────────┐
│   Windows Server    │    │   Ubuntu Server     │    │   Client PCs        │
│      2025           │    │                     │    │   (Windows PE)      │
├─────────────────────┤    ├─────────────────────┤    ├─────────────────────┤
│ • DHCP Server       │◄──►│ • MySQL Database    │◄──►│ • start_wipe.py     │
│ • WDS (PXE Boot)    │    │ • Apache2 + Flask   │    │ • end_wipe.py       │
│ • TFTP Server       │    │ • PDF 인증서 생성   │    │ • 디스크 삭제 도구  │
└─────────────────────┘    └─────────────────────┘    └─────────────────────┘
```

## 📁 프로젝트 파일 구조

```
itformatlog/
├── 📄 서버 핵심 파일
│   ├── app.py                    # Flask 웹 애플리케이션 (메인 서버)
│   ├── app.wsgi                  # Apache WSGI 설정 파일
│   ├── setup_database.py         # 데이터베이스 통합 설정 스크립트
│   ├── requirements.txt          # Python 라이브러리 목록
│   ├── db.xml                    # 데이터베이스 연결 설정 (자동 생성)
│   └── server.ini                # 서버 URL 설정
│
├── 📄 클라이언트 스크립트
│   ├── start_wipe.py             # 작업 시작 시 실행 (PC 정보 수집 및 서버 보고)
│   ├── end_wipe.py               # 작업 완료 시 실행 (완료 보고 및 PDF 생성)
│   └── wipe_standalone_win.py    # 독립 실행형 디스크 삭제 도구
│
├── 🎨 웹 인터페이스
│   ├── template/
│   │   ├── layout.html           # 기본 레이아웃 템플릿
│   │   ├── index.html            # 메인 대시보드
│   │   ├── logs.html             # 작업 로그 조회 페이지
│   │   ├── search_certificate.html # 인증서 검색 페이지
│   │   └── welcome.html          # 환영 페이지
│   └── static/
│       ├── css/tailwind.css      # CSS 스타일시트
│       ├── js/alpine.min.js      # JavaScript 라이브러리
│       └── logo.png              # 로고 이미지
│
└── 📄 설정 파일
    ├── README.md                 # 기존 README (SystemRescue 기반)
    └── README(Amaq).md          # 이 파일 (Windows Server 2025 기반)
```

## 🔧 주요 파일 역할

### 서버 측 파일

| 파일명 | 역할 | 설명 |
|--------|------|------|
| `app.py` | 메인 웹 서버 | Flask 기반 웹 애플리케이션, API 엔드포인트, PDF 생성 |
| `setup_database.py` | DB 통합 설정 | 설정 파일 생성 + 데이터베이스 및 테이블 자동 생성 |
| `app.wsgi` | Apache 연동 | Apache와 Flask 애플리케이션 연결 |

### 클라이언트 측 파일

| 파일명 | 역할 | 설명 |
|--------|------|------|
| `start_wipe.py` | 작업 시작 | PC 하드웨어 정보 수집 후 서버에 작업 시작 보고 |
| `end_wipe.py` | 작업 완료 | 서버에 완료 보고 및 로컬 PDF 인증서 생성 |
| `wipe_standalone_win.py` | 독립 실행 | 서버 연동 없이 단독으로 디스크 삭제 수행 |

### 설정 파일

| 파일명 | 역할 | 설명 |
|--------|------|------|
| `db.xml` | DB 연결 정보 | MySQL 접속을 위한 호스트, 사용자, 비밀번호 |
| `server.ini` | 서버 URL | 클라이언트가 접속할 서버 주소 |
| `requirements.txt` | 의존성 | 필요한 Python 라이브러리 목록 |

## 🖥️ 서버 설치 가이드

### 1️⃣ Windows Server 2025 설정 (DHCP/WDS)

#### DHCP 서버 설치 및 설정

1. **서버 관리자**에서 **역할 및 기능 추가** 선택
2. **DHCP 서버** 역할 설치
3. DHCP 관리 콘솔에서 새 범위 생성:
   ```
   범위 이름: PXE-Clients
   IP 범위: 192.168.10.100 - 192.168.10.200
   서브넷 마스크: 255.255.255.0
   게이트웨이: 192.168.10.1
   ```

4. **범위 옵션** 설정:
   - 옵션 66 (부트 서버 호스트 이름): `192.168.10.10` (Ubuntu 서버 IP)
   - 옵션 67 (부트파일 이름): `pxelinux.0`

#### WDS (Windows Deployment Services) 설정

1. **서버 관리자**에서 **WDS** 역할 설치
2. WDS 관리 콘솔에서 서버 구성:
   ```
   원격 설치 폴더: C:\RemoteInstall
   PXE 응답 설정: 모든 클라이언트 컴퓨터에 응답
   ```

3. **부트 이미지** 추가:
   - Windows PE 기반 부트 이미지 또는 사용자 정의 이미지 추가

### 2️⃣ Ubuntu Server 설정 (MySQL/Apache)

#### 기본 패키지 설치

```bash
# 시스템 업데이트
sudo apt update && sudo apt upgrade -y

# 필수 패키지 설치
sudo apt install -y apache2 mysql-server python3-pip python3-dev \
                    build-essential libmysqlclient-dev fonts-nanum \
                    libapache2-mod-wsgi-py3 git
```

#### Python 환경 설정

```bash
# 프로젝트 디렉터리 생성
sudo mkdir -p /var/www/itformatlog
cd /var/www/itformatlog

# 프로젝트 파일 복사 (GitHub 또는 파일 전송)
# git clone [repository-url] . 또는 파일 직접 복사

# Python 라이브러리 설치
sudo pip3 install -r requirements.txt
```

#### 데이터베이스 설정

```bash
# 1. MySQL 보안 설정
sudo mysql_secure_installation

# 2. 완전 자동화 데이터베이스 설정
sudo python3 setup_database.py

# 실행 단계:
# - MySQL 관리자 계정 입력 (root 계정)
# - 기존 사용자 목록 표시
# - 애플리케이션 DB 설정 입력
# - 데이터베이스 생성
# - 사용자 생성 및 권한 부여
# - 테이블 자동 생성
```

#### Apache 웹 서버 설정

1. **가상 호스트 설정 파일 생성**:
```bash
sudo nano /etc/apache2/sites-available/itformatlog.conf
```

2. **설정 내용**:
```apache
<VirtualHost *:80>
    ServerName 192.168.10.10
    DocumentRoot /var/www/itformatlog
    
    WSGIDaemonProcess itformatlog python-path=/var/www/itformatlog
    WSGIProcessGroup itformatlog
    WSGIScriptAlias / /var/www/itformatlog/app.wsgi
    
    <Directory /var/www/itformatlog>
        WSGIApplicationGroup %{GLOBAL}
        Require all granted
    </Directory>
    
    # PDF 인증서 다운로드를 위한 별칭
    Alias /certificates /var/www/itformatlog/Certificates
    <Directory /var/www/itformatlog/Certificates>
        Require all granted
    </Directory>
    
    ErrorLog ${APACHE_LOG_DIR}/itformatlog_error.log
    CustomLog ${APACHE_LOG_DIR}/itformatlog_access.log combined
</VirtualHost>
```

3. **사이트 활성화**:
```bash
sudo a2ensite itformatlog.conf
sudo a2dissite 000-default.conf
sudo a2enmod wsgi
sudo systemctl restart apache2
```

#### 권한 설정

```bash
# 웹 서버 권한 설정
sudo chown -R www-data:www-data /var/www/itformatlog
sudo chmod -R 755 /var/www/itformatlog

# PDF 저장 디렉터리 생성
sudo mkdir -p /var/www/itformatlog/Certificates
sudo chown -R www-data:www-data /var/www/itformatlog/Certificates
```

## 🔧 클라이언트 환경 준비

### Windows PE 부팅 이미지 생성

1. **Windows ADK** 설치
2. **Windows PE 이미지** 생성:
```cmd
copype amd64 C:\WinPE_amd64
```

3. **Python 및 스크립트 추가**:
   - Python 3.x 포터블 버전을 이미지에 추가
   - `start_wipe.py`, `end_wipe.py` 스크립트 복사
   - `server.ini` 파일에 서버 IP 설정

4. **자동 실행 설정**:
   - `startnet.cmd`에 스크립트 자동 실행 명령 추가

## 🚀 사용 방법

### 1. 시스템 시작

1. **Ubuntu 서버** 부팅 및 웹 서비스 확인:
```bash
sudo systemctl status apache2
sudo systemctl status mysql
```

2. **Windows Server** DHCP/WDS 서비스 확인

3. **웹 대시보드** 접속: `http://192.168.10.10`

### 2. 클라이언트 PC 작업

1. **PXE 부팅** 설정 후 PC 재시작
2. **자동 부팅** 후 Windows PE 환경 로드
3. **자동 실행**: `start_wipe.py` → 디스크 삭제 → `end_wipe.py`
4. **실시간 모니터링**: 웹 대시보드에서 진행 상황 확인

### 3. 결과 확인

- **실시간 대시보드**: 작업 진행 상황 모니터링
- **작업 로그**: 완료된 작업 내역 조회
- **PDF 인증서**: 개별/대량 다운로드

## 🔍 API 엔드포인트

| 엔드포인트 | 메서드 | 설명 |
|------------|--------|------|
| `/api/start_wipe` | POST | 작업 시작 보고 |
| `/api/end_wipe` | POST | 작업 완료 보고 |
| `/api/clients` | GET | 클라이언트 상태 조회 |
| `/api/disk_space` | GET | 서버 디스크 용량 조회 |
| `/api/wipe_stats` | GET | 월별 작업 통계 |

## 🛠️ 문제 해결

### 일반적인 문제

1. **PXE 부팅 실패**:
   - DHCP 옵션 66, 67 확인
   - 네트워크 연결 상태 점검

2. **웹 서버 접속 불가**:
   ```bash
   sudo systemctl restart apache2
   sudo tail -f /var/log/apache2/error.log
   ```

3. **데이터베이스 연결 오류**:
   ```bash
   sudo systemctl restart mysql
   mysql -u pxe_user -p pxe_format_log
   ```

### 로그 파일 위치

- **Apache 로그**: `/var/log/apache2/`
- **MySQL 로그**: `/var/log/mysql/`
- **애플리케이션 로그**: 웹 대시보드에서 확인

## 📋 요구사항

### 서버 사양

- **Windows Server 2025**: 최소 4GB RAM, 100GB 디스크
- **Ubuntu Server 22.04 LTS**: 최소 2GB RAM, 50GB 디스크
- **네트워크**: 기가비트 이더넷 권장

### 클라이언트 요구사항

- **PXE 부팅 지원** BIOS/UEFI
- **네트워크 부팅** 활성화
- **최소 2GB RAM** (Windows PE 실행용)

## 📞 지원 및 문의

시스템 관련 문의사항이나 기술 지원이 필요한 경우:
- **기술 지원팀**: Technical Support팀
- **시스템 관리자**: IT 인프라팀

---

## 🔧 추가 설정: Windows Server IIS + Python 연동

### IIS에서 Python Flask 애플리케이션 실행하기

Ubuntu Apache 대신 Windows Server의 IIS를 사용하여 Flask 애플리케이션을 실행하는 방법입니다.

#### 1. 필수 구성 요소 설치

```powershell
# Python 3.11+ 설치 (공식 사이트에서 다운로드)
# IIS 및 CGI 기능 활성화
Enable-WindowsOptionalFeature -Online -FeatureName IIS-WebServerRole, IIS-CGI
```

#### 2. Python 라이브러리 설치

```cmd
# 프로젝트 디렉터리로 이동
cd C:\inetpub\wwwroot\itformatlog

# 필수 라이브러리 설치
pip install -r requirements.txt
pip install wfastcgi
```

#### 3. FastCGI 설정

```cmd
# FastCGI 활성화
wfastcgi-enable

# 출력된 스크립트 프로세서 경로 복사 (예: C:\Python311\python.exe|C:\Python311\Lib\site-packages\wfastcgi.py)
```

#### 4. web.config 파일 생성

프로젝트 루트에 `web.config` 파일 생성:

```xml
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <system.webServer>
    <handlers>
      <add name="Python FastCGI" path="*" verb="*" 
           modules="FastCgiModule" 
           scriptProcessor="C:\Python311\python.exe|C:\Python311\Lib\site-packages\wfastcgi.py" 
           resourceType="Unspecified" />
    </handlers>
  </system.webServer>
  <appSettings>
    <add key="WSGI_HANDLER" value="app.app" />
    <add key="PYTHONPATH" value="C:\inetpub\wwwroot\itformatlog" />
  </appSettings>
</configuration>
```

#### 5. IIS 사이트 설정

1. **IIS 관리자** 실행
2. **사이트 추가**:
   - 사이트 이름: `itformatlog`
   - 물리적 경로: `C:\inetpub\wwwroot\itformatlog`
   - 포트: `80`

3. **애플리케이션 풀 설정**:
   - .NET CLR 버전: `관리 코드 없음`
   - 관리 파이프라인 모드: `통합`

#### 6. 권한 설정

```cmd
# IIS 사용자에게 폴더 권한 부여
icacls "C:\inetpub\wwwroot\itformatlog" /grant "IIS_IUSRS:(OI)(CI)F"
icacls "C:\inetpub\wwwroot\itformatlog\Certificates" /grant "IIS_IUSRS:(OI)(CI)F"
```

#### 7. MySQL 연결 설정

- `db.xml` 파일에서 MySQL 서버 IP를 Ubuntu 서버 주소로 설정
- Windows 방화벽에서 MySQL 포트(3306) 허용

#### 8. 테스트

```cmd
# IIS 재시작
iisreset

# 브라우저에서 접속 테스트
# http://localhost 또는 http://서버IP
```

### 문제 해결

**FastCGI 오류 시**:
```cmd
# FastCGI 설정 확인
%windir%\system32\inetsrv\appcmd list config /section:fastCgi
```

**Python 경로 오류 시**:
- `web.config`의 `scriptProcessor` 경로 확인
- Python 설치 경로와 일치하는지 검증

---
*이 문서는 Windows Server 2025 DHCP/WDS와 Ubuntu Server MySQL/Apache 환경을 기준으로 작성되었습니다.*