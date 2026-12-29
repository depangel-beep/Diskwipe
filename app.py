from flask import Flask, jsonify, request, send_file
from datetime import datetime
import os
import re
import sys
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image, HRFlowable
from reportlab.graphics.shapes import Drawing, Line
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.units import inch

from s3_vault import load_s3_config

app = Flask(__name__)

# ---------------------------------------------------------------------------
# 경로 및 기본 설정
# ---------------------------------------------------------------------------
APP_ROOT = os.path.dirname(os.path.abspath(__file__))
PDF_SAVE_PATH = os.path.join(APP_ROOT, 'Certificates')
STATIC_PATH = os.path.join(APP_ROOT, 'static')
CONFIG_PATH = os.path.join(APP_ROOT, 'config.xml')

DEFAULT_COMPANY = 'Coupang Fulfilment Service'
DEFAULT_DEPARTMENT = 'Technical Support'
LOGO_FILENAME = 'logo.png'
FONT_NAME = 'Helvetica'


def load_config(config_path: str = CONFIG_PATH, allow_prompt: bool | None = None) -> tuple[str, str]:
    """config.xml에서 회사명/부서명을 읽고, 없으면 대화형 환경에서 입력받아 저장합니다."""
    if os.path.isfile(config_path):
        try:
            root = ET.parse(config_path).getroot()
            company = (root.findtext('company') or '').strip() or DEFAULT_COMPANY
            department = (root.findtext('department') or '').strip() or DEFAULT_DEPARTMENT
            return company, department
        except ET.ParseError as e:
            print(f"[Config] Warning: Failed to parse {config_path} ({e}). Using defaults.")
            return DEFAULT_COMPANY, DEFAULT_DEPARTMENT

    if allow_prompt is None:
        allow_prompt = sys.stdin.isatty()

    if not allow_prompt:
        print(f"[Config] {config_path} not found. Using defaults in non-interactive mode.")
        return DEFAULT_COMPANY, DEFAULT_DEPARTMENT

    print(f"[Config] '{os.path.basename(config_path)}' not found. Enter certificate settings:")
    company = input(f"Company [{DEFAULT_COMPANY}]: ").strip() or DEFAULT_COMPANY
    department = input(f"Department [{DEFAULT_DEPARTMENT}]: ").strip() or DEFAULT_DEPARTMENT

    root = ET.Element('config')
    ET.SubElement(root, 'company').text = company
    ET.SubElement(root, 'department').text = department
    ET.indent(root, space='  ')
    ET.ElementTree(root).write(config_path, encoding='utf-8', xml_declaration=True)
    print(f"[Config] Saved: {config_path}")
    return company, department


COMPANY_NAME, DEPARTMENT_NAME = load_config(allow_prompt=False)

# ---------------------------------------------------------------------------
# 유틸리티
# ---------------------------------------------------------------------------

def _safe_filename_part(value, default: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', '_', str(value or '').strip())
    cleaned = cleaned.replace('..', '_').strip('._ ')
    return cleaned or default


def get_pdf_path(data: dict, base_path: str, time_key: str = 'end_time', suffix: str = ''):
    """저장할 PDF 디렉터리와 파일명을 반환합니다.
    
    Args:
        data: 요청 데이터 딕셔너리
        base_path: PDF 저장 기본 경로
        time_key: 파일명/경로 기준 시간 키 ('end_time' 또는 'start_time')
        suffix: 파일명 접미사 (예: '_wiping')
    """
    time_str = data.get(time_key)
    pc_serial = data.get('pc_serial')

    if not time_str or not pc_serial:
        return None, None

    ref_time = datetime.fromisoformat(time_str)
    pc_model = _safe_filename_part(data.get('pc_model'), 'UnknownModel')
    pc_serial_safe = _safe_filename_part(pc_serial, 'UNKNOWN')

    # 예: Certificates/2026/07/
    date_path = ref_time.strftime('%Y/%m')
    filename = f"{ref_time.strftime('%Y-%m-%d-%H-%M')}_{pc_model}_{pc_serial_safe}{suffix}.pdf"

    target_dir = os.path.abspath(os.path.join(base_path, date_path))
    base_abs = os.path.abspath(base_path)
    if not (target_dir == base_abs or target_dir.startswith(base_abs + os.sep)):
        raise ValueError("Invalid PDF directory path.")

    return target_dir, filename


def get_certificate_texts() -> dict:
    return {
        'title':               'Certificate of Data Erasure',
        'cert_id':             'Certificate ID',
        'issue_date':          'Issue Date',
        'asset_info':          'Asset Information',
        'erasure_details':     'Erasure Details',
        'pc_manufacturer':     'PC Manufacturer',
        'pc_model':            'PC Model',
        'pc_serial':           'PC Serial',
        'wipe_method':         'Wipe Method',
        'erasure_status':      'Erasure Status',
        'verification_status': 'Verification Status',
        'success':             'Success',
        'verified':            'Verified',
        'disk_info':           'Erased Disk Information',
        'disk_model':          'Disk Model',
        'disk_serial':         'Disk Serial',
        'start_time':          'Start Time',
        'end_time':            'End Time',
        'duration':            'Duration',
        'confirmation_title':  'Confirmation Statement',
        'confirmation_text': (
            'This certificate confirms that all data on the storage media specified above '
            'has been permanently destroyed according to the designated data erasure standards. '
            'The erased data cannot be recovered using currently known technology.'
        ),
        'signature': 'Authorized Signature',
    }

# ---------------------------------------------------------------------------
# PDF 생성
# ---------------------------------------------------------------------------

def generate_pdf_certificate(data: dict, status: str = 'completed') -> str:
    """디스크 삭제 인증서 PDF를 생성하고 저장 경로를 반환합니다.
    
    Args:
        data: 요청 데이터 딕셔너리
        status: 'wiping' (진행 중) 또는 'completed' (완료)
    """
    pc_serial = data.get('pc_serial', 'UNKNOWN')
    is_wiping = (status == 'wiping')
    print(f"[PDF] Generating {'wiping' if is_wiping else 'completed'} certificate for PC: {pc_serial}")

    start_time = datetime.fromisoformat(data['start_time'])

    if is_wiping:
        # Wiping PDF: start_time 기준 경로, _wiping 접미사
        directory, filename = get_pdf_path(data, PDF_SAVE_PATH, time_key='start_time', suffix='_wiping')
        end_time = None
    else:
        # Completed PDF: end_time 기준 경로 (기존 동작)
        end_time = datetime.fromisoformat(data['end_time'])
        directory, filename = get_pdf_path(data, PDF_SAVE_PATH, time_key='end_time', suffix='')

    if not directory or not filename:
        raise ValueError("pc_serial 또는 시간 정보가 누락되어 저장 경로를 결정할 수 없습니다.")

    os.makedirs(directory, exist_ok=True)
    filepath = os.path.join(directory, filename)
    print(f"[PDF] Target path: {filepath}")

    doc = SimpleDocTemplate(
        filepath, pagesize=A4,
        rightMargin=0.8 * inch, leftMargin=0.8 * inch,
        topMargin=0.7 * inch,  bottomMargin=0.7 * inch,
    )

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='Center',   alignment=1))
    styles.add(ParagraphStyle(name='Right',    fontName=FONT_NAME, alignment=2))
    styles.add(ParagraphStyle(name='Left',     fontName=FONT_NAME, fontSize=10, leading=14))
    styles.add(ParagraphStyle(name='LeftBold', fontName=FONT_NAME, fontSize=10, leading=14))

    texts = get_certificate_texts()
    story = []

    # ── Header (Wiping: 주황 배경 / Completed: 파란 배경) ───────────────────
    header_color = colors.HexColor('#7B3F00') if is_wiping else colors.HexColor('#002060')
    header_label = texts['title'] if not is_wiping else 'Disk Wipe In Progress'
    header_para = Paragraph(
        f"<para leading=20><font name='{FONT_NAME}' size=15 color=white>"
        f"{header_label}</font></para>",
        styles['Center'],
    )
    header_table = Table([[header_para]], colWidths=[6.5 * inch])
    header_table.setStyle(TableStyle([
        ('BACKGROUND',    (0, 0), (-1, -1), header_color),
        ('ALIGN',         (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN',        (0, 0), (-1, -1), 'MIDDLE'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
        ('TOPPADDING',    (0, 0), (-1, -1), 12),
    ]))
    story.append(header_table)
    story.append(Spacer(1, 0.25 * inch))

    # ── Certificate ID / Issue Date ─────────────────────────────────────────
    ref_time_for_cert = start_time if is_wiping else end_time
    cert_id = f"{ref_time_for_cert.strftime('%Y%m%d')}-{pc_serial}"
    cert_details = [
        [Paragraph(f'<b>{texts["cert_id"]}:</b>',    styles['LeftBold']), cert_id],
        [Paragraph(f'<b>{texts["issue_date"]}:</b>', styles['LeftBold']), ref_time_for_cert.strftime('%Y-%m-%d')],
    ]
    cert_table = Table(cert_details, colWidths=[1.2 * inch, 5.6 * inch])
    cert_table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(cert_table)
    story.append(Spacer(1, 0.15 * inch))
    story.append(HRFlowable(width="100%", thickness=0.5, color=colors.lightgrey))
    story.append(Spacer(1, 0.2 * inch))

    # ── 자산 정보 & 삭제 상세 ────────────────────────────────────────────────
    top_data = [
        [Paragraph(f'<b>{texts["asset_info"]}</b>',     styles['LeftBold']), ''],
        [texts['pc_manufacturer'], Paragraph(escape(str(data.get('pc_manufacturer') or 'N/A')), styles['Left'])],
        [texts['pc_model'],        Paragraph(escape(str(data.get('pc_model')        or 'N/A')), styles['Left'])],
        [texts['pc_serial'],       Paragraph(escape(str(data.get('pc_serial')       or 'N/A')), styles['Left'])],
        ['', ''],
        [Paragraph(f'<b>{texts["erasure_details"]}</b>', styles['LeftBold']), ''],
        [texts['wipe_method'],         data.get('wipe_method', 'N/A')],
        [texts['erasure_status'],      'Wiping In Progress' if is_wiping else texts['success']],
        [texts['verification_status'], 'Pending' if is_wiping else texts['verified']],
    ]
    top_table = Table(top_data, colWidths=[1.5 * inch, 5.0 * inch])
    top_table.setStyle(TableStyle([
        ('FONTNAME',   (0, 0), (-1, -1), FONT_NAME),
        ('FONTSIZE',   (0, 0), (-1, -1), 10),
        ('VALIGN',     (0, 0), (-1, -1), 'MIDDLE'),
        ('SPAN',       (0, 0), (1, 0)),
        ('BACKGROUND', (0, 0), (1, 0), colors.HexColor('#F3F4F6')),
        ('ALIGN',      (0, 0), (1, 0), 'CENTER'),
        ('GRID',       (0, 0), (1, 3), 0.5, colors.lightgrey),
        ('SPAN',       (0, 5), (1, 5)),
        ('BACKGROUND', (0, 5), (1, 5), colors.HexColor('#F3F4F6')),
        ('ALIGN',      (0, 5), (1, 5), 'CENTER'),
        ('GRID',       (0, 5), (1, 8), 0.5, colors.lightgrey),
        ('ALIGN',      (0, 1), (1, -1), 'LEFT'),
    ]))
    story.append(top_table)
    story.append(Spacer(1, 0.2 * inch))

    # ── 디스크 정보 & 시간 기록 ──────────────────────────────────────────────
    if is_wiping:
        end_time_display = 'In Progress'
        duration_display = 'In Progress'
    else:
        end_time_display = end_time.strftime('%Y-%m-%d %H:%M:%S')
        duration_display = str(end_time - start_time).split('.')[0]

    bottom_data = [
        [Paragraph(f'<b>{texts["disk_info"]}</b>', styles['LeftBold']), ''],
        [texts['disk_model'],  Paragraph(escape(str(data.get('disk_model')  or 'N/A')), styles['Left'])],
        [texts['disk_serial'], Paragraph(escape(str(data.get('disk_serial') or 'N/A')), styles['Left'])],
        [texts['start_time'],  start_time.strftime('%Y-%m-%d %H:%M:%S')],
        [texts['end_time'],    end_time_display],
        [texts['duration'],    duration_display],
    ]
    bottom_table = Table(bottom_data, colWidths=[1.5 * inch, 5.0 * inch])
    bottom_table.setStyle(TableStyle([
        ('FONTNAME',   (0, 0), (-1, -1), FONT_NAME),
        ('FONTSIZE',   (0, 0), (-1, -1), 10),
        ('VALIGN',     (0, 0), (-1, -1), 'MIDDLE'),
        ('SPAN',       (0, 0), (1, 0)),
        ('BACKGROUND', (0, 0), (1, 0), colors.HexColor('#F3F4F6')),
        ('ALIGN',      (0, 0), (1, 0), 'CENTER'),
        ('GRID',       (0, 0), (1, -1), 0.5, colors.lightgrey),
        ('ALIGN',      (0, 1), (1, -1), 'LEFT'),
    ]))
    story.append(bottom_table)
    story.append(Spacer(1, 0.4 * inch))

    # ── 확인 문구 ────────────────────────────────────────────────────────────
    story.append(Paragraph(f"<b>{texts['confirmation_title']}</b>", styles['LeftBold']))
    story.append(Spacer(1, 0.1 * inch))
    story.append(Paragraph(texts['confirmation_text'], styles['Left']))
    story.append(Spacer(1, 0.5 * inch))

    # ── 푸터: 서명란 ────────────────────────────────────────────────────────────
    sig_drawing = Drawing(2.2 * inch, 1)
    sig_drawing.hAlign = 'RIGHT'
    sig_drawing.add(Line(0, 0, 2.2 * inch, 0, strokeColor=colors.black, strokeWidth=0.5))
    story.append(Paragraph(escape(f"{DEPARTMENT_NAME} Team"), styles['Right']))
    story.append(Spacer(1, 0.1 * inch))
    story.append(Paragraph(texts['signature'], styles['Right']))
    story.append(Spacer(1, 0.35 * inch))
    story.append(sig_drawing)

    # ── 최하단 구분선 + 로고/회사명 ─────────────────────────────────────────
    story.append(Spacer(1, 0.4 * inch))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.black))
    story.append(Spacer(1, 0.1 * inch))

    logo_path = os.path.join(STATIC_PATH, LOGO_FILENAME)
    if os.path.exists(logo_path):
        try:
            logo = Image(logo_path, width=1.5 * inch, height=0.5 * inch)
            logo.hAlign = 'CENTER'
            story.append(logo)
        except Exception as e:
            print(f"[PDF] Warning: Could not load logo — {e}")
            story.append(Paragraph(escape(COMPANY_NAME), styles['Center']))
    else:
        story.append(Paragraph(escape(COMPANY_NAME), styles['Center']))

    doc.build(story)

    if os.path.exists(filepath):
        print(f"[PDF] Created: {filepath} ({os.path.getsize(filepath):,} bytes)")
    else:
        raise RuntimeError(f"PDF build succeeded but file not found at {filepath}")

    _upload_to_s3(filepath)
    return filepath


def _get_s3_client_and_config():
    """암호화 볼트(또는 환경변수)에서 S3 설정을 복호화해 boto3 클라이언트와 설정을 반환합니다."""
    cfg = load_s3_config()
    bucket = (cfg.get('S3_BUCKET') or '').strip()
    if not bucket:
        return None, {}
    import boto3
    client_kwargs = {}
    if cfg.get('AWS_ACCESS_KEY_ID') and cfg.get('AWS_SECRET_ACCESS_KEY'):
        client_kwargs['aws_access_key_id'] = cfg['AWS_ACCESS_KEY_ID']
        client_kwargs['aws_secret_access_key'] = cfg['AWS_SECRET_ACCESS_KEY']
    if cfg.get('AWS_DEFAULT_REGION'):
        client_kwargs['region_name'] = cfg['AWS_DEFAULT_REGION']
    return boto3.client('s3', **client_kwargs), cfg


def _s3_key_for(filepath: str, prefix: str = '') -> str:
    rel = os.path.relpath(filepath, PDF_SAVE_PATH).replace(os.sep, '/')
    clean_prefix = (prefix or '').strip('/')
    return f"{clean_prefix}/{rel}" if clean_prefix else rel


def _upload_to_s3(filepath: str) -> None:
    client, cfg = _get_s3_client_and_config()
    if not client:
        return
    bucket = cfg['S3_BUCKET'].strip()
    key = _s3_key_for(filepath, cfg.get('S3_PREFIX', ''))
    try:
        client.upload_file(
            filepath, bucket, key,
            ExtraArgs={'ContentType': 'application/pdf'}
        )
        print(f"[S3] Uploaded: s3://{bucket}/{key}")
    except Exception as e:
        print(f"[S3] Warning: Upload failed for s3://{bucket}/{key} — {e}")


def _delete_from_s3(filepath: str) -> None:
    client, cfg = _get_s3_client_and_config()
    if not client:
        return
    bucket = cfg['S3_BUCKET'].strip()
    key = _s3_key_for(filepath, cfg.get('S3_PREFIX', ''))
    try:
        client.delete_object(Bucket=bucket, Key=key)
        print(f"[S3] Deleted: s3://{bucket}/{key}")
    except Exception as e:
        print(f"[S3] Warning: Delete failed for s3://{bucket}/{key} — {e}")

# ---------------------------------------------------------------------------
# API 엔드포인트
# ---------------------------------------------------------------------------

@app.route('/health', methods=['GET'])
def health():
    """서버 상태 확인용 헬스체크."""
    return jsonify({'status': 'ok', 'font': FONT_NAME}), 200


@app.route('/api/start_certificate', methods=['POST'])
def start_certificate():
    """
    클라이언트(start_wipe.exe)로부터 포맷 시작 데이터를 받아 Wiping 상태 PDF를 생성합니다.

    Required JSON fields:
        pc_serial  (str) : PC 시리얼 번호
        start_time (str) : ISO 8601 형식 (e.g. "2026-07-16T10:00:00")

    Optional JSON fields:
        pc_manufacturer, pc_model, disk_model, disk_serial, wipe_method
    """
    data = request.get_json(silent=True)

    if not data:
        return jsonify({'error': 'Request body must be valid JSON.'}), 400

    required = ('pc_serial', 'start_time')
    missing = [f for f in required if not data.get(f)]
    if missing:
        return jsonify({'error': f'Missing required fields: {missing}'}), 400

    try:
        filepath = generate_pdf_certificate(data, status='wiping')
        return jsonify({
            'status':  'success',
            'message': f"Wiping certificate for {data['pc_serial']} created.",
            'path':    filepath,
        }), 200
    except ValueError as e:
        return jsonify({'status': 'error', 'message': str(e)}), 400
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/delete_wiping_certificate', methods=['POST'])
def delete_wiping_certificate():
    """
    클라이언트(end_wipe.exe)로부터 요청을 받아 Wiping 상태 PDF를 삭제합니다.
    end_wipe 실행 시 create_certificate 호출 전에 먼저 호출해야 합니다.

    Required JSON fields:
        pc_serial  (str) : PC 시리얼 번호
        start_time (str) : ISO 8601 형식 (Wiping PDF 파일 특정에 사용)

    Optional JSON fields:
        pc_model
    """
    data = request.get_json(silent=True)

    if not data:
        return jsonify({'error': 'Request body must be valid JSON.'}), 400

    required = ('pc_serial', 'start_time')
    missing = [f for f in required if not data.get(f)]
    if missing:
        return jsonify({'error': f'Missing required fields: {missing}'}), 400

    try:
        directory, filename = get_pdf_path(data, PDF_SAVE_PATH, time_key='start_time', suffix='_wiping')
    except ValueError as e:
        return jsonify({'status': 'error', 'message': str(e)}), 400
    if not directory or not filename:
        return jsonify({'error': 'Could not determine wiping PDF path.'}), 400

    filepath = os.path.join(directory, filename)
    if not os.path.exists(filepath):
        print(f"[PDF] Wiping certificate not found (already deleted?): {filepath}")
        return jsonify({
            'status':  'not_found',
            'message': f"Wiping certificate not found: {filename}",
            'path':    filepath,
        }), 200  # 이미 없어도 end_wipe 진행에 영향 없도록 200 반환

    try:
        os.remove(filepath)
        print(f"[PDF] Deleted wiping certificate: {filepath}")
        _delete_from_s3(filepath)
        return jsonify({
            'status':  'success',
            'message': f"Wiping certificate for {data['pc_serial']} deleted.",
            'path':    filepath,
        }), 200
    except OSError as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/api/create_certificate', methods=['POST'])
def create_certificate():
    """
    클라이언트(end_wipe.exe)로부터 작업 완료 데이터를 받아 PDF 인증서를 생성합니다.

    Required JSON fields:
        pc_serial  (str) : PC 시리얼 번호
        start_time (str) : ISO 8601 형식 (e.g. "2026-07-16T10:00:00")
        end_time   (str) : ISO 8601 형식

    Optional JSON fields:
        pc_manufacturer, pc_model, disk_model, disk_serial, wipe_method
    """
    data = request.get_json(silent=True)

    if not data:
        return jsonify({'error': 'Request body must be valid JSON.'}), 400

    required = ('pc_serial', 'start_time', 'end_time')
    missing = [f for f in required if not data.get(f)]
    if missing:
        return jsonify({'error': f'Missing required fields: {missing}'}), 400

    try:
        filepath = generate_pdf_certificate(data, status='completed')
        return jsonify({
            'status':  'success',
            'message': f"Certificate for {data['pc_serial']} created.",
            'path':    filepath,
        }), 200
    except ValueError as e:
        return jsonify({'status': 'error', 'message': str(e)}), 400
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'status': 'error', 'message': str(e)}), 500


# ---------------------------------------------------------------------------
# 진입점
# ---------------------------------------------------------------------------

if __name__ == '__main__':
    COMPANY_NAME, DEPARTMENT_NAME = load_config(allow_prompt=sys.stdin.isatty())
    app.run(host='0.0.0.0', port=80, debug=False)
