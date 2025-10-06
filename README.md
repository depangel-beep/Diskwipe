# IT 자산 포맷 로그 관리 시스템

## 1. 프로젝트 개요 
이 시스템은 WDS(Windows Deployment Services) 또는 부팅 가능한 USB를 통해 **Windows PE 환경**으로 부팅된 다수의 PC에서 디스크 삭제(Wipe) 작업을 수행하고, 모든 작업 과정을 기록 및 관리하는 중앙 집중형 솔루션입니다.

관리자는 웹 대시보드를 통해 실시간으로 각 클라이언트 PC의 포맷 진행 상태를 모니터링할 수 있으며, 작업 완료 후에는 상세한 하드웨어 정보가 포함된 PDF 인증서를 발급받고 검색할 수 있습니다.

## 2. 주요 기능

- **Windows PE 기반 작업 수행**: Windows PE 환경에서 배치 파일과 Python 스크립트를 통해 디스크 삭제 작업을 관리합니다.
- **유연한 디스크 삭제**: `sdelete64.exe`와 같은 외부 프로그램을 배치 파일로 실행하여 유연하고 안정적인 디스크 삭제를 지원합니다.
- **실시간 모니터링 대시보드**:
  - 최소 4대의 클라이언트 PC 상태를 개별 박스 형태로 보여주며, 작업 중인 PC가 늘어나면 동적으로 박스가 추가됩니다.
  - 서버의 디스크 용량 상태를 시각적으로 표시합니다.
- **상세 로그 기록 및 조회**:
  - 모든 작업은 시작/종료 시간, 성공/실패 여부, PC 및 디스크의 하드웨어 정보(제조사, 모델명, 시리얼 번호)와 함께 개별 기록으로 MySQL 데이터베이스에 저장됩니다.
  - 기간 및 개수별로 필터링하여 볼 수 있는 로그 조회 페이지를 제공합니다.
- **PDF 인증서 자동 생성 및 관리**:
  - 디스크 삭제 성공 시, 작업 내역이 담긴 인증서가 PDF 파일로 서버에 자동 저장됩니다.
  - PC 시리얼 번호 등으로 인증서를 검색하고, 개별 또는 대량으로 다운로드할 수 있습니다.

## 3. 시스템 아키텍처

- **서버**: Ubuntu OS
  - **웹 서버**: Apache2 + `mod_wsgi` (Python Flask 애플리케이션 실행)
  - **데이터베이스**: MySQL
- **클라이언트**: Windows PE 환경
  - `start_wipe.py`: 작업 시작 시 PC 정보를 수집하여 서버에 보고합니다.
  - `end_wipe.py`: 작업 종료 시 서버에 완료를 보고하고 PDF 인증서를 생성합니다.

## 4. 서버 설치 및 설정 방법 (Ubuntu + Apache2)

### 4.1. 사전 준비물
- Ubuntu Server 22.04 LTS 이상 버전이 설치된 PC 또는 가상 머신

### 4.2. 필수 패키지 설치

```bash
# 패키지 목록 업데이트
sudo apt update

# 웹 서버, 데이터베이스, Python 관련 도구 설치
sudo apt install -y apache2 mysql-server \
                    python3-pip python3-dev build-essential libmysqlclient-dev fonts-nanum \
                    libapache2-mod-wsgi-py3 syslinux-common pxelinux
```

### 4.3. Python 라이브러리 설치

프로젝트 루트 디렉터리에 `requirements.txt` 파일을 생성하고 아래 내용을 추가합니다.

```txt
# requirements.txt
Flask
Flask-SQLAlchemy
PyMySQL
reportlab
```

그 다음, 아래 명령어로 라이브러리를 설치합니다.

```bash
pip3 install -r requirements.txt
```

### 4.4. 데이터베이스 설정

`db.xml` 설정 파일을 먼저 생성한 후, `setup_db.py` 스크립트를 사용하여 데이터베이스와 사용자를 자동으로 설정합니다.

1.  **설정 파일 생성**: `create_config.py`를 실행하여 `db.xml` 파일을 생성합니다. 이 파일에 애플리케이션이 데이터베이스에 접속할 때 사용할 사용자 이름과 비밀번호를 입력합니다.
    ```bash
    python3 create_config.py
    ```

2.  **데이터베이스 및 사용자 생성**: 아래 명령어를 실행하여 `db.xml`에 설정된 정보대로 데이터베이스와 사용자를 생성합니다. **MySQL `root` 계정** 또는 그에 준하는 관리자 계정의 정보가 필요합니다.
    ```bash
    # 'YOUR_ROOT_PASSWORD'를 실제 MySQL root 비밀번호로 변경하여 실행하세요.
    # 이 방식은 sudo 환경에서 getpass 오류를 방지합니다.
    (echo "root"; echo "YOUR_ROOT_PASSWORD") | sudo -S python3 setup_db.py
    ```

### 4.5. 네트워크 서비스 설정 (DHCP & TFTP)

#### DHCP 서버 (`isc-dhcp-server`)

`/etc/dhcp/dhcpd.conf` 파일을 열고 아래 내용을 추가하거나 수정합니다.

```
# /etc/dhcp/dhcpd.conf

allow booting;
allow bootp;
authoritative;

subnet 192.168.10.0 netmask 255.255.255.0 {
    range 192.168.10.100 192.168.10.200;       # 클라이언트에 할당할 IP 대역
    option routers 192.168.10.1;              # 게이트웨이 주소
    next-server 192.168.10.10;                # TFTP 서버 IP (Ubuntu 서버 IP)
    filename "pxelinux.0";                    # 부팅할 파일 이름
}
```

`/etc/default/isc-dhcp-server` 파일에서 서비스할 네트워크 인터페이스를 지정합니다.

```
# /etc/default/isc-dhcp-server
INTERFACESv4="ens33" # 실제 서버의 네트워크 인터페이스 이름으로 변경
```

#### TFTP 서버 (`tftpd-hpa`)

`/etc/default/tftpd-hpa` 파일을 수정합니다.

```
# /etc/default/tftpd-hpa
TFTP_USERNAME="tftp"
TFTP_DIRECTORY="/var/lib/tftpboot"
TFTP_ADDRESS=":69"
TFTP_OPTIONS="--secure --create"
```

필요한 디렉터리를 생성하고 부트로더 파일을 복사합니다.

```bash
sudo mkdir -p /var/lib/tftpboot/pxelinux.cfg
sudo chown -R tftp:tftp /var/lib/tftpboot
sudo cp /usr/lib/syslinux/modules/bios/*.c32 /var/lib/tftpboot/
sudo cp /usr/lib/syslinux/modules/bios/pxelinux.0 /var/lib/tftpboot/
```

### 4.6. PXE 클라이언트 환경 준비

이 프로젝트의 핵심 목표인 **완전 자동화**를 위해, 안정적인 복구용 리눅스인 **SystemRescue**를 기반으로 맞춤형 Live ISO를 생성하여 PXE 부팅 클라이언트로 사용합니다.

SystemRescue는 Python, `nwipe`, `dmidecode` 등 디스크 작업에 필요한 대부분의 프로그램이 이미 설치되어 있어, 복잡한 빌드 과정 없이 `wipe_client.py` 스크립트만 추가하여 자동 실행되도록 만드는 방식입니다.

1.  **SystemRescue ISO 다운로드 및 마운트**:
    ```bash
    # FossHub에서 안정적인 버전 다운로드
    wget "https://sourceforge.net/projects/systemrescuecd/files/sysresccd-x86/12.02/systemrescue-12.02-amd64.iso/download" -O systemrescue-12.02-amd64.iso
    # ISO 파일 마운트
    sudo mkdir -p /mnt/iso
    sudo mount systemrescue-12.02-amd64.iso /mnt/iso
    ```

2.  **루트 파일 시스템 압축 해제**:
    ```bash
    # 작업 디렉터리 생성
    mkdir -p ~/sysrescue_work
    cd ~/sysrescue_work

    # 파일 시스템 이미지(airootfs.sfs) 압축 해제
    sudo unsquashfs /mnt/iso/sysresccd/x86_64/airootfs.sfs
    ```

3.  **자동 실행 스크립트 및 서비스 추가**:
    ```bash
    # wipe_client.py 스크립트 복사
    sudo mkdir -p ~/sysrescue_work/squashfs-root/usr/local/bin
    sudo cp ../wipe_client.py ~/sysrescue_work/squashfs-root/usr/local/bin/

    # Systemd 서비스 생성
    sudo mkdir -p ~/sysrescue_work/squashfs-root/etc/systemd/system
    sudo bash -c "cat > ~/sysrescue_work/squashfs-root/etc/systemd/system/wipe-client.service" << EOF
    [Unit]
    Description=Disk Wipe Client Service
    After=network-online.target
    [Service]
    Type=simple
    ExecStart=/usr/bin/python3 /usr/local/bin/wipe_client.py
    Restart=on-failure
    [Install]
    WantedBy=multi-user.target
    EOF

    # 서비스 활성화 (심볼릭 링크 생성)
    sudo ln -sf /etc/systemd/system/wipe-client.service ~/sysrescue_work/squashfs-root/etc/systemd/system/multi-user.target.wants/wipe-client.service
    ```

4.  **수정된 파일 시스템으로 새 ISO 생성**:
    ```bash
    # 필수 도구 설치
    sudo apt-get update
    sudo apt-get install -y squashfs-tools xorriso

    # 수정된 파일 시스템(squashfs-root)을 새로운 airootfs.sfs 파일로 압축
    sudo mksquashfs squashfs-root airootfs.sfs -noappend -comp xz

    # 새 ISO 파일 빌드
    mkdir -p custom_iso
    sudo rsync -a --exclude=sysresccd/x86_64/airootfs.sfs /mnt/iso/ custom_iso/
    sudo cp airootfs.sfs custom_iso/sysresccd/x86_64/airootfs.sfs
    sudo xorriso -as mkisofs -o custom-systemrescue.iso \
      -isohybrid-mbr /usr/lib/ISOLINUX/isohdpfx.bin \
      -c isolinux/boot.cat \
      -b isolinux/isolinux.bin \
      -no-emul-boot -boot-load-size 4 -boot-info-table \
      custom_iso/
    ```

5.  **PXE 부팅 파일 복사 및 메뉴 설정**:
    ```bash
    # 생성된 ISO와 부팅 파일들을 TFTP 서버 디렉터리로 복사
    sudo cp custom-systemrescue.iso /var/lib/tftpboot/
    sudo cp /mnt/iso/sysresccd/boot/x86_64/vmlinuz /var/lib/tftpboot/sysrescue-kernel
    sudo cp /mnt/iso/sysresccd/boot/x86_64/sysresccd.img /var/lib/tftpboot/sysrescue-init.img
    sudo umount /mnt/iso
    ```

6.  **PXE 부팅 메뉴 설정**: `/var/lib/tftpboot/pxelinux.cfg/default` 파일을 SystemRescue 부팅에 맞게 수정합니다.
    ```
    DEFAULT menu.c32
    PROMPT 0
    TIMEOUT 30
    
    LABEL autowipe
        MENU LABEL Auto 3-Pass Disk Wipe (SystemRescue)
        MENU DEFAULT
        KERNEL sysrescue-kernel
        INITRD sysrescue-init.img
        APPEND archiso_http_srv=http://192.168.10.10/ copytoram api_base=http://192.168.10.10
    ```
    - `archiso_http_srv=` 경로는 Apache 웹 서버를 통해 ISO 파일에 접근할 수 있도록 설정해야 합니다. `custom-systemrescue.iso` 파일을 Apache의 웹 루트 디렉터리(예: `/var/www/html/`)에도 복사해야 합니다.

7.  **네트워크 서비스 재시작**:
    ```bash
    sudo systemctl restart isc-dhcp-server
    sudo systemctl restart tftpd-hpa
    ```

### 4.7. Apache2 웹 서버 설정 (Flask 연동)

1.  **`.wsgi` 파일 생성**: 프로젝트 루트 디렉터리에 `app.wsgi` 파일을 생성합니다.
    ```python
    # app.wsgi
    import sys
    import os

    # 프로젝트 경로를 Python 경로에 추가
    project_path = os.path.dirname(__file__)
    if project_path not in sys.path:
        sys.path.insert(0, project_path)

    from app import app as application
    ```

2.  **Apache2 가상 호스트 설정**: `/etc/apache2/sites-available/pxe-manager.conf` 파일을 새로 생성하고 아래 내용을 작성합니다.
    ```apache
    # /etc/apache2/sites-available/pxe-manager.conf
    <VirtualHost *:80>
        ServerName your_server_ip_or_domain

        # WSGI 설정
        WSGIDaemonProcess pxe-manager user=www-data group=www-data threads=5
        WSGIScriptAlias / /path/to/your/project/app.wsgi

        <Directory /path/to/your/project>
            WSGIProcessGroup pxe-manager
            WSGIApplicationGroup %{GLOBAL}
            Require all granted
        </Directory>

        # Certificates 폴더 접근 권한 (PDF 다운로드를 위함)
        Alias /certificates /path/to/your/project/Certificates
        <Directory /path/to/your/project/Certificates>
            Require all granted
        </Directory>

        ErrorLog ${APACHE_LOG_DIR}/pxe-manager-error.log
        CustomLog ${APACHE_LOG_DIR}/pxe-manager-access.log combined
    </VirtualHost>
    ```
    - `/path/to/your/project`를 실제 프로젝트 경로로 변경해야 합니다.

3.  **사이트 활성화 및 Apache 재시작**:
    ```bash
    sudo a2ensite pxe-manager.conf
    sudo a2enmod wsgi
    sudo systemctl restart apache2
    ```

## 5. 프로젝트 파일 구조 및 설명

- **`app.py`**: 메인 Flask 웹 애플리케이션. API 엔드포인트, 웹 페이지 라우팅, PDF 생성 로직을 포함합니다.
- **`setup_db.py`**: 데이터베이스 및 테이블을 자동으로 생성하는 설정 스크립트.
- **`wipe_client.py`**: 클라이언트 PC에서 실행되는 스크립트. 하드웨어 정보 수집, `nwipe`를 이용한 디스크 삭제, 서버로 상태 보고를 수행합니다.
- **`Certificates/`**: 생성된 PDF 인증서가 날짜별로 저장되는 디렉터리.
- **`templates/`**: 웹 페이지의 HTML 템플릿 파일.
  - `index.html`: 메인 대시보드.
  - `logs.html`: 전체 Disk Wipe 로그 조회 페이지.
  - `search_certificate.html`: 인증서 검색 및 다운로드 페이지.
  - `layout.html`: 모든 페이지의 기본 레이아웃.
- **`static/`**: CSS, JavaScript 등 정적 파일.

## 6. 사용 방법

1.  위의 모든 설치 및 설정 과정을 완료합니다.
2.  포맷할 클라이언트 PC를 서버와 동일한 네트워크에 연결합니다.
3.  클라이언트 PC의 BIOS/UEFI 설정에서 '네트워크 부팅(PXE Boot)'을 최우선 순위로 설정합니다.
4.  클라이언트 PC를 켜면 자동으로 PXE 부팅이 시작되고, 디스크 삭제 작업이 진행됩니다.
5.  서버의 웹 브라우저에서 `http://<서버_IP_주소>/`로 접속하여 대시보드를 통해 실시간으로 작업 현황을 모니터링합니다.
6.  'Disk Wipe 로그' 또는 'Disk Wipe 인증서 검색' 메뉴를 통해 완료된 작업의 기록을 확인하거나 인증서를 다운로드합니다.

---
*이 문서는 Gemini Code Assist에 의해 작성되었습니다.*