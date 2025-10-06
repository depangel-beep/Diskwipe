from flask import Flask, render_template, jsonify, request, redirect, url_for, send_from_directory, send_file, session, flash
from flask_sqlalchemy import SQLAlchemy
from apscheduler.schedulers.background import BackgroundScheduler
from io import BytesIO
from datetime import datetime, timedelta, timezone
import subprocess
import os
from reportlab.lib.pagesizes import A4
import shutil
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, HRFlowable
from reportlab.graphics.shapes import Drawing, Line
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import inch
from werkzeug.utils import secure_filename

# Flask 애플리케이션을 생성합니다.
app = Flask(__name__, template_folder='template')
app.secret_key = os.urandom(24) # flash 메시지를 위해 secret_key가 필요합니다.
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB 최대 파일 크기

def load_db_config(config_path='db.xml'):
    """db.xml 파일에서 데이터베이스 설정을 읽어옵니다."""
    try:
        import xml.etree.ElementTree as ET
        tree = ET.parse(config_path)
        root = tree.getroot()
        return {child.tag: child.text for child in root}
    except (FileNotFoundError, ET.ParseError) as e:
        print(f"Error: '{config_path}' 파일을 읽을 수 없습니다. 'python3 create_config.py'를 먼저 실행해주세요. ({e})")
        exit(1)

db_config = load_db_config()
app.config['SQLALCHEMY_DATABASE_URI'] = (
    f"mysql+pymysql://{db_config['user']}:{db_config['password']}@{db_config['host']}/{db_config['database']}"
)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# --- PDF 생성 및 경로 설정 ---
# PDF 인증서가 저장되는 최상위 경로입니다. 실제 환경에 맞게 수정해주세요.
APP_ROOT = os.path.dirname(os.path.abspath(__file__))
PDF_SAVE_PATH = os.path.join(APP_ROOT, 'Certificates')
AUTO_BACKUP_DIR = r"D:\DB_Backup"

# 한글 폰트 등록 (Windows 환경 지원)
try:
    import platform
    if platform.system() == 'Windows':
        # Windows 폰트 경로들 시도
        font_paths = [
            r'C:\Windows\Fonts\NanumGothic.ttf',
            r'C:\Windows\Fonts\malgun.ttf',  # 맑은 고딕
            r'C:\Windows\Fonts\gulim.ttc'   # 굴림
        ]
        font_registered = False
        for font_path in font_paths:
            if os.path.exists(font_path):
                if 'NanumGothic' in font_path:
                    pdfmetrics.registerFont(TTFont('NanumGothic', font_path))
                    FONT_NAME = 'NanumGothic'
                elif 'malgun' in font_path:
                    pdfmetrics.registerFont(TTFont('MalgunGothic', font_path))
                    FONT_NAME = 'MalgunGothic'
                elif 'gulim' in font_path:
                    pdfmetrics.registerFont(TTFont('Gulim', font_path))
                    FONT_NAME = 'Gulim'
                font_registered = True
                print(f"Korean font registered: {FONT_NAME} from {font_path}")
                break
        if not font_registered:
            raise FileNotFoundError("No Korean fonts found")
    else:
        # Linux 폰트 경로
        pdfmetrics.registerFont(TTFont('NanumGothic', '/usr/share/fonts/truetype/nanum/NanumGothic.ttf'))
        FONT_NAME = 'NanumGothic'
except (FileNotFoundError, IOError) as e:
    print(f"Warning: Korean font not found ({e}). PDF will use default font.")
    FONT_NAME = 'Helvetica'

def generate_pdf_certificate(client, custom_filepath=None):
    """전문적인 양식의 디스크 삭제 인증서 PDF를 생성하여 파일로 저장합니다."""
    from sqlalchemy import func, extract
    print(f"PDF generation started for client {client.pc_serial}")
    now = client.end_time or datetime.now() # 서버 현지 시간 기준
    
    if custom_filepath:
        filepath = custom_filepath
        print(f"Using custom filepath: {filepath}")
        # 샘플 파일의 경우, 상위 디렉터리를 생성합니다.
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
    else:
        directory, filename = get_pdf_path(client)
        print(f"PDF path - directory: {directory}, filename: {filename}")
        if not directory or not filename:
            raise ValueError("Could not determine PDF path for the client.")
        os.makedirs(directory, exist_ok=True)
        filepath = os.path.join(directory, filename)
        print(f"Full filepath: {filepath}")
        
    doc = SimpleDocTemplate(filepath, pagesize=A4,
                            rightMargin=0.8*inch, leftMargin=0.8*inch,
                            topMargin=0.7*inch, bottomMargin=0.7*inch)

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='Center', alignment=1))
    styles.add(ParagraphStyle(name='Right', fontName=FONT_NAME, alignment=2))
    styles.add(ParagraphStyle(name='Left', fontName=FONT_NAME, fontSize=10, leading=14))
    styles.add(ParagraphStyle(name='LeftBold', fontName=FONT_NAME, fontSize=10, leading=14))

    story = []

    # --- Header ---
    texts = get_certificate_texts()
    header_text = Paragraph(f"<para leading=20><font name='{FONT_NAME}' size=15 color=white>{texts['title']}</font></para>", styles['Center'])
    header_table = Table([[header_text]], colWidths=[6.5*inch])
    header_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#002060')),
        ('TEXTCOLOR', (0, 0), (-1, -1), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
        ('TOPPADDING', (0, 0), (-1, -1), 12),
    ]))
    story.append(header_table)
    story.append(Spacer(1, 0.25*inch))

    # --- Certificate Details ---
    # 연도-월별 시퀀스 ID 생성
    current_year = now.year
    current_month = now.month
    # 현재 클라이언트보다 먼저 성공한, 같은 연도와 월의 작업 수를 계산
    sequence_in_month = ClientPC.query.filter(
        ClientPC.status == 'success',
        extract('year', ClientPC.end_time) == current_year,
        extract('month', ClientPC.end_time) == current_month,
        ClientPC.id < client.id
    ).count() + 1
    certificate_id = f"{current_year}-{current_month:02d}-{sequence_in_month:04d}"
    cert_details = [
        [Paragraph(f'<b>{texts["cert_id"]}:</b>', styles['LeftBold']), certificate_id],
        [Paragraph(f'<b>{texts["issue_date"]}:</b>', styles['LeftBold']), now.strftime('%Y-%m-%d')],
    ]
    cert_table = Table(cert_details, colWidths=[1.2*inch, 5.6*inch])
    cert_table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(cert_table)
    story.append(Spacer(1, 0.15*inch))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.lightgrey))
    story.append(Spacer(1, 0.2*inch))

    # --- Asset and Erasure Information Table ---
    def p(text, style_name='Left'):
        # 기본 스타일을 복사하여 정렬만 변경하는 새로운 스타일을 동적으로 생성
        base_style = styles[style_name]
        new_style = ParagraphStyle(name=f"{style_name}_CENTER", parent=base_style, alignment=1) # 1 = CENTER
        return Paragraph(text, new_style)

    # --- 정보 테이블들을 수직으로 통합 ---
    
    # 1. 자산 정보 및 삭제 상세
    top_data = [
        [Paragraph(f'<b>{texts["asset_info"]}</b>', styles['LeftBold']), ''],
        [texts['pc_manufacturer'], Paragraph(client.pc_manufacturer or 'N/A', styles['Left'])],
        [texts['pc_model'], Paragraph(client.pc_model or 'N/A', styles['Left'])],
        [texts['pc_serial'], Paragraph(client.pc_serial or 'N/A', styles['Left'])],
        ['', ''], # 간격
        [Paragraph(f'<b>{texts["erasure_details"]}</b>', styles['LeftBold']), ''],
        [texts['wipe_method'], client.wipe_method or 'N/A'],
        [texts['erasure_status'], texts['success']],
        [texts['verification_status'], texts['verified']],
    ]
    top_info_table = Table(top_data, colWidths=[1.5*inch, 5.0*inch])
    top_info_table.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, -1), FONT_NAME), ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        # 자산 정보 섹션
        ('SPAN', (0, 0), (1, 0)), ('BACKGROUND', (0, 0), (1, 0), colors.HexColor('#F3F4F6')),
        ('ALIGN', (0, 0), (1, 0), 'CENTER'),
        ('GRID', (0, 0), (1, 3), 0.5, colors.lightgrey),
        # 삭제 상세 섹션
        ('SPAN', (0, 5), (1, 5)), ('BACKGROUND', (0, 5), (1, 5), colors.HexColor('#F3F4F6')),
        ('ALIGN', (0, 5), (1, 5), 'CENTER'),
        ('GRID', (0, 5), (1, 8), 0.5, colors.lightgrey),
        # 전체 정렬
        ('ALIGN', (0, 1), (1, -1), 'LEFT'),
    ]))
    story.append(top_info_table)
    story.append(Spacer(1, 0.2*inch))

    # --- 하단 정보 테이블 (디스크 정보, 시간 기록) ---
    # 요청에 따라 디스크 정보와 시간 기록을 별도의 수직 테이블로 재구성
    bottom_data = [
        # 디스크 정보 섹션
        [Paragraph(f'<b>{texts["disk_info"]}</b>', styles['LeftBold']), ''],
        [texts['disk_model'], Paragraph(client.disk_model or 'N/A', styles['Left'])],
        [texts['disk_serial'], Paragraph(client.disk_serial or 'N/A', styles['Left'])],
        # 시간 정보를 디스크 정보 섹션에 통합
        [texts['start_time'], client.start_time.strftime('%Y-%m-%d %H:%M:%S') if client.start_time else ''],
        [texts['end_time'], client.end_time.strftime('%Y-%m-%d %H:%M:%S') if client.end_time else ''],
        [texts['duration'], str(client.end_time - client.start_time).split('.')[0] if client.start_time and client.end_time else '']
    ]

    # 전체 너비를 6.5인치로 맞추고, 레이블과 값 열의 너비를 조정합니다.
    bottom_info_table = Table(bottom_data, colWidths=[1.5*inch, 5.0*inch])
    bottom_info_table.setStyle(TableStyle([
        ('FONTNAME', (0, 0), (-1, -1), FONT_NAME), ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        # 헤더 스타일
        ('SPAN', (0, 0), (1, 0)), ('BACKGROUND', (0, 0), (1, 0), colors.HexColor('#F3F4F6')),
        ('ALIGN', (0, 0), (1, 0), 'CENTER'),
        # 그리드(테두리) 스타일
        ('GRID', (0, 0), (1, -1), 0.5, colors.lightgrey),
        # 값 영역의 긴 텍스트가 자동으로 줄바꿈되도록 Paragraph로 감쌌으므로 SPAN이 필요 없습니다.
        # 모든 셀을 왼쪽 정렬합니다.
        ('ALIGN', (0, 1), (1, -1), 'LEFT'),
    ]))
    story.append(bottom_info_table)
    story.append(Spacer(1, 0.4*inch))

    # --- Confirmation Statement ---
    story.append(Paragraph(f"<b>{texts['confirmation_title']}</b>", styles['LeftBold']))
    story.append(Spacer(1, 0.1*inch))
    story.append(Paragraph(texts['confirmation_text'], styles['Left']))
    story.append(Spacer(1, 0.5*inch))

    # --- Footer / Signature ---
    settings = get_system_settings()
    story.append(Paragraph(f"{settings.department}팀", styles['Right']))
    story.append(Spacer(1, 0.4*inch)) # 서명을 위한 간격 늘림
    # 서명 라인을 더 깔끔하게 변경
    signature_drawing = Drawing(doc.width, 1)
    signature_line = Line(doc.width - 2.5*inch, 0, doc.width, 0, strokeColor=colors.black, strokeWidth=0.5)
    signature_drawing.add(signature_line)
    story.append(signature_drawing)
    story.append(Paragraph(texts['signature'], styles['Right']))

    # --- Final Footer ---
    story.append(Spacer(1, 0.4*inch)) # 간격 조정
    story.append(HRFlowable(width="100%", thickness=1, color=colors.black))
    story.append(Spacer(1, 0.1*inch))
    
    # 로고 이미지 추가
    if settings.logo_filename:
        logo_path = os.path.join('static/uploads', settings.logo_filename)
        if os.path.exists(logo_path):
            try:
                logo = Image(logo_path, width=1.5*inch, height=0.5*inch)
                logo.hAlign = 'CENTER'
                story.append(logo)
                story.append(Spacer(1, 0.1*inch))
            except Exception as e:
                print(f"Warning: Could not load logo {logo_path}: {e}")
                story.append(Paragraph(settings.company, styles['Center']))
        else:
            story.append(Paragraph(settings.company, styles['Center']))
    else:
        story.append(Paragraph(settings.company, styles['Center']))

    try:
        doc.build(story)
        print(f"PDF certificate successfully generated: {filepath}")
        # 파일 생성 확인
        if os.path.exists(filepath):
            print(f"File exists and size: {os.path.getsize(filepath)} bytes")
        else:
            print(f"ERROR: File was not created at {filepath}")
    except Exception as e:
        print(f"ERROR in doc.build(): {e}")
        raise

# --- 데이터베이스 모델 정의 ---
class ClientPC(db.Model):
    __tablename__ = 'clients'
    id = db.Column(db.Integer, primary_key=True)
    mac_address = db.Column(db.String(17), nullable=False, index=True)
    
    # PC 정보
    pc_manufacturer = db.Column(db.String(100))
    pc_model = db.Column(db.String(100))
    pc_serial = db.Column(db.String(100))
    
    # 디스크 정보
    disk_manufacturer = db.Column(db.String(100))
    disk_model = db.Column(db.String(100))
    disk_serial = db.Column(db.String(100))
    wipe_method = db.Column(db.String(50)) # 삭제 방식 필드 추가

    # 작업 상태 및 시간
    status = db.Column(db.String(20), nullable=False, default='waiting')
    message = db.Column(db.Text)
    start_time = db.Column(db.DateTime)
    end_time = db.Column(db.DateTime)    
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

class SystemSettings(db.Model):
    __tablename__ = 'system_settings'
    id = db.Column(db.Integer, primary_key=True)
    company = db.Column(db.String(100), nullable=False, default='Coupang Fulfilment Service')
    department = db.Column(db.String(100), nullable=False, default='Technical Support')
    logo_filename = db.Column(db.String(255), nullable=True)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

def get_system_settings():
    """시스템 설정을 가져오거나 기본값을 반환합니다."""
    settings = SystemSettings.query.first()
    if not settings:
        settings = SystemSettings()
        db.session.add(settings)
        db.session.commit()
    return settings

# --- 메인 대시보드 ---
@app.route('/')
def main():
    """대기 및 작업 중인 클라이언트 목록을 보여주는 메인 대시보드입니다."""
    limit = request.args.get('limit', 4, type=int)
    clients = ClientPC.query.order_by(ClientPC.updated_at.desc()).limit(limit).all()
    return render_template('index.html', clients=clients, limit=limit)

# --- API 엔드포인트 ---

@app.route('/api/start_wipe', methods=['POST'])
def start_wipe():
    """독립 실행형 클라이언트가 작업 시작을 보고하는 API"""
    data = request.get_json()
    if not data or 'pc_serial' not in data or 'start_time' not in data:
        return jsonify({'error': 'pc_serial and start_time are required'}), 400

    # MAC 주소는 필수가 아니므로, PC 시리얼을 고유 식별자로 사용합니다.
    # MAC 주소가 없으면 PC 시리얼로 대체하여 고유성을 유지합니다.
    mac_address = data.get('mac_address', data['pc_serial'])

    # 항상 새로운 클라이언트 레코드를 생성합니다.
    client = ClientPC(
        mac_address=mac_address,
        status='wiping',
        message=data.get('message', 'Wipe process started.'),
        start_time=datetime.fromisoformat(data['start_time']),
        pc_manufacturer=data.get('pc_manufacturer'),
        pc_model=data.get('pc_model'),
        pc_serial=data.get('pc_serial'),
        disk_manufacturer=data.get('disk_manufacturer'),
        disk_model=data.get('disk_model'),
        disk_serial=data.get('disk_serial'),
        wipe_method=data.get('wipe_method')
    )
    db.session.add(client)
    db.session.commit()
    return jsonify({
        'status': 'registered', 
        'message': f"Wipe session for {client.pc_serial} started."
    }), 200

@app.route('/api/clients')
def get_clients():
    """대시보드에 표시할 최신 클라이언트 목록을 반환하는 API"""
    from sqlalchemy import or_, and_
    now = datetime.now()
    active_statuses = ['waiting', 'wiping', 'start_wipe']
    ten_minutes_ago = now - timedelta(minutes=10)
    three_days_ago = now - timedelta(days=3)

    clients = ClientPC.query.filter(
        or_(
            ClientPC.status.in_(active_statuses),
            and_(
                ClientPC.status == 'success',
                ClientPC.end_time.between(ten_minutes_ago, now)
            ),
            and_(
                ClientPC.status == 'failed',
                ClientPC.end_time.between(three_days_ago, now)
            )
        )
    ).order_by(ClientPC.updated_at.desc()).all()

    client_list = []
    for client in clients:
        client_list.append({
            'mac_address': client.mac_address,
            'pc_manufacturer': client.pc_manufacturer,
            'pc_model': client.pc_model,
            'pc_serial': client.pc_serial,
            'disk_manufacturer': client.disk_manufacturer,
            'disk_model': client.disk_model,
            'disk_serial': client.disk_serial,
            'status': client.status,
            'message': client.message,
        })
    return jsonify(client_list)

@app.route('/api/wipe_stats')
def get_wipe_stats():
    """월별 디스크 삭제 통계를 반환하는 API"""
    from sqlalchemy import func, extract
    current_year = datetime.now().year
    
    # 각 월별로 성공한 작업 수를 집계
    monthly_counts = db.session.query(
        extract('month', ClientPC.end_time), 
        func.count(ClientPC.id)
    ).filter(
        ClientPC.status == 'success',
        extract('year', ClientPC.end_time) == current_year
    ).group_by(
        extract('month', ClientPC.end_time)
    ).all()
    
    # 결과를 12개월 배열로 변환
    stats = [0] * 12
    for month, count in monthly_counts:
        if month is not None:
            stats[int(month) - 1] = count
            
    total = sum(stats)
    
    return jsonify({'year': current_year, 'monthly': stats, 'total': total})

@app.route('/api/end_wipe', methods=['POST'])
def end_wipe():
    """독립 실행형 클라이언트가 작업 완료를 보고하는 API"""
    data = request.get_json()
    if not data or 'pc_serial' not in data or 'end_time' not in data:
        return jsonify({'error': 'pc_serial and end_time are required'}), 400

    # PC 시리얼과 'wiping' 상태로 진행 중인 작업을 찾습니다.
    client = ClientPC.query.filter_by(pc_serial=data['pc_serial'], status='wiping').order_by(ClientPC.id.desc()).first()

    if not client:
        return jsonify({'error': f"No active wipe session found for PC Serial: {data['pc_serial']}"}), 404

    client.status = 'success'
    client.end_time = datetime.fromisoformat(data['end_time'])
    client.message = data.get('message', 'Wipe process completed successfully.')

    # end_wipe 요청에 포함된 추가 정보를 업데이트합니다.
    # 이렇게 하면 start_wipe 때 정보가 누락되었더라도 end_wipe에서 보충할 수 있습니다.
    client.pc_manufacturer = data.get('pc_manufacturer', client.pc_manufacturer)
    client.pc_model = data.get('pc_model', client.pc_model)
    client.disk_manufacturer = data.get('disk_manufacturer', client.disk_manufacturer)
    client.disk_model = data.get('disk_model', client.disk_model)
    client.disk_serial = data.get('disk_serial', client.disk_serial)
    client.wipe_method = data.get('wipe_method', client.wipe_method)
    
    # PDF 생성 전에 DB에 변경사항을 먼저 커밋합니다.
    # 이렇게 해야 end_time이 PDF 경로 생성에 올바르게 사용됩니다.
    db.session.commit()

    try:
        print(f"Starting PDF generation for {client.pc_serial}")
        generate_pdf_certificate(client)
        print(f"English PDF generated for {client.pc_serial}")
    except Exception as e:
        print(f"Error generating PDF for {client.pc_serial}: {e}")
        import traceback
        traceback.print_exc()

    return jsonify({'status': 'success', 'message': f"Wipe session for {client.pc_serial} completed."}), 200

@app.route('/api/disk_space')
def get_disk_space():
    """서버의 디스크 사용량 정보를 반환하는 API"""
    try:
        # 루트 디렉터리('/')의 디스크 사용량을 확인합니다.
        total, used, free = shutil.disk_usage('/')
        return jsonify({
            'total': total,
            'used': used,
            'free': free,
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/logs')
def logs_page():
    """전체 Disk Wipe 로그를 보여주는 페이지입니다."""
    try:
        limit = int(request.args.get('limit', 10))
    except ValueError:
        limit = 10

    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')

    logs_query = ClientPC.query.order_by(ClientPC.updated_at.desc())

    start_date, end_date = None, None
    if start_date_str:
        try:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
            logs_query = logs_query.filter(ClientPC.start_time >= start_date)
        except ValueError:
            start_date_str = "" # 잘못된 형식이면 비움
    if end_date_str:
        try:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d') + timedelta(days=1, seconds=-1)
            logs_query = logs_query.filter(ClientPC.end_time <= end_date)
        except ValueError:
            end_date_str = "" # 잘못된 형식이면 비움

    # 지정된 개수만큼 로그를 가져옵니다.
    all_logs = logs_query.limit(limit).all()
    return render_template('logs.html', logs=all_logs, current_limit=limit, start_date=start_date_str, end_date=end_date_str)

@app.context_processor
def inject_settings():
    """모든 템플릿에서 시스템 설정과 다국어 함수를 사용할 수 있도록 합니다."""
    def gettext_dummy(string):
        return string
    return {
        'system_settings': get_system_settings(),
        '_': gettext_dummy
    }

@app.route('/search_certificate', methods=['GET', 'POST'])
def search_certificate_page():
    """Disk Wipe 인증서를 검색하는 페이지입니다."""
    results = []
    search_query = ""
    if request.method == 'POST':
        search_query = request.form.get('search_query', '').strip()
        if search_query:
            import re
            from sqlalchemy import or_

            # 검색어를 쉼표, 공백, 줄바꿈으로 분리하고 빈 항목은 제거합니다.
            search_terms = [term for term in re.split(r'[\s,]+', search_query) if term]

            conditions = []
            for term in search_terms:
                conditions.append(ClientPC.pc_serial.like(f'%{term}%'))
                conditions.append(ClientPC.mac_address.like(f'%{term}%'))

            results = ClientPC.query.filter(
                ClientPC.status == 'success',
                or_(*conditions)
            ).order_by(ClientPC.end_time.desc()).all()
            
    return render_template('search_certificate.html', results=results, search_query=search_query)

@app.route('/settings', methods=['GET', 'POST'])
def settings_page():
    """시스템 환경설정 페이지입니다."""
    settings = get_system_settings()
    
    if request.method == 'POST':
        company = request.form.get('company')
        department = request.form.get('department')
        
        if company and department:
            settings.company = company
            settings.department = department
            
            # 로고 파일 업로드 처리
            if 'logo' in request.files:
                logo_file = request.files['logo']
                if logo_file and logo_file.filename:
                    # 안전한 파일명 생성
                    import uuid
                    from werkzeug.utils import secure_filename
                    
                    # 파일 확장자 확인
                    allowed_extensions = {'png', 'jpg', 'jpeg', 'gif'}
                    if '.' in logo_file.filename and logo_file.filename.rsplit('.', 1)[1].lower() in allowed_extensions:
                        # 업로드 디렉터리 생성
                        upload_dir = os.path.join('static', 'uploads')
                        os.makedirs(upload_dir, exist_ok=True)
                        
                        # 기존 로고 파일 삭제
                        if settings.logo_filename:
                            old_logo_path = os.path.join(upload_dir, settings.logo_filename)
                            if os.path.exists(old_logo_path):
                                os.remove(old_logo_path)
                        
                        # 새 파일명 생성 (UUID + 원본 확장자)
                        file_ext = logo_file.filename.rsplit('.', 1)[1].lower()
                        new_filename = f"logo_{uuid.uuid4().hex[:8]}.{file_ext}"
                        
                        # 파일 저장
                        logo_path = os.path.join(upload_dir, new_filename)
                        logo_file.save(logo_path)
                        
                        # DB에 파일명 저장
                        settings.logo_filename = new_filename
            
            db.session.commit()
            return redirect(url_for('settings_page'))
    
    return render_template('settings.html', settings=settings)

def find_mysql_executable(exe_name='mysqldump'):
    """Windows 환경에서 mysqldump.exe 또는 mysql.exe 경로를 자동으로 찾습니다."""
    # 1. 시스템 PATH 환경 변수에서 찾기
    try:
        result = subprocess.run(['where', exe_name], capture_output=True, text=True, check=True, shell=True)
        return result.stdout.strip().split('\n')[0]
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass

    # 2. 일반적인 설치 경로에서 찾기
    common_paths = [
        r"C:\Program Files\MySQL\MySQL Server 8.0\bin",
        r"C:\Program Files\MySQL\MySQL Server 8.1\bin",
        r"C:\Program Files\MySQL\MySQL Workbench 8.0 CE",
        r"C:\xampp\mysql\bin",
    ]
    for path in common_paths:
        executable = os.path.join(path, f"{exe_name}.exe")
        if os.path.exists(executable):
            return executable
            
    return None

@app.route('/backup_database')
def backup_database():
    """데이터베이스 전체를 하나의 SQL 파일로 백업하여 다운로드합니다."""
    # 수동 백업을 저장할 경로
    manual_backup_dir = r"D:\DB_Backup"

    mysqldump_path = find_mysql_executable('mysqldump')
    if not mysqldump_path:
        flash("백업 실패: 'mysqldump.exe'를 찾을 수 없습니다. MySQL 클라이언트가 설치되어 있는지 확인하세요.", 'error')
        return redirect(url_for('settings_page'))

    db_conf = load_db_config()
    if not db_conf:
        flash("백업 실패: 'db.xml' 설정 파일을 읽을 수 없습니다.", 'error')
        return redirect(url_for('settings_page'))

    # 요청된 파일명 형식: YYYY-MM-DD_데이터베이스명.sql
    now = datetime.now()
    backup_filename = f"{now.strftime('%Y-%m-%d')}_{db_conf['database']}.sql"
    backup_filepath = os.path.join(manual_backup_dir, backup_filename)

    os.makedirs(manual_backup_dir, exist_ok=True)
    
    command = [
        mysqldump_path,
        f"--host={db_conf['host']}",
        f"--user={db_conf['user']}",
        f"--password={db_conf['password']}",
        '--single-transaction',
        '--routines',
        '--triggers',
        db_conf['database']
    ]

    try:
        with open(backup_filepath, 'w', encoding='utf-8') as f:
            process = subprocess.run(
                command, 
                stdout=f, 
                stderr=subprocess.PIPE, 
                text=True, 
                check=False,
                shell=True
            )
        
        if process.returncode == 0:
            flash(f"백업 성공! 파일이 '{backup_filepath}'에 저장되었습니다.", 'success')
        else:
            error_message = process.stderr
            print(f"Manual backup error: {error_message}")
            flash(f"백업 실패: {error_message}", 'error')

    except Exception as e:
        print(f"Backup exception: {e}")
        flash(f"백업 중 오류 발생: {e}", 'error')

    return redirect(url_for('settings_page'))

@app.route('/restore_database', methods=['POST'])
def restore_database():
    """업로드된 SQL 파일로 데이터베이스를 복원합니다."""
    if 'backup_file' not in request.files:
        flash('복원할 파일이 없습니다.', 'error')
        return redirect(url_for('settings_page'))

    file = request.files['backup_file']
    if file.filename == '' or not file.filename.endswith('.sql'):
        flash('유효한 .sql 파일을 선택해주세요.', 'error')
        return redirect(url_for('settings_page'))

    mysql_path = find_mysql_executable('mysql')
    if not mysql_path:
        flash("복원 실패: 'mysql.exe'를 찾을 수 없습니다. MySQL 클라이언트가 설치되어 있는지 확인하세요.", 'error')
        return redirect(url_for('settings_page'))

    db_conf = load_db_config()
    if not db_conf:
        flash("복원 실패: 'db.xml' 설정 파일을 읽을 수 없습니다.", 'error')
        return redirect(url_for('settings_page'))

    command = [
        mysql_path,
        f"--host={db_conf['host']}",
        f"--user={db_conf['user']}",
        f"--password={db_conf['password']}",
        db_conf['database']
    ]

    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=True)
        stdout, stderr = process.communicate(input=file.read())

        if process.returncode != 0:
            error_message = stderr.decode('utf-8', errors='ignore')
            print(f"mysql restore error: {error_message}")
            flash(f"복원 실패: {error_message}", 'error')
        else:
            flash('데이터베이스가 성공적으로 복원되었습니다.', 'success')

    except Exception as e:
        print(f"Restore exception: {e}")
        flash(f"복원 중 오류 발생: {e}", 'error')

    return redirect(url_for('settings_page'))

@app.route('/delete_logo', methods=['POST'])
def delete_logo():
    """로고 파일을 삭제합니다."""
    settings = get_system_settings()
    
    if settings.logo_filename:
        # 파일 시스템에서 삭제
        logo_path = os.path.join('static', 'uploads', settings.logo_filename)
        if os.path.exists(logo_path):
            os.remove(logo_path)
        
        # DB에서 파일명 제거
        settings.logo_filename = None
        db.session.commit()
    
    return redirect(url_for('settings_page'))

def run_automatic_backup():
    """매주 월요일에 데이터베이스를 자동으로 백업합니다."""
    # Flask 애플리케이션 컨텍스트 내에서 실행
    with app.app_context():
        print(f"[{datetime.now()}] Starting automatic database backup...")

        # 백업 디렉터리 생성
        os.makedirs(AUTO_BACKUP_DIR, exist_ok=True)

        mysqldump_path = find_mysql_executable('mysqldump')
        if not mysqldump_path:
            print("[Auto-Backup ERROR] 'mysqldump.exe' not found. Backup skipped.")
            return

        db_conf = load_db_config()
        if not db_conf:
            print("[Auto-Backup ERROR] 'db.xml' not found. Backup skipped.")
            return

        now = datetime.now()
        backup_filename = f"{now.strftime('%Y-%m-%d')}-auto_backup_{db_conf['database']}.sql"
        backup_filepath = os.path.join(AUTO_BACKUP_DIR, backup_filename)

        command = [
            mysqldump_path,
            f"--host={db_conf['host']}",
            f"--user={db_conf['user']}",
            f"--password={db_conf['password']}",
            '--single-transaction',
            '--routines',
            '--triggers',
            db_conf['database']
        ]

        try:
            with open(backup_filepath, 'w', encoding='utf-8') as f:
                process = subprocess.run(
                    command, 
                    stdout=f, 
                    stderr=subprocess.PIPE, 
                    text=True, 
                    check=False,
                    shell=True
                )
            
            if process.returncode != 0:
                error_message = process.stderr
                print(f"[Auto-Backup ERROR] mysqldump failed: {error_message}")
            else:
                print(f"[Auto-Backup SUCCESS] Database backed up to {backup_filepath}")
        except Exception as e:
            print(f"[Auto-Backup ERROR] An exception occurred: {e}")

@app.route('/api/departments/<company>')
def get_departments(company):
    """회사별 부서 목록을 반환하는 API"""
    departments = {
        'Coupang Fulfilment Service': ['Technical Support'],
        'Coupang Corp': ['EUS Corp', 'EUS GO']
    }
    return jsonify(departments.get(company, []))

def get_certificate_texts():
    """언어별 인증서 텍스트를 반환합니다."""
    texts = {
        'en': {
            'title': 'Certificate of Data Erasure(데이터 삭제 증명서)',
            'cert_id': 'Certificate ID',
            'issue_date': 'Issue Date',
            'asset_info': 'Asset Information',
            'erasure_details': 'Erasure Details',
            'pc_manufacturer': 'PC Manufacturer',
            'pc_model': 'PC Model',
            'pc_serial': 'PC Serial',
            'mac_address': 'MAC Address',
            'wipe_method': 'Wipe Method',
            'erasure_status': 'Erasure Status',
            'verification_status': 'Verification Status',
            'success': 'Success',
            'verified': 'Verified',
            'disk_info': 'Erased Disk Information',
            'time_record': 'Time Record',
            'disk_manufacturer': 'Disk Manufacturer',
            'disk_model': 'Disk Model',
            'disk_serial': 'Disk Serial',
            'start_time': 'Start Time',
            'end_time': 'End Time',
            'duration': 'Duration',
            'confirmation_title': 'Confirmation Statement',
            'confirmation_text': 'This certificate confirms that all data on the storage media specified above has been permanently destroyed according to the designated data erasure standards. The erased data cannot be recovered using currently known technology.',
            'signature': 'Authorized Signature'
        }
    }
    return texts['en']

def get_pdf_path(client):
    """주어진 클라이언트 로그에 대한 PDF 파일 경로를 반환합니다."""
    if not client or not client.end_time or not (client.pc_serial or client.mac_address):
        return None, None

    date_path_part = client.end_time.strftime('%Y/%m/%m-%d')
    filename = f"{client.end_time.strftime('%Y-%m-%d-%H-%M')}_{client.pc_model or 'UnknownModel'}_{client.pc_serial or client.mac_address.replace(':', '')}.pdf"

    full_dir_path = os.path.join(PDF_SAVE_PATH, date_path_part)
    return full_dir_path, filename

@app.route('/view_certificate/<int:log_id>')
def view_certificate(log_id):
    """개별 인증서 PDF 파일을 브라우저에서 엽니다."""
    client = ClientPC.query.get_or_404(log_id)
    directory, filename = get_pdf_path(client)

    if not directory or not filename or not os.path.exists(os.path.join(directory, filename)):
        return "Certificate file not found.", 404
    
    # as_attachment=False (기본값)로 설정하여 브라우저에서 바로 열리게 합니다.
    return send_from_directory(directory, filename)

@app.route('/download_certificate/<int:log_id>')
def download_certificate(log_id):
    """개별 인증서 PDF 파일을 다운로드합니다."""
    client = ClientPC.query.get_or_404(log_id)
    directory, filename = get_pdf_path(client)

    if not directory or not filename or not os.path.exists(os.path.join(directory, filename)):
        return "Certificate file not found.", 404
    
    return send_from_directory(directory, filename, as_attachment=True)

@app.route('/download_bulk_certificates', methods=['POST'])
def download_bulk_certificates():
    """선택된 인증서들을 ZIP 파일로 묶어 다운로드합니다."""
    from io import BytesIO
    import zipfile

    log_ids = request.form.getlist('selected_logs')
    print(f"Bulk download requested for log IDs: {log_ids}")
    if not log_ids:
        return "No certificates selected.", 400

    memory_file = BytesIO()
    files_added = 0
    with zipfile.ZipFile(memory_file, 'w', zipfile.ZIP_DEFLATED) as zf:
        for log_id in log_ids:
            client = ClientPC.query.get(log_id)
            if not client:
                print(f"Client not found for log_id: {log_id}")
                continue
            
            print(f"Processing client: {client.pc_serial}, status: {client.status}")
            directory, filename = get_pdf_path(client)
            print(f"PDF path - directory: {directory}, filename: {filename}")
            
            if directory and filename:
                filepath = os.path.join(directory, filename)
                print(f"Full filepath: {filepath}")
                print(f"File exists: {os.path.exists(filepath)}")
                
                if os.path.exists(filepath):
                    # ZIP 파일 내에 폴더 구조 없이 파일만 추가
                    zf.write(filepath, arcname=filename)
                    files_added += 1
                    print(f"Added file to ZIP: {filename}")
                else:
                    print(f"File not found: {filepath}")
            else:
                print(f"Could not determine PDF path for client {client.pc_serial}")

    print(f"Total files added to ZIP: {files_added}")
    memory_file.seek(0)
    zip_filename = f"certificates_{datetime.now().strftime('%Y%m%d%H%M%S')}.zip"
    
    return send_file(memory_file, download_name=zip_filename, as_attachment=True, mimetype='application/zip')

@app.route('/download_sample_certificate')
def download_sample_certificate():
    """샘플 인증서 PDF 파일을 동적으로 생성하여 다운로드합니다."""
    sample_dir = os.path.join(PDF_SAVE_PATH, 'Sample')
    sample_filename = "Sample_Certificate.pdf"
    sample_filepath = os.path.join(sample_dir, sample_filename)

    # 1. 샘플 파일이 없으면 생성합니다.
    if not os.path.exists(sample_filepath):
        print("Generating a new sample certificate...")
        class DummyClient:
            def __init__(self):
                self.id = 9999
                self.mac_address = "00:AA:BB:CC:DD:EE"
                self.pc_manufacturer = "SampleCorp"
                self.pc_model = "SamplePC-X1"
                self.pc_serial = "SMPL-123456789"
                self.disk_manufacturer = "SampleDrive"
                self.disk_model = "SSD-1TB-PRO"
                self.disk_serial = "SMPL-DRV-987654"
                self.wipe_method = "DoD 5220.22-M (3-Pass)"
                self.start_time = datetime.now() - timedelta(minutes=30)
                self.end_time = datetime.now()
    
        dummy_client = DummyClient()
        # generate_pdf_certificate 함수에 샘플 파일 경로를 직접 전달합니다.
        generate_pdf_certificate(dummy_client, custom_filepath=sample_filepath)

    # 2. 생성되었거나 기존에 있던 샘플 파일을 전송합니다.
    return send_from_directory(sample_dir, sample_filename, as_attachment=True)

def check_stale_wipes():
    """30시간 이상 'wiping' 상태인 작업을 'failed'로 변경합니다."""
    with app.app_context():
        timeout_threshold = datetime.now() - timedelta(hours=30)
        stale_clients = ClientPC.query.filter(
            ClientPC.status == 'wiping',
            ClientPC.start_time <= timeout_threshold
        ).all()

        for client in stale_clients:
            print(f"Marking stale client as failed: {client.pc_serial or client.mac_address}")
            client.status = 'failed'
            client.message = 'Wipe process timed out after 30 hours.'
            client.end_time = datetime.now()
        
        if stale_clients:
            db.session.commit()

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    scheduler = BackgroundScheduler(daemon=True)
    scheduler.add_job(check_stale_wipes, 'interval', hours=1)
    scheduler.add_job(run_automatic_backup, 'cron', day_of_week='mon', hour=9, minute=0)
    scheduler.start()
    app.run(host='0.0.0.0', port=5000, debug=True)
