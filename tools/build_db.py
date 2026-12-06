#!/usr/bin/env python3
"""장기요양 법령·고시·2026 이용안내 통합 검색 DB 빌더.

원본(raw):
  docs/ltc-knowledge/raw/law-act.xml            노인장기요양보험법 (국가법령정보센터 DRF XML)
  docs/ltc-knowledge/raw/law-decree.xml         노인장기요양보험법 시행령
  docs/ltc-knowledge/raw/law-rule.xml           노인장기요양보험법 시행규칙
  docs/ltc-knowledge/raw/notice-standards.xml   장기요양급여 제공기준 및 급여비용 산정방법 등에 관한 고시
  docs/ltc-knowledge/raw/notice-welfare-goods.xml 복지용구 급여범위 및 급여기준 등에 관한 고시
  docs/ltc-knowledge/raw/guide-2026-pages.json  2026 장기요양급여 이용 안내 44쪽 PDF 페이지별 텍스트

산출물:
  docs/ltc-knowledge/{sources,guide-2026,law-act,law-decree,law-rule,
                      notice-standards,notice-welfare-goods,fees-2026,
                      synonyms,entries,search-index}.json
  docs/ltc-knowledge/guide-2026.md
  work/ltc-search/data.js   (웹앱이 읽는 단일 데이터 파일)
"""
import json
import os
import re
import hashlib
import datetime as dt
import xml.etree.ElementTree as ET

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
KB = os.path.join(ROOT, 'docs', 'ltc-knowledge')
RAW = os.path.join(KB, 'raw')
APP = os.path.join(ROOT, 'work', 'ltc-search')
BUILT = '2026-12-06'

LAW_URL = 'https://www.law.go.kr/법령/'
ADM_URL = 'https://www.law.go.kr/admRulLsInfoP.do?admRulSeq='


# ---------------------------------------------------------------- helpers
def cdata(el):
    return (el.text or '').strip() if el is not None else ''


def clean_text(s):
    s = s.replace('\u0007', '').replace('\u0008', '')
    s = s.replace(' ', ' ')
    s = re.sub(r'[ \t]+', ' ', s)
    s = re.sub(r'\n{3,}', '\n\n', s)
    return s.strip()


BOX = set('│─┼├┤┬┴┌┐└┘━┃┏┓┗┛┠┨┯┷┿╂╋')


def boxy(text):
    """HWP 표를 문자로 옮긴 별표(박스 문자 범벅)는 검색용으로 읽기 어려워 제외."""
    if not text:
        return True
    bad = sum(1 for ch in text if ch in BOX)
    return bad / len(text) > 0.02


def good_lines(lines):
    """HWP 표를 문자로 옮긴 줄(박스 문자 범벅)은 버리고 읽을 수 있는 줄만 남긴다."""
    out = []
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        if sum(1 for ch in ln if ch in BOX) / len(ln) > 0.08:
            continue
        out.append(re.sub(r'\s+', ' ', ln))
    return ' '.join(out)


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()[:16]


# ---------------------------------------------------------------- law xml
def parse_law(path, doc_id, title, kind, url):
    root = ET.parse(path).getroot()
    meta = {}
    info = root.find('기본정보')
    if info is not None:
        for t in ['법령ID', '공포일자', '공포번호', '시행일자', '제개정구분',
                  '법종구분', '소관부처', '법령명_한글']:
            el = info.find(t)
            if el is not None:
                meta[t] = cdata(el)
    articles = []
    for 단위 in root.iter('조문단위'):
        if cdata(단위.find('조문여부')) not in ('조문', ''):
            continue
        num = cdata(단위.find('조문번호'))
        if not num:
            continue
        branch = cdata(단위.find('조문가지번호'))
        title_el = cdata(단위.find('조문제목'))
        no = f'제{int(num)}조' + (f'의{int(branch)}' if branch and branch != '0' else '')
        parts, subs = [], []

        def walk(node):
            for child in node:
                tag = child.tag
                if tag == '조문내용':
                    txt = cdata(child)
                    if txt:
                        parts.append(txt)
                elif tag in ('항내용', '호내용', '목내용'):
                    txt = cdata(child)
                    if txt:
                        parts.append(txt)
                elif tag == '조문참고자료':
                    txt = cdata(child)
                    if txt:
                        subs.append(txt)
                elif tag in ('항', '호', '목'):
                    walk(child)
        walk(단위)
        lead = f'{no}({title_el})' if title_el else no
        body_parts = []
        for p in parts:
            if p == lead or p.startswith(lead):
                p = p[len(lead):].strip()
            if p:
                body_parts.append(p)
        text = '\n'.join(body_parts).strip()
        if not title_el and text.startswith('삭제'):
            continue
        articles.append({
            'no': no,
            'title': title_el,
            'text': text,
            'ref': re.sub(r'[^0-9]', '', num).zfill(4) + (branch if branch and branch != '0' else ''),
            'effective': cdata(단위.find('조문시행일자')) or meta.get('시행일자', ''),
        })
    addenda = []
    for 부 in root.iter('부칙단위'):
        chunks = [cdata(x) for x in 부.iter() if x.tag in ('부칙내용',) and cdata(x)]
        t = '\n'.join(chunks)
        if t:
            addenda.append(t)
    tables = []
    for 별 in root.iter('별표단위'):
        kind_tbl = cdata(별.find('별표구분'))
        name = cdata(별.find('별표제목'))
        body = good_lines([cdata(x) for x in 별.iter('별표내용')])
        if kind_tbl == '별표' and len(body) > 200 and 'hwp' not in body:
            tables.append({'no': cdata(별.find('별표번호')), 'title': name, 'text': body})
    return {
        'id': doc_id,
        'title': title,
        'kind': kind,
        'law_id': meta.get('법령ID', ''),
        'mst': os.path.basename(path),
        'promulgated': meta.get('공포일자', ''),
        'promulgation_no': meta.get('공포번호', ''),
        'effective': meta.get('시행일자', ''),
        'revision': meta.get('제개정구분', ''),
        'ministry': meta.get('소관부처', ''),
        'source_url': url,
        'retrieved': BUILT,
        'articles': articles,
        'addenda': addenda,
        'tables': tables,
        'stats': {'articles': len(articles), 'chars': sum(len(a['text']) for a in articles)},
    }


# ---------------------------------------------------------------- admrul xml
ART_RE = re.compile(r'^제(\d+)조(?:의(\d+))?(?:\(([^)]*)\))?')


def parse_admrul(path, doc_id, title, url):
    x = open(path, encoding='utf-8').read()
    basic = {}
    for t in ['행정규칙일련번호', '행정규칙명', '행정규칙종류', '발령일자', '발령번호',
              '제개정구분명', '소관부처명', '담당부서기관명', '시행일자', '현행여부']:
        m = re.search(rf'<{t}>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</{t}>', x, re.S)
        if m:
            basic[t] = m.group(1).strip()
    blocks = re.findall(r'<조문내용><!\[CDATA\[(.*?)\]\]></조문내용>', x, re.S)
    articles = []
    for b in blocks:
        b = re.sub(r'<img[^>]*>\s*</img>', '\n[표 — 국가법령정보센터 원문 참조]\n', b)
        b = clean_text(b)
        if not b:
            continue
        first = b.split('\n')[0].strip()
        if re.match(r'^제\d+[장절]', first):
            continue
        m = ART_RE.match(first)
        if not m:
            continue
        num, branch, ttl = m.group(1), m.group(2), (m.group(3) or '').strip()
        no = f'제{int(num)}조' + (f'의{int(branch)}' if branch else '')
        if '삭제' in first[:len(no) + 6]:
            continue
        body = b
        lead = f'{no}({ttl})' if ttl else no
        if body.startswith(lead):
            body = body[len(lead):].strip()
        articles.append({
            'no': no,
            'title': ttl,
            'text': body,
            'has_table_image': '[표 — 국가법령정보센터 원문 참조]' in body,
            'ref': num.zfill(3) + (branch or ''),
        })
    tables = []
    for m in re.finditer(r'<별표단위[^>]*>(.*?)</별표단위>', x, re.S):
        raw = m.group(1)
        name = cdata(ET.fromstring(f'<r>{raw}</r>').find('별표제목')) if '<별표제목>' in raw else ''
        if '<별표구분>별지</별표구분>' in raw:
            continue
        body = good_lines(re.findall(r'<!\[CDATA\[(.*?)\]\]>', raw, re.S))
        if len(body) > 300 and 'hwp' not in body:
            tables.append({'title': name or '별표', 'text': body})
    return {
        'id': doc_id,
        'title': title,
        'kind': '고시',
        'notice_no': basic.get('발령번호', ''),
        'notice_date': basic.get('발령일자', ''),
        'effective': basic.get('시행일자', ''),
        'ministry': basic.get('소관부처명', '보건복지부'),
        'dept': basic.get('담당부서기관명', ''),
        'revision': basic.get('제개정구분명', ''),
        'source_url': url,
        'retrieved': BUILT,
        'articles': articles,
        'tables': tables,
        'stats': {'articles': len(articles), 'chars': sum(len(a['text']) for a in articles)},
    }


# ---------------------------------------------------------------- guide pages
PAGE_TITLES = {
    1: '표지',
    2: '장기요양급여 이용 절차 한눈에 보기',
    3: '목차',
    4: '노인장기요양보험제도 소개 · 장기요양등급 구분',
    5: '장기요양급여 종류 — 재가급여',
    6: '장기요양급여 종류 — 시설급여 · 특별현금급여(가족요양비)',
    7: '등급별 이용 가능한 급여 종류 · 재원(운영자금)',
    8: '필수서류 수령 — 장기요양인정서',
    9: '개인별장기요양이용계획서 · 복지용구 급여확인서',
    10: '장기요양기관 선택 및 급여계약 · 급여 이용',
    11: '재가급여 월 한도액 · 방문요양 급여비용',
    12: '방문목욕 · 방문간호 급여비용',
    13: '주·야간보호 급여비용(1일당)',
    14: '주·야간보호 내 치매전담실 급여비용',
    15: '단기보호 급여비용 · 복지용구 연 한도액 · 가족요양비',
    16: '시설급여 급여비용(노인요양시설 · 치매전담실)',
    17: '치매전담형 노인요양공동생활가정 · 본인부담금',
    18: '참고사항 — 가산, 급여제공시간, 비급여대상',
    19: '맞춤형 상담지원',
    20: '가족상담지원',
    21: '방문간호 — 이용대상 · 방문간호지시서 발급비용',
    22: '단기보호',
    23: '복지용구 — 급여이용 절차 · 급여기준',
    24: '복지용구 품목별 사용 가능 햇수 · 급여한도',
    25: '배회감지기 안내',
    26: '통합재가서비스',
    27: '인지활동형 방문요양 · 장기요양 가족휴가제',
    28: '장기요양인정 유효기간 · 갱신신청 · 급여종류 변경',
    29: '장기요양급여 제한',
    30: '장기요양보험가입 자격 상실',
    31: '의료급여 수급권자 신청·계약절차 · 홈페이지에서 기관 찾기',
    32: '노인요양시설의 계약의사 제도',
    33: '급여계약통보서 인터넷 열람 서비스',
    34: '급여제공기록지 · 스마트장기요양 앱',
    35: '부정수급 신고 · 포상금',
    36: '요양보호사는 전문인력입니다',
    37: '요양보호사와 수급자의 상호 존중 · 장기요양요원 보호',
    38: '부록 — 건강보험 고령친화연구센터(전시체험관)',
    39: '부록 — 노인학대예방 안내',
    40: '노인학대 신고 — 나비새김(노인지킴이)',
    41: '부록 — 힘뇌체조 안내',
    42: '장기요양기관의 의무',
    43: '처분에 대한 이의 — 심사청구·재심사청구',
    44: '뒤표지',
}

RUNNING = [
    '장기요양급여 이용 안내', '01 장기요양급여 종류', '02 장기요양급여 이용 절차를 알아두세요',
    '03 장기요양급여비용 및 본인부담금을 확인하세요', '04 맞춤형 상담 서비스가 어르신을 찾아갑니다!',
    '05 이런 재가급여도 꼼꼼하게 확인하세요', '06 이것만은 꼭 알아두세요',
    '07 장기요양, 알고 누리면 든든합니다', '08 요양보호사는 전문인력입니다', '09 부록', '09 부        록',
]


def parse_guide():
    pages = json.load(open(os.path.join(RAW, 'guide-2026-pages.json'), encoding='utf-8'))
    out = []
    for i, t in enumerate(pages):
        n = i + 1
        lines = [ln.strip() for ln in clean_text(t).split('\n')]
        kept = []
        for ln in lines:
            if not ln:
                if kept and kept[-1] != '':
                    kept.append('')
                continue
            if ln == str(n) or re.fullmatch(r'\d{1,2}', ln):
                continue
            if ln in RUNNING:
                continue
            kept.append(ln)
        text = '\n'.join(kept).strip()
        out.append({'page': n, 'title': PAGE_TITLES.get(n, ''), 'text': text})
    return out


# ---------------------------------------------------------------- fees (2026)
BURDEN_COLS = ['일반(15%)', '40% 감경(9%)', '60% 감경·기타의료급여(6%)', '의료급여(면제)']

FEE_TABLES = [
    {
        'id': 'limit', 'page': 11,
        'title': '등급별 재가급여 월 한도액(2026.1.1. 기준)',
        'cols': ['등급', '월 한도액(원)'] + BURDEN_COLS,
        'rows': [
            ['1등급', '2,512,900', '376,930', '226,160', '150,770', '면제'],
            ['2등급', '2,331,200', '349,680', '209,800', '139,870', '면제'],
            ['3등급', '1,528,200', '229,230', '137,530', '91,690', '면제'],
            ['4등급', '1,409,700', '211,450', '126,870', '84,580', '면제'],
            ['5등급', '1,208,900', '181,330', '108,800', '72,530', '면제'],
            ['인지지원등급', '676,320', '101,440', '60,860', '40,570', '면제'],
        ],
        'note': '복지용구, 의사소견서·방문간호지시서 발급비용은 월 한도액에 포함되지 않습니다. 한도를 넘긴 금액은 전액 본인부담.',
    },
    {
        'id': 'visit-care', 'page': 11,
        'title': '방문요양 급여비용(1회 방문당, 2026.1.1. 기준)',
        'cols': ['급여제공시간', '급여비용(원)'] + BURDEN_COLS[:3],
        'rows': [
            ['30분 이상', '17,450', '2,610', '1,570', '1,040'],
            ['60분 이상', '25,320', '3,790', '2,270', '1,510'],
            ['90분 이상', '34,120', '5,110', '3,070', '2,040'],
            ['120분 이상', '43,430', '6,510', '3,900', '2,600'],
            ['150분 이상', '50,640', '7,590', '4,550', '3,030'],
            ['180분 이상', '57,020', '8,550', '5,130', '3,420'],
            ['210분 이상', '63,530', '9,520', '5,710', '3,810'],
            ['240분 이상', '70,080', '10,510', '6,300', '4,200'],
        ],
        'note': '치매가 있는 1~5등급은 인지활동형 방문요양을 120~180분 이용할 수 있습니다. 30~180분 급여는 1일 3회, 210~240분 급여는 1·2등급만 1일 1회.',
    },
    {
        'id': 'bath', 'page': 12,
        'title': '방문목욕 급여비용(1회 방문당, 2026.1.1. 기준)',
        'cols': ['구분', '급여비용(원)'] + BURDEN_COLS[:3],
        'rows': [
            ['목욕차량 이용 — 차량 내 목욕', '88,990', '13,340', '8,000', '5,330'],
            ['목욕차량 이용 — 가정 내 목욕', '80,230', '12,030', '7,220', '4,810'],
            ['목욕차량 미이용', '50,100', '7,510', '4,500', '3,000'],
        ],
        'note': '방문목욕은 주 1회까지(변실금·요실금 등은 초과 가능). 2인 이상 요양보호사가 60분 이상 제공 시 산정하고, 40~60분이면 80%만 적용.',
    },
    {
        'id': 'nurse', 'page': 12,
        'title': '방문간호 급여비용(1회 방문당, 2026.1.1. 기준)',
        'cols': ['급여제공시간', '급여비용(원)'] + BURDEN_COLS[:3],
        'rows': [
            ['15분 이상~30분 미만', '42,880', '6,430', '3,850', '2,570'],
            ['30분 이상~60분 미만', '53,770', '8,060', '4,830', '3,220'],
            ['60분 이상', '64,690', '9,700', '5,820', '3,880'],
        ],
        'note': '방문간호지시서 발급비용은 별도(이용안내 p.21).',
    },
    {
        'id': 'daycare', 'page': 13,
        'title': '주·야간보호 급여비용(1일당, 2026.1.1. 기준)',
        'cols': ['급여제공시간', '등급', '급여비용(원)'] + BURDEN_COLS[:3],
        'rows': [
            ['3~6시간 미만', '1등급', '41,820', '6,270', '3,760', '2,500'],
            ['3~6시간 미만', '2등급', '38,720', '5,800', '3,480', '2,320'],
            ['3~6시간 미만', '3등급', '35,740', '5,360', '3,210', '2,140'],
            ['3~6시간 미만', '4등급', '34,120', '5,110', '3,070', '2,040'],
            ['3~6시간 미만', '5등급', '32,490', '4,870', '2,920', '1,940'],
            ['3~6시간 미만', '인지지원', '32,490', '4,870', '2,920', '1,940'],
            ['6~8시간 미만', '1등급', '56,060', '8,400', '5,040', '3,360'],
            ['6~8시간 미만', '2등급', '51,930', '7,780', '4,670', '3,110'],
            ['6~8시간 미만', '3등급', '47,940', '7,190', '4,310', '2,870'],
            ['6~8시간 미만', '4등급', '46,300', '6,940', '4,160', '2,770'],
            ['6~8시간 미만', '5등급', '44,650', '6,690', '4,010', '2,670'],
            ['6~8시간 미만', '인지지원', '44,650', '6,690', '4,010', '2,670'],
            ['8~10시간 미만', '1등급', '69,730', '10,450', '6,270', '4,180'],
            ['8~10시간 미만', '2등급', '64,590', '9,680', '5,810', '3,870'],
            ['8~10시간 미만', '3등급', '59,640', '8,940', '5,360', '3,570'],
            ['8~10시간 미만', '4등급', '58,010', '8,700', '5,220', '3,480'],
            ['8~10시간 미만', '5등급', '56,360', '8,450', '5,070', '3,380'],
            ['8~10시간 미만', '인지지원', '56,360', '8,450', '5,070', '3,380'],
            ['10~13시간 이하', '1등급', '76,820', '11,520', '6,910', '4,600'],
            ['10~13시간 이하', '2등급', '71,160', '10,670', '6,400', '4,260'],
            ['10~13시간 이하', '3등급', '65,750', '9,860', '5,910', '3,940'],
            ['10~13시간 이하', '4등급', '64,090', '9,610', '5,760', '3,840'],
            ['10~13시간 이하', '5등급', '62,460', '9,360', '5,620', '3,740'],
            ['10~13시간 이하', '인지지원', '56,360', '8,450', '5,070', '3,380'],
            ['13시간 초과', '1등급', '82,370', '12,350', '7,410', '4,940'],
            ['13시간 초과', '2등급', '76,310', '11,440', '6,860', '4,570'],
            ['13시간 초과', '3등급', '70,500', '10,570', '6,340', '4,230'],
            ['13시간 초과', '4등급', '68,860', '10,320', '6,190', '4,130'],
            ['13시간 초과', '5등급', '67,240', '10,080', '6,050', '4,030'],
            ['13시간 초과', '인지지원', '56,360', '8,450', '5,070', '3,380'],
        ],
        'note': '3시간 미만 이용은 3~6시간 미만 금액의 80%. 미이용일은 월 5일까지 급여비용의 50%가 산정됩니다. 18시~22시 20%, 공휴일 30% 가산.',
    },
    {
        'id': 'dementia-day', 'page': 14,
        'title': '주·야간보호 내 치매전담실 급여비용(1일당, 2026.1.1. 기준)',
        'cols': ['급여제공시간', '등급', '급여비용(원)'] + BURDEN_COLS[:3],
        'rows': [
            ['3~6시간 미만', '2등급', '48,700', '7,300', '4,380', '2,920'],
            ['3~6시간 미만', '3등급', '44,960', '6,740', '4,040', '2,690'],
            ['3~6시간 미만', '4등급', '42,910', '6,430', '3,860', '2,570'],
            ['3~6시간 미만', '5등급', '40,850', '6,120', '3,670', '2,450'],
            ['3~6시간 미만', '인지지원', '40,850', '6,120', '3,670', '2,450'],
            ['6~8시간 미만', '2등급', '65,320', '9,790', '5,870', '3,910'],
            ['6~8시간 미만', '3등급', '60,290', '9,040', '5,420', '3,610'],
            ['6~8시간 미만', '4등급', '58,260', '8,730', '5,240', '3,490'],
            ['6~8시간 미만', '5등급', '56,170', '8,420', '5,050', '3,370'],
            ['6~8시간 미만', '인지지원', '56,170', '8,420', '5,050', '3,370'],
            ['8~10시간 미만', '2등급', '81,270', '12,190', '7,310', '4,870'],
            ['8~10시간 미만', '3등급', '75,010', '11,250', '6,750', '4,500'],
            ['8~10시간 미만', '4등급', '72,980', '10,940', '6,560', '4,370'],
            ['8~10시간 미만', '5등급', '70,890', '10,630', '6,380', '4,250'],
            ['8~10시간 미만', '인지지원', '70,890', '10,630', '6,380', '4,250'],
            ['10~13시간 이하', '2등급', '89,530', '13,420', '8,050', '5,370'],
            ['10~13시간 이하', '3등급', '82,700', '12,400', '7,440', '4,960'],
            ['10~13시간 이하', '4등급', '80,600', '12,090', '7,250', '4,830'],
            ['10~13시간 이하', '5등급', '78,550', '11,780', '7,060', '4,710'],
            ['10~13시간 이하', '인지지원', '70,890', '10,630', '6,380', '4,250'],
            ['13시간 초과', '2등급', '95,980', '14,390', '8,630', '5,750'],
            ['13시간 초과', '3등급', '88,700', '13,300', '7,980', '5,320'],
            ['13시간 초과', '4등급', '86,620', '12,990', '7,790', '5,190'],
            ['13시간 초과', '5등급', '84,570', '12,680', '7,610', '5,070'],
            ['13시간 초과', '인지지원', '70,890', '10,630', '6,380', '4,250'],
        ],
        'note': '치매전담실을 월 15일(1일 8시간) 이상 이용하면 월 한도액의 50% 범위에서 추가 산정. 인지지원등급은 월 9일 이상이면 30% 추가.',
    },
    {
        'id': 'respite', 'page': 15,
        'title': '단기보호 급여비용(1일당, 2026.1.1. 기준)',
        'cols': ['등급', '급여비용(원)'] + BURDEN_COLS[:3],
        'rows': [
            ['1등급', '74,060', '11,100', '6,660', '4,440'],
            ['2등급', '68,580', '10,280', '6,170', '4,110'],
            ['3등급', '63,350', '9,500', '5,700', '3,800'],
            ['4등급', '61,680', '9,250', '5,550', '3,700'],
            ['5등급', '60,000', '9,000', '5,400', '3,600'],
        ],
        'note': '월 9일 이내 이용. 1년에 4회까지 1회 9일 이내로 연장 가능(연장분은 월 한도액과 무관).',
    },
    {
        'id': 'facility', 'page': 16,
        'title': '시설급여 급여비용(1일당·30일 기준, 2026.1.1. 기준)',
        'cols': ['구분', '등급', '1일당', '월(30일)', '일반 20%', '40% 감경 12%', '60% 감경·기타의료급여 8%'],
        'rows': [
            ['노인요양시설 · 요양보호사 2.1명당 1명 이상', '1등급', '93,070', '2,792,100', '558,420', '335,050', '223,360'],
            ['노인요양시설 · 요양보호사 2.1명당 1명 이상', '2등급', '86,340', '2,590,200', '518,040', '310,820', '207,210'],
            ['노인요양시설 · 요양보호사 2.1명당 1명 이상', '3등급', '81,540', '2,446,200', '489,240', '293,540', '195,690'],
            ['노인요양시설 · 요양보호사 2.1명당 1명 미만', '1등급', '88,520', '2,655,600', '531,120', '318,670', '212,440'],
            ['노인요양시설 · 요양보호사 2.1명당 1명 미만', '2등급', '82,120', '2,463,600', '492,720', '295,630', '197,080'],
            ['노인요양시설 · 요양보호사 2.1명당 1명 미만', '3등급', '77,540', '2,326,200', '465,240', '279,140', '186,090'],
            ['노인요양공동생활가정', '1등급', '74,590', '2,237,700', '447,540', '268,520', '179,010'],
            ['노인요양공동생활가정', '2등급', '69,210', '2,076,300', '415,260', '249,150', '166,100'],
            ['노인요양공동생활가정', '3등급', '63,800', '1,914,000', '382,800', '229,680', '153,120'],
        ],
        'note': '4·5등급이 시설급여를 이용하면 3등급 급여비용 적용. 입원·외박 시 해당 급여비용의 50%(1회 10일, 월 15일까지).',
    },
    {
        'id': 'facility-dementia-a', 'page': 16,
        'title': '노인요양시설 내 치매전담실 급여비용 — 가형(2026.1.1. 기준)',
        'cols': ['등급', '1일당', '월(30일)', '일반 20%', '40% 감경 12%', '60% 감경·기타의료급여 8%'],
        'rows': [
            ['2등급', '96,950', '2,908,500', '581,700', '349,020', '232,680'],
            ['3등급~5등급', '89,400', '2,682,000', '536,400', '321,840', '214,560'],
        ],
        'note': '',
    },
    {
        'id': 'facility-dementia-b', 'page': 16,
        'title': '노인요양시설 내 치매전담실 급여비용 — 나형(2026.1.1. 기준)',
        'cols': ['등급', '1일당', '월(30일)', '일반 20%', '40% 감경 12%', '60% 감경·기타의료급여 8%'],
        'rows': [
            ['2등급', '90,160', '2,704,800', '540,960', '324,570', '216,380'],
            ['3등급~5등급', '83,140', '2,494,200', '498,840', '299,300', '199,530'],
        ],
        'note': '',
    },
    {
        'id': 'facility-dementia-group', 'page': 17,
        'title': '치매전담형 노인요양공동생활가정 급여비용(2026.1.1. 기준)',
        'cols': ['등급', '1일당', '월(30일)', '일반 20%', '40% 감경 12%', '60% 감경·기타의료급여 8%'],
        'rows': [
            ['2등급', '85,790', '2,573,700', '514,740', '308,840', '205,890'],
            ['3등급~5등급', '79,100', '2,373,000', '474,600', '284,760', '189,840'],
        ],
        'note': '',
    },
    {
        'id': 'burden', 'page': 17,
        'title': '본인부담률(2026.1.1. 기준)',
        'cols': ['구분', '일반', '40% 감경', '60% 감경', '기타의료급여', '의료급여(기초생활)'],
        'rows': [
            ['재가급여', '15%', '9%', '6%', '6%', '면제'],
            ['시설급여', '20%', '12%', '8%', '8%', '면제'],
            ['복지용구(기타재가급여)', '15%', '9%', '6%', '6%', '면제'],
        ],
        'note': '40% 감경: 가입자종류·가구원수별 산정보험료 순위 25% 초과~50% 이하. 60% 감경: 순위 25% 이하 또는 건강보험 본인부담액 경감 인정자. 감경은 공단이 매월 말 확인해 직권 적용.',
    },
    {
        'id': 'goods', 'page': 15,
        'title': '복지용구 연 한도액 · 가족요양비(2026년)',
        'cols': ['구분', '금액'],
        'rows': [
            ['복지용구 연 한도액', '연 160만원(최초 인정유효기간 개시일부터 1년 단위)'],
            ['가족요양비', '월 240,450원'],
            ['종일 방문요양 1회', '98,860원(본인부담 15% = 14,820원)'],
        ],
        'note': '복지용구 한도를 넘긴 금액은 전액 본인부담. 가족요양비 근거는 고시 제79조.',
    },
    {
        'id': 'extra-limit', 'page': '13·14·11',
        'title': '월 한도액 추가 산정(한도를 넘겨 더 이용)',
        'cols': ['사유', '추가 범위'],
        'rows': [
            ['주·야간보호 내 치매전담실 월 15일(1일 8시간) 이상', '월 한도액의 50%'],
            ['주·야간보호 월 15일(1일 8시간) 이상 — 1·2등급', '월 한도액의 10%'],
            ['주·야간보호 월 15일(1일 8시간) 이상 — 3~5등급', '월 한도액의 20%'],
            ['인지지원등급, 치매전담실 월 9일(1일 8시간) 이상', '월 한도액의 30%'],
            ['가정방문형 통합재가서비스(한도 80% 이상 이용 등)', '월 한도액의 10%'],
            ['장기요양 가족휴가제(1년 12일)', '월 한도액과 무관'],
        ],
        'note': '가족인 요양보호사에게 방문요양을 받은 달은 주·야간보호 추가 산정이 되지 않습니다. 통합재가 10%와 위 추가 산정은 중복되지 않습니다(고시 제13조⑦~⑩).',
    },
]


# ---------------------------------------------------------------- synonyms
SYNONYMS = {
    '가족요양': ['가족요양비', '가족인 요양보호사', '가족인요양보호사', '가족 요양보호사', '특별현금급여', '240,450'],
    '엄마 돌봄': ['가족요양', '가족요양비', '가족인 요양보호사', '방문요양'],
    '아버지 돌봄': ['가족요양', '가족요양비', '가족인 요양보호사', '방문요양'],
    '부모 돌봄': ['가족요양', '가족요양비', '재가급여', '방문요양'],
    '돈 얼마': ['급여비용', '수가', '한도액', '본인부담금'],
    '얼마': ['급여비용', '본인부담금', '한도액'],
    '수가': ['급여비용', '수가'],
    '수가표': ['급여비용', '금액'],
    '급여비': ['급여비용'],
    '비용': ['급여비용', '본인부담금'],
    '한도': ['월 한도액', '연 한도액'],
    '한도액': ['월 한도액', '재가급여 월 한도액'],
    '월 한도': ['재가급여 월 한도액'],
    '본인부담': ['본인부담금', '본인부담률'],
    '감경': ['본인부담금 감경', '40% 감경', '60% 감경'],
    '할인': ['본인부담금 감경', '감경'],
    '깎이는 거': ['감산', '감액', '감액산정'],
    '깎아': ['감산', '감액'],
    '까이는': ['감산', '감액'],
    '삭감': ['감산', '감액', '감액산정'],
    '가산': ['가산', '가산산정', '가산금'],
    '더 받는': ['가산', '가산산정'],
    '야간': ['22시 이후', '야간직원배치 가산', '심야'],
    '일요일': ['일요일 가산', '공휴일 가산'],
    '공휴일': ['공휴일 가산', '유급휴일'],
    '기구': ['복지용구', '품목'],
    '침대': ['전동침대', '수동침대', '복지용구'],
    '지팡이': ['지팡이', '복지용구'],
    '휠체어': ['수동휠체어', '복지용구'],
    '보행기': ['성인용보행기', '복지용구'],
    '욕조': ['이동욕조', '목욕리프트', '방문목욕'],
    '배회': ['배회감지기', '치매'],
    '치매': ['치매전담실', '인지활동형', '치매전문교육'],
    '인지': ['인지활동형', '인지지원등급', '인지활동형 방문요양'],
    '목욕': ['방문목욕', '목욕서비스 가산'],
    '간호': ['방문간호', '간호사배치 가산'],
    '주야간': ['주·야간보호', '주야간보호'],
    '데이케어': ['주·야간보호'],
    '단기': ['단기보호'],
    '시설': ['시설급여', '노인요양시설'],
    '요양원': ['노인요양시설', '시설급여'],
    '요양병원': ['노인요양시설', '시설급여'],
    '입소': ['시설급여', '입소'],
    '등급': ['장기요양등급', '등급판정'],
    '등급판정': ['장기요양등급', '등급판정위원회'],
    '신청': ['장기요양인정 신청', '인정신청'],
    '이의신청': ['심사청구', '재심사청구', '이의'],
    '불복': ['심사청구', '재심사청구', '행정소송'],
    '유효기간': ['장기요양인정 유효기간', '갱신신청'],
    '갱신': ['갱신신청', '유효기간'],
    '계약': ['급여계약', '계약서'],
    '해지': ['급여계약 해지', '계약 해지'],
    '퇴소': ['급여계약 해지', '시설급여'],
    '기록지': ['급여제공기록지'],
    '명세서': ['급여비용 명세서'],
    '부당청구': ['부당청구', '포상금', '신고'],
    '신고': ['부당청구 신고', '포상금', '노인학대 신고'],
    '학대': ['노인학대', '학대 신고'],
    '거부': ['급여 제공 거부', '장기요양기관의 의무'],
    '자격': ['장기요양보험가입', '자격 상실', '피부양자'],
    '외국인': ['외국인 가입제외', '가입 제외 신청'],
    '의료급여': ['의료급여 수급권자', '기타의료급여', '본인부담 면제'],
    '기초생활': ['의료급여 수급권자', '본인부담 면제'],
    '체납': ['보험료 체납', '급여 제한'],
    '제한': ['장기요양급여 제한', '급여 제한'],
    '환수': ['환수', '부당이득'],
    '가족휴가': ['장기요양 가족휴가제', '종일 방문요양', '단기보호'],
    '휴가': ['장기요양 가족휴가제', '종일 방문요양'],
    '종일': ['종일 방문요양'],
    '통합재가': ['통합재가서비스', '가정방문형 통합재가서비스'],
    '방문요양': ['방문요양', '요양보호사'],
    '요양보호사': ['요양보호사', '장기요양요원'],
    '선임': ['선임 요양보호사', '선임 요양보호사 수당'],
    '장기근속': ['장기근속 장려금'],
    '인건비': ['인건비 지출비율'],
    '원거리': ['원거리교통비용', '섬지역'],
    '섬': ['원거리교통비용', '인력수급취약지역'],
    '계약의사': ['계약의사 활동비용', '계약의사'],
    '의사소견서': ['의사소견서 발급비용'],
    '지시서': ['방문간호지시서', '방문간호지시서 발급비용'],
    '정원초과': ['정원초과 감액', '정원초과운영'],
    '인력': ['인력배치기준', '인력추가배치 가산'],
    '배치': ['인력배치기준', '인력추가배치 가산'],
    '보험': ['장기요양보험료', '보험료율'],
    '보험료': ['장기요양보험료', '0.9448%'],
    '재원': ['장기요양보험료', '국가 및 지방자치단체 부담금'],
    '연 한도': ['복지용구 연 한도액', '160만원'],
    '구입': ['복지용구 구입', '사용 가능 햇수'],
    '대여': ['복지용구 대여', '사용 가능 햇수'],
    '리프트': ['목욕리프트'],
    '미끄럼': ['미끄럼방지용품'],
    '기저귀': ['기저귀센서', '요실금팬티'],
    '유효': ['장기요양인정 유효기간'],
    '상담': ['맞춤형 상담지원', '가족상담지원'],
    '이용절차': ['장기요양급여 이용 절차', '급여계약'],
    '급여종류': ['장기요양급여의 종류', '재가급여', '시설급여'],
    '급성기': ['급성기 질환', '심의 보류', '기각'],
    '급성기 질환': ['급성기 질환', '심의 보류', '최근 6개월', '입원·수술'],
    '노인성 질병': ['노인성 질병', '노인성질병의 종류', '치매', '파킨슨병', '뇌혈관질환'],
    '방문조사': ['방문조사', '인정조사', '조사항목'],
    '평가': ['평가지표', '평가매뉴얼', '평가기준', '다빈도 Q&A'],
    '평가지표': ['평가지표', '평가기준', '평가매뉴얼'],
    '지표': ['평가지표', '평가기준'],
    '부당청구': ['부당청구', '부당청구 사례', '다빈도 부당청구', '감액', '포상금', '신고'],
    '부당청구 사례': ['부당청구 사례', '다빈도 부당청구 사례', '적용기준'],
    '전산': ['급여제공관리', '전산 도입', '스마트장기요양', '재가급여전자관리시스템'],
    '급여제공관리': ['급여제공관리', '급여제공관리 전산', '공동인증서'],
    '계약통보서': ['급여계약통보서', '계약통보서', '급여계약'],
    '지정': ['장기요양기관의 지정', '지정갱신', '변경지정'],
    '지정갱신': ['지정의 갱신', '지정갱신', '유효기간'],
    '휴폐업': ['휴·폐업', '휴업', '폐업 신고'],
    '청구': ['급여비용 청구', '청구방법', '청구명세서'],
    '심사': ['급여비용 심사', '현지확인심사', '재심사 조정청구'],
    '가족 돌봄': ['가족 돌봄 안내서', '가족 돌봄', '돌봄'],
    '돌봄': ['가족 돌봄', '일상생활 돌봄', '질환 돌봄'],
    '욕창': ['욕창', '욕창 관리', '욕창예방'],
    '낙상': ['낙상', '낙상 관리', '낙상예방'],
    '치매 돌봄': ['치매', '치매 수급자', '정신행동증상', '배회'],
    '배회': ['배회', '배회감지기', '실종 예방'],
    '연하': ['삼킴장애', '연하장애', '식사하기'],
    '식사': ['식사하기', '삼킴장애', '식사도움'],
    '복지용구사업소': ['복지용구사업소', '관리책임자', '시설·설비 기준'],
}

CHIPS = ['가족요양', '월 한도액', '본인부담 감경', '가산·감산', '방문요양·목욕·간호', '주야간보호', '복지용구',
         '등급판정·이의신청', '평가 지표', '부당청구', '급성기 질환', '가족 돌봄']

CHIP_QUERIES = {
    '가족요양': '가족요양비',
    '월 한도액': '월 한도액',
    '본인부담 감경': '본인부담금 감경',
    '가산·감산': '가산 감액산정',
    '방문요양·목욕·간호': '방문요양 방문목욕 방문간호',
    '주야간보호': '주야간보호',
    '복지용구': '복지용구',
    '등급판정·이의신청': '등급판정 이의신청',
    '평가 지표': '평가지표 평가기준',
    '부당청구': '부당청구',
    '급성기 질환': '급성기 질환',
    '가족 돌봄': '가족 돌봄',
}


def main():
    os.makedirs(KB, exist_ok=True)
    os.makedirs(os.path.join(APP, 'icons'), exist_ok=True)

    act = parse_law(os.path.join(RAW, 'law-act.xml'), 'act', '노인장기요양보험법', '법률',
                    LAW_URL + '노인장기요양보험법')
    decree = parse_law(os.path.join(RAW, 'law-decree.xml'), 'decree', '노인장기요양보험법 시행령', '대통령령',
                       LAW_URL + '노인장기요양보험법 시행령')
    rule = parse_law(os.path.join(RAW, 'law-rule.xml'), 'rule', '노인장기요양보험법 시행규칙', '보건복지부령',
                     LAW_URL + '노인장기요양보험법 시행규칙')
    notice = parse_admrul(os.path.join(RAW, 'notice-standards.xml'), 'notice',
                          '장기요양급여 제공기준 및 급여비용 산정방법 등에 관한 고시',
                          ADM_URL + '2100000285470')
    goods = parse_admrul(os.path.join(RAW, 'notice-welfare-goods.xml'), 'goods',
                         '복지용구 급여범위 및 급여기준 등에 관한 고시',
                         ADM_URL + '2100000273384')
    guide = parse_guide()

    # ---- write per-source json
    def dump(name, obj):
        with open(os.path.join(KB, name), 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)

    guide_obj = {
        'id': 'guide',
        'title': '2026 장기요양급여 이용 안내',
        'issuer': '국민건강보험공단',
        'basis': '2026.1.1. 기준',
        'pages_total': len(guide),
        'source_url': 'https://ligsystemup.kdtidc.com/e-book/2026%EC%9E%A5%EA%B8%B0%EC%9A%94%EC%96%91%EA%B8%89%EC%97%AC%EC%9D%B4%EC%9A%A9_ebook/index.html',
        'pdf': 'docs/ltc-knowledge/raw/guide-2026.pdf',
        'retrieved': BUILT,
        'pages': guide,
        'stats': {'pages': len(guide), 'chars': sum(len(p['text']) for p in guide)},
    }
    dump('guide-2026.json', guide_obj)
    dump('law-act.json', act)
    dump('law-decree.json', decree)
    dump('law-rule.json', rule)
    dump('notice-standards.json', notice)
    dump('notice-welfare-goods.json', goods)
    dump('fees-2026.json', {'basis': '2026.1.1. 기준 · 2026 장기요양급여 이용 안내 p.11~17',
                            'source': 'guide-2026', 'tables': FEE_TABLES})
    dump('synonyms.json', {'note': '구어체·동의어 →표준 용어 확장 사전(웹앱 검색과 채팅 질의에 함께 사용)',
                           'map': SYNONYMS, 'chips': CHIPS, 'chip_queries': CHIP_QUERIES})

    # ---- markdown of the guide
    md = ['# 2026 장기요양급여 이용 안내 (전 44쪽 텍스트)', '',
          '- 발행: 국민건강보험공단 · 기준일 2026.1.1.', '- 원본: e-book PDF 44쪽', '']
    for p in guide:
        md.append(f'## p.{p["page"]} {p["title"]}')
        md.append('')
        md.append(p['text'] if p['text'] else '_(이미지로만 구성된 페이지)_')
        md.append('')
    open(os.path.join(KB, 'guide-2026.md'), 'w', encoding='utf-8').write('\n'.join(md))

    # ---- unified entries
    entries = []
    tab_of = {'guide': 'book', 'act': 'law', 'decree': 'law', 'rule': 'law', 'notice': 'notice', 'goods': 'notice'}
    fee_by_page = {}
    for t in FEE_TABLES:
        pg = t['page']
        for part in str(pg).split('·'):
            fee_by_page.setdefault(part, []).append(t['id'])

    for p in guide:
        if not p['text']:
            continue
        entries.append({
            'id': f"guide-{p['page']}",
            'src': 'guide', 'tab': 'book',
            'badge': f"이용안내 p.{p['page']}",
            'title': p['title'],
            'text': p['text'],
            'url': guide_obj['source_url'],
            'page': p['page'],
            'tables': fee_by_page.get(str(p['page']), []),
        })

    SHORT = {'act': '노인장기요양보험법', 'decree': '시행령', 'rule': '시행규칙',
             'notice': '제공기준·산정 고시', 'goods': '복지용구 고시'}

    def law_entries(doc):
        out = []
        label = SHORT.get(doc['id'], doc['title'])
        for a in doc['articles']:
            badge = f"{label} {a['no']}"
            out.append({
                'id': f"{doc['id']}-{a['no']}",
                'src': doc['id'], 'tab': 'law', 'badge': badge,
                'title': f"{a['no']}({a['title']})" if a['title'] else a['no'],
                'text': a['text'], 'url': doc['source_url'],
            })
        for ti, t in enumerate(doc['tables'], start=1):
            out.append({
                'id': f"{doc['id']}-byul-{t.get('no') or ti}-{ti}",
                'src': doc['id'], 'tab': 'law',
                'badge': f"{label} 별표{t['no']}",
                'title': t['title'], 'text': t['text'], 'url': doc['source_url'],
            })
        return out

    entries += law_entries(act) + law_entries(decree) + law_entries(rule)

    # 고시의 급여비용 조문은 금액표가 이미지라서, 같은 기준의 2026 금액표(이용안내)를 함께 붙인다
    NOTICE_FEE_TABLES = {
        'notice-제13조': ['limit', 'extra-limit'],
        'notice-제18조': ['visit-care'],
        'notice-제25조': ['bath'],
        'notice-제26조': ['bath'],
        'notice-제28조': ['nurse'],
        'notice-제31조': ['daycare'],
        'notice-제37조': ['respite'],
        'notice-제44조': ['facility', 'facility-dementia-a', 'facility-dementia-b'],
        'notice-제74조': ['dementia-day'],
        'notice-제79조': ['goods'],
    }
    for doc in (notice, goods):
        label = SHORT[doc['id']]
        for a in doc['articles']:
            eid = f"{doc['id']}-{a['no']}"
            item = {
                'id': eid,
                'src': doc['id'], 'tab': 'notice',
                'badge': f"{label} {a['no']}",
                'title': f"{a['no']}({a['title']})" if a['title'] else a['no'],
                'text': a['text'], 'url': doc['source_url'],
            }
            if eid in NOTICE_FEE_TABLES:
                item['tables'] = NOTICE_FEE_TABLES[eid]
                item['table_note'] = '같은 기준의 2026년 금액표입니다(2026 장기요양급여 이용 안내).'
            entries.append(item)
        for i, t in enumerate(doc['tables']):
            entries.append({
                'id': f"{doc['id']}-byul-{i + 1}",
                'src': doc['id'], 'tab': 'notice',
                'badge': f"{label} 별표",
                'title': t['title'], 'text': t['text'], 'url': doc['source_url'],
            })

    # ---------------------------------------------------------------- 추가 수집분
    # 2025 기관 업무 안내(이미지 PDF → 목차·장 구성·일부 페이지 전사), 가족 돌봄 안내서(전사),
    # 복지용구 급여제품 안내(텍스트 추출분), 평가·민원·전산 Q&A 사례집, 부당청구 사례,
    # 홈페이지 제도안내 페이지, 공지사항·급여기준조회.
    def load(name):
        path = os.path.join(RAW, name)
        if not os.path.exists(path):
            print('missing', file=name)
            return None
        return json.load(open(path, encoding='utf-8'))

    def first_line(txt, maxlen=70):
        for ln in str(txt).split('\n'):
            ln = ln.strip()
            if len(ln) > 6:
                return ln[:maxlen]
        return ''

    extra_meta = []

    b25 = load('book-2025.json')
    if b25:
        titles = {
            'toc': ('업무안내 목차', '2025년 장기요양기관 업무 안내 — 목차와 장 구성'),
            'ch1': ('업무안내 제1장', '제1장 장기요양기관의 지정(2025년 업무 안내 p.8~29)'),
            'ch2': ('업무안내 제2장', '제2장 장기요양기관 운영(p.30~57)'),
            'ch3': ('업무안내 제3장', '제3장 장기요양 급여제공계획 및 계약관리(p.58~67)'),
            'ch4': ('업무안내 제4장', '제4장 장기요양급여비용 청구(p.68~101)'),
            'ch5': ('업무안내 제5장', '제5장 장기요양급여비용 심사(p.102~113)'),
            'ch6': ('업무안내 제6장', '제6장 장기요양기관 평가(p.114~)'),
            'p24': ('업무안내 p.24', '복지용구사업소 시설·설비 및 인력 기준'),
        }
        for sec in b25['sections']:
            badge, title = titles.get(sec['key'], ('업무안내', first_line(sec['text'])))
            entries.append({
                'id': f"book2025-{sec['key']}", 'src': 'book2025', 'tab': 'book',
                'badge': badge, 'title': title, 'text': sec['text'], 'url': b25['url'],
                'note': b25['note'] if sec['key'] != 'p24' else '',
            })
        extra_meta.append({'id': 'book2025', 'title': b25['title'], 'file': 'book-2025.json',
                           'pages': b25['pages_total'], 'url': b25['url'], 'note': b25['note']})

    fam = load('book-family.json')
    if fam:
        for p in fam['pages']:
            if len(p['text']) < 80:
                continue
            line = p['text'].split('\n')[0].strip()
            title = re.sub(r'^\d{2}\s*', '', line).strip()
            if len(title) < 3:
                title = first_line(p['text'])
            entries.append({
                'id': f"family-{p['page']}", 'src': 'family', 'tab': 'book',
                'badge': f"가족 돌봄 p.{p['page']}", 'title': title[:70],
                'text': p['text'], 'url': fam['url'], 'page': p['page'],
            })
        extra_meta.append({'id': 'family', 'title': fam['title'], 'file': 'book-family.json',
                           'pages': fam['pages_total'], 'url': fam['url'], 'note': fam['note']})

    gd = load('book-goods-2026.json')
    if gd:
        gd_titles = {
            3: '복지용구 품목 한눈에 보기', 4: '머리말', 6: '복지용구 관련 근거(시행령 제9조·시행규칙 제19조·고시)',
            8: '복지용구 급여대상자·급여방식·본인부담률·연한도액', 9: '복지용구 이용 전 반드시 알아야 하는 사항',
            10: '복지용구 이용 중 반드시 알아야 하는 사항', 11: '복지용구 이용절차', 12: '복지용구 계약·청구·기록지',
            13: '복지용구 품목별 사용가능햇수·구입/대여 구분',
        }
        for p in gd['pages']:
            entries.append({
                'id': f"goods2026-{p['page']}", 'src': 'goods2026', 'tab': 'book',
                'badge': f"복지용구 안내 p.{p['page']}",
                'title': gd_titles.get(p['page'], first_line(p['text'])),
                'text': p['text'], 'url': gd['url'], 'page': p['page'],
            })
        extra_meta.append({'id': 'goods2026', 'title': gd['title'], 'file': 'book-goods-2026.json',
                           'pages': gd['pages_total'], 'url': gd['url'], 'note': gd['note']})

    QA_SETS = [
        ('qa-facility.json', 'qafac', '시설 Q&A', '시설급여 평가 Q&A'),
        ('qa-homecare.json', 'qahome', '재가 Q&A', '재가급여 평가 Q&A'),
        ('qa-minwon.json', 'qaminwon', '민원상담', '민원상담 사례'),
        ('qa-paymgmt.json', 'qapm', '급여제공관리 Q&A', '급여제공관리 전산 Q&A'),
    ]
    for fname, src, short, label in QA_SETS:
        d = load(fname)
        if not d:
            continue
        entries.append({
            'id': f'{src}-intro', 'src': src, 'tab': 'qa',
            'badge': short, 'title': d['title'],
            'text': f"{d['title']} — {d.get('issuer', '')} · {d.get('published', '')} 게시. "
                    f"문항 {len(d['items'])}개를 질문·답변 단위로 나누어 담았습니다. "
                    f"질문 낱말로 찾으면 해당 문항 카드가 열립니다.",
            'url': d['url'],
        })
        for qi, it in enumerate(d['items'], start=1):
            ch = it.get('ch') or it.get('cat') or ''
            no = it.get('no', '')
            badge = f"{short} {no}" if no != '' else short
            text = ((f'[{ch}]\n' if ch else '') + it['a']).strip()
            entries.append({
                'id': f"{src}-{qi}",
                'src': src, 'tab': 'qa', 'badge': badge,
                'title': it['q'], 'text': text, 'url': d['url'],
            })
        extra_meta.append({'id': src, 'title': d['title'], 'file': fname,
                           'items': len(d['items']), 'url': d['url'],
                           'published': d.get('published', '')})

    mc = load('misconduct-2026.json')
    if mc:
        for i, c in enumerate(mc['cases']):
            entries.append({
                'id': f"misconduct-{i + 1}", 'src': 'misconduct', 'tab': 'news',
                'badge': f"부당청구 {c['quarter'].split(' · ')[0].replace('2026년 ', '')}",
                'title': c['title'], 'text': c['text'], 'url': mc['url'],
            })
        extra_meta.append({'id': 'misconduct', 'title': mc['title'], 'file': 'misconduct-2026.json',
                           'items': len(mc['cases']), 'url': mc['url']})

    web = load('web-pages.json')
    if web:
        n_web = 0
        for page in web['pages']:
            for i, sec in enumerate(page['sections']):
                t = sec['text']
                if len(t) < 60 or t.startswith('본문 바로가기') or '분야별 업무 사이트' in t[:80]:
                    continue
                title = sec['title'].strip() or page['label']
                if title == page['label']:
                    title = first_line(t) or title
                entries.append({
                    'id': f"web-{page['id']}-{i + 1}", 'src': 'web', 'tab': 'web',
                    'badge': f"제도안내 · {page['label']}", 'title': title[:80],
                    'text': t, 'url': page['url'],
                })
                n_web += 1
        extra_meta.append({'id': 'web', 'title': '노인장기요양보험 홈페이지 제도안내', 'file': 'web-pages.json',
                           'items': n_web, 'url': 'https://www.longtermcare.or.kr/npbs/e/b/201/npeb201m01.web?menuId=npe0000002728'})

    bd = load('notices.json')
    if bd:
        for it in bd['items']:
            text = it['body'].strip()
            if it['files']:
                text += '\n[첨부] ' + ', '.join(f['name'] for f in it['files'])
            entries.append({
                'id': f"board-{it['id']}", 'src': 'board', 'tab': 'news',
                'badge': f"공지 {it['date']}", 'title': it['title'], 'text': text, 'url': it['url'],
            })
        extra_meta.append({'id': 'board', 'title': '홈페이지 공지사항(최근 글)', 'file': 'notices.json',
                           'items': len(bd['items']), 'url': 'https://www.longtermcare.or.kr/npbs/cms/board/board/Board.jsp?communityKey=B0163'})

    ps = load('paystd.json')
    if ps:
        for it in ps['items']:
            body = it['body']
            body = re.sub(r'^급여기준조회 상세보기\n', '', body)
            entries.append({
                'id': f"paystd-{it['no']}", 'src': 'paystd', 'tab': 'news',
                'badge': f"급여기준 {it['date']}", 'title': it['title'],
                'text': body, 'url': it['url'],
            })
        extra_meta.append({'id': 'paystd', 'title': '급여기준조회 최근 공고', 'file': 'paystd.json',
                           'items': len(ps['items']), 'url': 'https://www.longtermcare.or.kr/npbs/r/h/101/openPaymtStdInq.web?menuId=npe0000002744'})

    dump('entries.json', {'built': BUILT, 'count': len(entries), 'entries': entries})

    # ---- search index: term -> entry ids (title 4점, badge 3점, 본문 1점)
    STOP = set('그리고 또한 그러나 이나 및 등 것 수 때 경우 위 다음 따라 대한 관하여 관련 의한 하여 있는 없다 한다 된다 같은 이를 이는 여부 사람 자가 자는 것을 에서 으로 하고 하며'.split())
    index = {}

    def tokens(s):
        s = re.sub(r'[^0-9A-Za-z가-힣]+', ' ', s)
        for w in s.split():
            w = w.strip()
            if len(w) >= 2 and w not in STOP:
                yield w
    for e in entries:
        for w in set(tokens(e['title'])):
            index.setdefault(w, {})
            index[w][e['id']] = index[w].get(e['id'], 0) + 4
        for w in set(tokens(e['badge'])):
            index.setdefault(w, {})
            index[w][e['id']] = index[w].get(e['id'], 0) + 3
        for w in set(tokens(e['text'])):
            index.setdefault(w, {})
            index[w][e['id']] = index[w].get(e['id'], 0) + 1
    compact = {k: sorted(v.items(), key=lambda kv: -kv[1])[:15]
               for k, v in index.items() if 1 < len(v) <= 120}
    dump('search-index.json', {'built': BUILT, 'terms': len(compact),
                               'note': 'term → [[entry_id, 가중치], …] 제목 4점·출처 3점·본문 1점. 문서 1개만 걸리는 용어와 120개 초과(흔한 말)는 제외, 상위 15개만 수록',
                               'index': compact})

    # ---- sources.json
    sources = {
        'built': BUILT,
        'collection': 'docs/ltc-knowledge/raw/ (원본 XML·PDF·페이지 텍스트)',
        'items': [
            {'id': 'guide', 'title': guide_obj['title'], 'issuer': '국민건강보험공단',
             'basis': '2026.1.1.', 'pages': len(guide), 'url': guide_obj['source_url'],
             'file': 'guide-2026.json', 'raw': 'raw/guide-2026.pdf', 'sha256_16': sha(os.path.join(RAW, 'guide-2026.pdf'))},
            {'id': 'act', 'title': act['title'], 'kind': '법률', '공포': '2026-05-26 제21690호',
             '시행': '2026-11-27', 'mst': '286217', 'articles': act['stats']['articles'],
             'url': act['source_url'], 'file': 'law-act.json', 'api': 'DRF target=law&MST=286217'},
            {'id': 'decree', 'title': decree['title'], 'kind': '대통령령', '공포': '2026-05-12',
             '시행': '2026-05-12', 'mst': '286011', 'articles': decree['stats']['articles'],
             'url': decree['source_url'], 'file': 'law-decree.json', 'api': 'DRF target=law&MST=286011'},
            {'id': 'rule', 'title': rule['title'], 'kind': '보건복지부령', '공포': '2025-12-12',
             '시행': '2025-12-12', 'mst': '280315', 'articles': rule['stats']['articles'],
             'url': rule['source_url'], 'file': 'law-rule.json', 'api': 'DRF target=law&MST=280315'},
            {'id': 'notice', 'title': notice['title'], 'kind': '보건복지부 고시',
             '발령': f"제{notice['notice_no']}호({notice['notice_date']})", '시행': notice['effective'],
             'articles': notice['stats']['articles'], 'url': notice['source_url'],
             'file': 'notice-standards.json', 'api': 'DRF target=admrul&ID=2100000285470'},
            {'id': 'goods', 'title': goods['title'], 'kind': '보건복지부 고시',
             '발령': f"제{goods['notice_no']}호({goods['notice_date']})", '시행': goods['effective'],
             'articles': goods['stats']['articles'], 'url': goods['source_url'],
             'file': 'notice-welfare-goods.json', 'api': 'DRF target=admrul&ID=2100000273384'},
        ],
        'not_collected': [
            {'title': '2025년 장기요양기관 업무 안내 e-book 189쪽 본문 전체',
             'why': 'PDF가 이미지(스캔)로만 제공되어 페이지 텍스트 추출 불가 — 목차·장 구성과 일부 페이지(p.8·p.24)만 전사해 수록, 원문 e-book 링크 제공'},
            {'title': '복지용구 급여제품 안내 개별 제품 페이지(약 280쪽)',
             'why': 'PDF 글꼴 인코딩 문제로 텍스트가 깨져 기계 추출 불가 — 급여안내·이용절차 등 본문 12쪽만 수록'},
            {'title': '복지용구 품목별 제품목록 및 급여비용 등에 관한 고시', 'id': '2100000284504',
             '시행': '2026-09-01', 'why': '제품 단위 목록(수천 건)이라 요약만 남기고 제외 — 품목별 한도는 이용안내 p.24 참조'},
            {'title': '장기요양 본인부담금 감경에 관한 고시',
             'why': '본인부담률·감경 기준은 이용안내 p.17과 법 시행령 제15조의8로 확인. 고시 원문은 law.go.kr 검색'},
            {'title': '가족요양비 지급 및 의사소견서 제출 제외대상 섬·벽지지역 고시',
             'why': '지역 목록만 담긴 고시. 가족요양비 금액·요건은 고시 제79조·법 제24조로 확인'},
        ],
    }
    sources['items'] += extra_meta
    sources['built'] = BUILT
    dump('sources.json', sources)

    # ---- app payload
    payload = {
        'meta': {
            'built': BUILT,
            'guide': {'title': guide_obj['title'], 'pages': len(guide), 'basis': '2026.1.1.'},
            'law': [
                {'id': 'act', 'title': '노인장기요양보험법', 'effective': '2026-11-27', 'no': '제21690호'},
                {'id': 'decree', 'title': '시행령', 'effective': '2026-05-12', 'no': ''},
                {'id': 'rule', 'title': '시행규칙', 'effective': '2025-12-12', 'no': ''},
            ],
            'notice': [
                {'id': 'notice', 'title': '제공기준·급여비용 산정 고시', 'effective': '2026-10-01', 'no': '제2026-189호'},
                {'id': 'goods', 'title': '복지용구 급여범위 고시', 'effective': '2026-01-20', 'no': ''},
            ],
            'books': [
                {'id': 'guide', 'title': guide_obj['title'], 'pages': len(guide), 'basis': '2026.1.1.'},
                {'id': 'book2025', 'title': '2025년 장기요양기관 업무 안내', 'pages': 189, 'basis': '2025.1.'},
                {'id': 'family', 'title': '가족 돌봄 안내서', 'pages': 38, 'basis': ''},
                {'id': 'goods2026', 'title': '복지용구 급여제품 안내', 'pages': 300, 'basis': '2026.1.'},
            ],
            'sources': [{'id': m['id'], 'title': m['title']} for m in extra_meta],
            'counts': {'entries': len(entries)},
        },
        'chips': CHIPS, 'chipQueries': CHIP_QUERIES,
        'synonyms': SYNONYMS,
        'tables': {t['id']: t for t in FEE_TABLES},
        'entries': entries,
    }
    with open(os.path.join(APP, 'data.js'), 'w', encoding='utf-8') as f:
        f.write('/* 2026 장기요양 법령·고시·이용안내 검색 데이터 — build_db.py 자동 생성 ('
                + BUILT + ') */\n')
        f.write('window.LTC_DATA=')
        json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))
        f.write(';\n')

    print('entries', len(entries), 'index terms', len(compact))
    for d in (guide_obj, act, decree, rule, notice, goods):
        print(d['id'], d['stats'])
    print('data.js', os.path.getsize(os.path.join(APP, 'data.js')))


if __name__ == '__main__':
    main()
