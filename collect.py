"""나라일터(인사혁신처_공공취업정보 조회 서비스), 잡알리오(재정경제부_공공기관 채용정보), 클린아이 잡플러스(행정안전부 한국지역정보개발원_채용정보 조회 서비스),
서울시 채용시험(서울 열린데이터광장 recruitTest) API에서 상하수도 관련 채용공고를 모아
data/latest.md, data/latest.json, data/status.json 으로 저장합니다.

- 인증키는 GitHub 저장소 Secrets 의 DATA_GO_KR_KEY 에서 읽습니다 (화면·파일에 절대 출력하지 않음).
- API 는 오래된 순으로 응답하므로, 제목 검색어별로 마지막 페이지부터 거꾸로 읽어
  최근 DAYS 일 안에 등록된 공고만 모읍니다.
"""
import datetime
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

BASE = "https://apis.data.go.kr/1760000/PblJobService/getList"
KEY = os.environ.get("DATA_GO_KR_KEY", "").strip()
ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
KST = datetime.timezone(datetime.timedelta(hours=9))
TODAY = datetime.datetime.now(KST).date()
DAYS = 30          # 최근 며칠 안에 등록된 공고를 볼지
ROWS = 100         # 한 페이지 건수
MAX_PAGES = 10     # 검색어 하나당 최대 몇 페이지까지 거꾸로 읽을지

# 제목에 이 말이 있으면 '상하수도 관련'으로 봄
WATER_KW = ["상수도", "하수도", "상하수도", "수도", "정수", "취수", "배수지", "가압장", "하수",
            "물재생", "맑은물", "물관리", "수질", "수처리", "환경사업소", "환경기초", "물환경",
            "상수관", "관망", "수도지사", "현대화사업", "아리수", "정수센터"]
# 제목이 포괄적이라 본문 확인이 필요한 공고를 찾을 검색어
BROAD_KW = ["공무직", "기간제", "임기제", "무기계약", "시설관리공단", "환경공단", "도시공사", "사업소"]
# 제목에 이 말이 있으면 제외 (사용자 요청 + 채용공고가 아닌 게시물)
EXCLUDE_KW = ["검침", "계량기", "요금", "민원", "상담", "콜센터", "고객관리",
              "조리", "구내식당", "급식",
              "합격", "결과", "발표", "면접", "시험장소", "시험일정", "취소"]

COOK_KW = ["조리", "구내식당", "급식"]

# 대상 지역: 서울·경기·인천·전라(전북·전남·광주)·충청(충북·충남·대전·세종)
AREA_PREFIX = {"11": "서울", "41": "경기", "28": "인천", "29": "광주", "46": "전남",
               "45": "전북", "52": "전북", "43": "충북", "44": "충남", "30": "대전", "36": "세종"}
# 포괄 제목 목록은 지자체(g02)와 지방공기업·공단만 남기고, 상하수도와 무관한 게 분명한 공고는 뺌
# (기관구분 type01: g01 중앙행정기관, g02 지방자치단체, g03 공공기관, g04 교육청)
LOCAL_CORP = ["시설관리공단", "시설공단", "도시공사", "환경공단", "도시관리공사", "개발공사"]
BROAD_SKIP_ORG = ["보건소", "의회", "보건지소", "교육", "학교", "재단", "읍", "면", "동 행정", "도서관", "농업기술센터"]
BROAD_SKIP_TITLE = ["보건소", "의회", "간호", "의사", "조리", "청소", "미화", "사서", "비서", "도서관", "정책지원관",
                    "구내식당", "경비", "방호", "운동", "아동", "화장실", "주차", "영양", "보육", "돌봄", "체육",
                    "문화", "관광", "통역", "홍보", "산불", "동물", "농업", "복지", "어린이집"]
WATER_FALSE = ["시설물관리", "기록물관리", "수도권", "정수캠퍼스"]  # '물관리', '수도'가 우연히 들어간 말

AREA_NAME = ["서울", "경기", "인천", "광주", "전남", "전라", "전북", "충북", "충남", "충청", "대전", "세종"]

# ── 본문 확인 ─────────────────────────────────────────────
# 본문에서 이 말이 나오면 상하수도 업무로 봄 (긴 글이라 '수도'·'하수'처럼 짧은 말은 쓰지 않음)
BODY_WATER_KW = ["상수도", "하수도", "상하수도", "정수장", "정수시설", "정수사업소", "정수센터", "정수과",
                 "취수장", "취수원", "배수지", "가압장", "하수처리", "공공하수", "물재생", "맑은물", "아리수",
                 "상수관", "하수관", "관로", "누수", "수도사업소", "수도과", "물관리과", "수질검사", "수질관리",
                 "수질분석", "환경사업소", "수처리", "분뇨", "슬러지"]
# 본문에서 직무를 찾을 때 볼 항목 이름
DUTY_LABELS = ["담당업무", "담당 업무", "업무내용", "업무 내용", "주요업무", "주요 업무", "직무", "수행업무",
               "모집분야", "모집 분야", "채용분야", "채용 분야", "근무처", "근무지", "근무장소", "근무부서", "배치부서"]
# 본문이 이 정도는 돼야 '본문 확인됨'으로 봄 (짧으면 첨부파일에만 내용이 있는 경우가 많음)
BODY_MIN = 300
BODY_MAX_FETCH = 120   # 한 번 실행에 여는 본문 페이지 최대 수
BODY_TIME_LIMIT = 480  # 본문 열기에 쓰는 최대 시간(초) — 작업 전체 제한 20분 안에 끝내려고


def page_text(url, timeout=15):
    """공고 페이지를 열어 글자만 돌려줌. 실패하면 ('', 사유)."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (water-job-alert)"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(3_000_000)
            cs = r.headers.get_content_charset() or ""
    except Exception as e:  # noqa: BLE001
        return "", redact(e)[:80]
    html = ""
    for enc in [cs, "utf-8", "euc-kr", "cp949"]:
        if not enc:
            continue
        try:
            html = raw.decode(enc)
            break
        except (LookupError, UnicodeDecodeError):
            continue
    if not html:
        html = raw.decode("utf-8", "replace")
    html = re.sub(r"(?is)<(script|style|noscript|head)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|dt|dd|th|td)>", "\n", html)
    txt = re.sub(r"<[^>]+>", " ", html)
    for a, b in (("&nbsp;", " "), ("&lt;", "<"), ("&gt;", ">"), ("&amp;", "&"), ("&quot;", '"'), ("&#39;", "'")):
        txt = txt.replace(a, b)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", x).strip() for x in txt.split("\n")]
    return "\n".join(x for x in lines if x), ""


def duty_snippet(text, hits):
    """본문에서 직무·근무처를 보여 주는 짧은 문구를 뽑음 (최대 80자)."""
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if any(lb in ln for lb in DUTY_LABELS):
            s = ln if len(ln) > 8 else " ".join(lines[i:i + 2])
            if not hits or any(h in s for h in hits):
                return s[:80]
    for ln in lines:
        if hits and any(h in ln for h in hits):
            return ln[:80]
    return ""


def body_check(text):
    """본문 글자로 판정: ('water'|'other'|'unknown', 근거 낱말들, 직무 문구)."""
    t = text
    for w in WATER_FALSE:
        t = t.replace(w, "")
    if len(t) < BODY_MIN:
        return "unknown", [], ""
    hits = [k for k in BODY_WATER_KW if k in t]
    if hits:
        return "water", hits[:3], duty_snippet(t, hits)
    snip = duty_snippet(t, [])
    # 직무·모집분야 같은 항목이 안 보이면 본문을 제대로 읽었다고 볼 수 없음 → 제목으로 판단
    if not snip:
        return "unknown", [], ""
    return "other", [], snip


def narailter_body(rows, status):
    """나라일터 공고마다 본문을 열어 직무 확인. 결과를 row 에 '_본문' 으로 붙임."""
    info = {"열어 봄": 0, "본문 확인됨": 0, "본문 못 읽음": 0, "실패 예": []}
    start = time.time()
    for n, r in enumerate(rows[:BODY_MAX_FETCH]):
        if time.time() - start > BODY_TIME_LIMIT:
            for x in rows[n:BODY_MAX_FETCH]:
                x["_본문"] = ("unknown", [], "", "시간 제한으로 못 엶")
            info["시간 제한으로 중단"] = len(rows[n:BODY_MAX_FETCH])
            break
        text, err = page_text(r["링크"])
        info["열어 봄"] += 1
        time.sleep(0.7)
        if not text:
            r["_본문"] = ("unknown", [], "", f"열리지 않음: {err}")
            info["본문 못 읽음"] += 1
            if len(info["실패 예"]) < 3:
                info["실패 예"].append(err)
            continue
        kind, hits, snip = body_check(text)
        r["_본문"] = (kind, hits, snip, "" if kind != "unknown" else "본문이 짧음(첨부에만 있는 듯)")
        info["본문 확인됨" if kind != "unknown" else "본문 못 읽음"] += 1
    for r in rows[BODY_MAX_FETCH:]:
        r["_본문"] = ("unknown", [], "", "열 수 있는 수 초과")
    status["나라일터 본문 확인"] = info


def tag_title(row, hits, snip, note=""):
    """제목 뒤에 본문 확인 결과를 덧붙임."""
    if hits:
        row["제목"] += f" (근거: 본문 {','.join(hits)})"
    if snip:
        row["제목"] += f" [직무: {snip}]"
    if note:
        row["제목"] += f" (본문 확인 못 함: {note})"


def redact(s):
    s = str(s)
    for k in (KEY, urllib.parse.quote(KEY, safe="")):
        if k:
            s = s.replace(k, "***")
    return s[:300]


def call(params, timeout=60):
    key = KEY if "%" in KEY else urllib.parse.quote(KEY, safe="")
    q = urllib.parse.urlencode(params)
    url = f"{BASE}?serviceKey={key}&{q}"
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                txt = r.read().decode("utf-8", "replace")
            root = ET.fromstring(txt)
            err = (root.findtext(".//returnAuthMsg") or root.findtext(".//errMsg") or "").strip()
            code = (root.findtext(".//resultCode") or "").strip()
            if err and err.upper() not in ("NORMAL SERVICE.", "NORMAL_SERVICE", "NORMAL SERVICE"):
                raise RuntimeError(f"API 오류: {err}")
            if code and code not in ("00", "0", "000"):
                msg = root.findtext(".//resultMsg") or ""
                raise RuntimeError(f"API 오류 코드 {code}: {msg}")
            total = int((root.findtext(".//totalCount") or "0").strip() or 0)
            items = [{c.tag: (c.text or "").strip() for c in it} for it in root.findall(".//item")]
            return total, items
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(4 * (attempt + 1))
    raise RuntimeError(redact(last))


def ymd(s):
    d = re.sub(r"\D", "", s or "")[:8]
    return d if len(d) == 8 else ""


OTHER_REGION = ["부산", "대구", "울산", "경상", "경북", "경남", "강원", "제주"]


def region_of(it):
    name0 = it.get("insttname", "")
    if any(name0.startswith(x) for x in OTHER_REGION):
        return ""
    code = re.sub(r"\D", "", it.get("areacode", ""))
    if code[:2] in AREA_PREFIX:
        return AREA_PREFIX[code[:2]]
    name = it.get("insttname", "")
    for n in AREA_NAME:
        if n in name:
            return n
    return ""


ALIO = "https://apis.data.go.kr/1051000/recruitment/list"
# 상하수도 관련 공공기관 (제목에 물 관련 말이 없어도 '확인 필요'로 올림)
WATER_INST = ["한국수자원공사", "한국환경공단", "한국상하수도협회", "한국농어촌공사", "한국환경산업기술원",
              "국립환경과학원", "한국수자원조사기술원", "워터"]


def alio_fetch(status):
    """잡알리오(재정경제부_공공기관 채용정보) — 접수 중인 공고 전체를 받음 (JSON)."""
    key = KEY if "%" in KEY else urllib.parse.quote(KEY, safe="")
    rows = []
    for page in range(1, 11):
        q = urllib.parse.urlencode({"resultType": "json", "numOfRows": 500, "pageNo": page, "ongoingYn": "Y"})
        last = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(f"{ALIO}?serviceKey={key}&{q}", headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    txt = r.read().decode("utf-8", "replace")
                try:
                    d = json.loads(txt)
                except ValueError:
                    raise RuntimeError("JSON 아님: " + txt[:150])
                code = str(d.get("resultCode", ""))
                if code and code not in ("200", "00", "0"):
                    raise RuntimeError(f"오류 코드 {code}: {d.get('resultMsg')}")
                got = d.get("result") or []
                if page == 1:
                    status["잡알리오"] = {"전체": d.get("totalCount"), "응답 항목": list(got[0].keys())[:25] if got else []}
                last = None
                break
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(4 * (attempt + 1))
        if last:
            raise RuntimeError(redact(last))
        rows += got
        if len(got) < 500:
            break
    return rows


def alio_select(rows, prev_seen, first_run, today):
    water, broad = [], []
    for r in rows:
        sn = str(r.get("recrutPblntSn") or "")
        title = r.get("recrutPbancTtl") or ""
        inst = r.get("instNm") or ""
        place = r.get("workRgnNmLst") or ""
        end = ymd(r.get("pbancEndYmd"))
        if not sn or (end and end < today):
            continue
        if any(x in title for x in EXCLUDE_KW):
            continue
        regions = [n for n in AREA_NAME if n in place]
        if not regions:
            continue
        t = title
        for w in WATER_FALSE:
            t = t.replace(w, "")
        row = {
            "idx": "A" + sn, "기관": inst, "지역": ",".join(dict.fromkeys(regions)), "제목": title,
            "등록일": ymd(r.get("pbancBgngYmd")), "마감일": end,
            "구분": r.get("hireTypeNmLst") or "",
            "신규": (not first_run) and ("A" + sn) not in prev_seen,
            "링크": r.get("srcUrl") or f"https://job.alio.go.kr/recruitview.do?idx={sn}",
        }
        # API가 주는 본문 항목(NCS 직무, 응시자격, 우대사항 등)으로 직무 확인
        ncs = r.get("ncsCdNmLst") or ""
        body = " ".join(str(r.get(k) or "") for k in ("ncsCdNmLst", "aplyQlfcCn", "prefCn", "prefCondCn",
                                                       "recrutSeNm", "scrnprcdrMthdExpln"))
        for w in WATER_FALSE:
            body = body.replace(w, "")
        hits = [k for k in BODY_WATER_KW if k in body]
        if ncs:
            row["제목"] += f" [직무: {ncs[:60]}]"
        if any(k in t for k in WATER_KW):
            water.append(row)
        elif hits:
            row["제목"] += f" (근거: 본문 {','.join(hits[:3])})"
            water.append(row)
        elif any(k in inst for k in WATER_INST):
            broad.append(row)
    return water, broad


CLEANEYE = "https://apis.data.go.kr/B551982/openApiEmployInfo/openXmlEmployInfo"
# 시도 코드: 007001 서울, 007004 인천, 007008 경기 는 확인됨. 나머지는 모두 조회한 뒤 근무지 이름으로 거름
CLEANEYE_SIDO = [f"007{n:03d}" for n in range(1, 19)]
# 직무내용(DUTY_DETAIL)은 글이 길어서 확실한 상하수도 말만 봄
CE_DUTY_KW = ["상수도", "하수도", "상하수도", "정수장", "정수시설", "하수처리", "물재생", "취수장", "배수지", "가압장", "상수관망", "아리수", "정수센터"]
# 모집분야가 기술 쪽이면 상하수도 시설일 수 있어 '확인 필요'로 올림
CE_TECH_KW = ["환경", "기계", "전기", "토목", "설비", "화공", "기술", "시설운영"]
CE_SKIP = ["보건·의료", "의료원", "병원", "운전·운송", "안전도우미", "추모공원", "장학관", "작업치료", "물리치료"]
CLEANEYE_OPEN = ("모집중", "모집예정", "진행중", "접수예정", "접수중")


def cleaneye_fetch(status):
    """클린아이 잡플러스(행정안전부 한국지역정보개발원_채용정보) — 지방공기업·지방공단 채용 (XML)."""
    key = KEY if "%" in KEY else urllib.parse.quote(KEY, safe="")
    rows, info = {}, {}
    for sido in CLEANEYE_SIDO:
        q = urllib.parse.urlencode({"sidoCd": sido, "type": "xml", "numOfRows": 1000, "pageNo": 1})
        last = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(f"{CLEANEYE}?serviceKey={key}&{q}", headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    txt = r.read().decode("utf-8", "replace")
                root = ET.fromstring(txt)
                err = (root.findtext(".//errMsg") or root.findtext(".//returnAuthMsg") or "").strip()
                code = (root.findtext(".//resultCode") or "").strip()
                if root.tag == "OpenAPI_ServiceResponse" or (err and "NORMAL" not in err.upper()):
                    raise RuntimeError(f"API 오류: {err or root.findtext('.//returnReasonCode')}")
                if code and code not in ("0", "00", "3"):
                    raise RuntimeError(f"오류 코드 {code}: {root.findtext('.//resultMsg')}")
                items = [{c.tag: (c.text or "").strip() for c in it} for it in root.findall(".//item")]
                places = sorted({(i.get("SIDO_CD") or i.get("WORK_PLACE") or "")[:10] for i in items})[:4]
                info[sido] = f"{len(items)}건 {places}"
                for i in items:
                    if i.get("NO"):
                        i["_sido"] = sido
                        rows.setdefault(i["NO"], i)
                last = None
                break
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(4 * (attempt + 1))
        if last:
            info[sido] = "실패: " + redact(last)
    status["클린아이"] = info
    if rows and "응답 항목" not in status.get("클린아이_항목", {}):
        status["클린아이_항목"] = list(next(iter(rows.values())).keys())
    if not rows and all(v.startswith("실패") for v in info.values()):
        raise RuntimeError(next(iter(info.values())))
    return list(rows.values())


def cleaneye_select(rows, prev_seen, first_run, today):
    known = {"007001": "서울", "007004": "인천", "007008": "경기"}
    water, broad = [], []
    for r in rows:
        no = r.get("NO", "")
        title = r.get("ENT_TITLE", "")
        end = ymd(r.get("PUB_END_DATE"))
        st = r.get("STATUS", "")
        if end and end < today:
            continue
        if st and not any(x in st for x in CLEANEYE_OPEN) and not end:
            continue
        if any(x in title for x in EXCLUDE_KW):
            continue
        place = " ".join([r.get("WORK_PLACE", ""), r.get("SIDO_CD", ""), r.get("ENT_NAME", "")])
        if any(place.strip().startswith(x) for x in OTHER_REGION):
            continue
        regions = [n for n in AREA_NAME if n in place] or ([known[r["_sido"]]] if r.get("_sido") in known else [])
        if not regions:
            continue
        field = " / ".join(x for x in (r.get("ENT_RECRUIT", ""), r.get("POSITION", "")) if x)
        # 모집분야가 조리뿐이면 제외 (다른 상하수도·기술 분야가 함께 있으면 남김)
        others = [p for p in field.split(" / ") if not any(x in p for x in COOK_KW)]
        if any(x in field for x in COOK_KW) and not any(k in p for p in others for k in WATER_KW + CE_TECH_KW):
            continue
        head = " ".join([title, field])
        duty = r.get("DUTY_DETAIL", "")
        for w in WATER_FALSE:
            head, duty = head.replace(w, ""), duty.replace(w, "")
        row = {
            "idx": "C" + no, "기관": r.get("ENT_NAME", ""), "지역": ",".join(dict.fromkeys(regions)),
            "제목": title + (f" [분야: {field[:80]}]" if field else ""),
            "등록일": ymd(r.get("PUB_DATE")), "마감일": end, "구분": r.get("JOB_TYPE", ""),
            "신규": (not first_run) and ("C" + no) not in prev_seen,
            "링크": r.get("URL") or "https://job.cleaneye.go.kr",
        }
        hit = [k for k in WATER_KW if k in head] or [k for k in CE_DUTY_KW if k in duty]
        if hit:
            row["근거"] = ",".join(hit[:3])
            row["제목"] += f" (근거: {row['근거']})"
            water.append(row)
        elif any(k in head for k in CE_TECH_KW) and not any(x in head + r.get("ENT_NAME", "") for x in BROAD_SKIP_TITLE + CE_SKIP):
            broad.append(row)
    return water, broad


SEOUL_KEY = os.environ.get("SEOUL_API_KEY", "").strip()
SEOUL = "http://openapi.seoul.go.kr:8088/{key}/xml/recruitTest/{a}/{b}/"


def seoul_fetch(status):
    """서울 열린데이터광장 '서울시 채용시험'(recruitTest) — 서울시·산하기관 채용 (최신 2,000건)."""
    if not SEOUL_KEY:
        status["서울시"] = "SEOUL_API_KEY 없음 — 건너뜀"
        return []
    rows = []
    for a in (1, 1001):
        url = SEOUL.format(key=urllib.parse.quote(SEOUL_KEY, safe=""), a=a, b=a + 999)
        last = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    txt = r.read().decode("utf-8", "replace")
                root = ET.fromstring(txt)
                code = (root.findtext(".//CODE") or "").strip()
                if code and code not in ("INFO-000", "INFO-200"):
                    raise RuntimeError(f"{code}: {root.findtext('.//MESSAGE')}")
                got = [{c.tag: (c.text or "").strip() for c in row} for row in root.findall(".//row")]
                if a == 1:
                    status["서울시"] = {"전체": root.findtext(".//list_total_count"),
                                     "응답 항목": {k: v[:40] for k, v in (got[0].items() if got else [])}}
                last = None
                break
            except Exception as e:  # noqa: BLE001
                last = e
                time.sleep(4 * (attempt + 1))
        if last:
            if a == 1:
                for k in (SEOUL_KEY, urllib.parse.quote(SEOUL_KEY, safe="")):
                    last = str(last).replace(k, "***")
                raise RuntimeError(str(last)[:300])
            break
        rows += got
        if len(got) < 1000:
            break
    return rows


SEOUL_SKIP = ["박물관", "병원", "보건", "의료", "치료", "통계", "야구", "감시단", "국제개발", "공예", "과적", "외국인환자"]


def seoul_select(rows, prev_seen, first_run, today):
    """응답 항목: BOARD_ID, TITLE, CONTENTS, ORGAN, DEADLINE_DATE, RECRUIT_INFO(공고/합격자발표/기타),
    RECRUIT_GUBUN(공무원/공무직/기간제/기타), CREATE_DATE 등."""
    water, broad = [], []
    for r in rows:
        title = r.get("TITLE", "")
        if r.get("RECRUIT_INFO", "공고") != "공고":
            continue
        end = ymd(r.get("DEADLINE_DATE"))
        if not end or end < today:
            continue
        if any(x in title for x in EXCLUDE_KW):
            continue
        no = r.get("BOARD_ID", "")
        kind = r.get("RECRUIT_GUBUN", "")
        head, body = title, r.get("CONTENTS", "")
        for w in WATER_FALSE:
            head, body = head.replace(w, ""), body.replace(w, "")
        row = {
            "idx": "S" + no, "기관": r.get("ORGAN", "") or "서울특별시", "지역": "서울",
            "제목": title + (f" [{kind}]" if kind and kind != "기타" else ""),
            "등록일": ymd(r.get("CREATE_DATE")), "마감일": end, "구분": kind,
            "신규": (not first_run) and ("S" + no) not in prev_seen,
            "링크": f"https://www.seoul.go.kr/news/news_employ.do?nttNo={no}",
        }
        hit = [k for k in WATER_KW if k in head] or [k for k in CE_DUTY_KW if k in body]
        if hit:
            row["제목"] += f" (근거: {','.join(hit[:3])})"
            water.append(row)
        elif (any(x in title for x in ("공무직", "기간제", "임기제", "통합", "공공기관", "공단")) and
              not any(x in title for x in BROAD_SKIP_TITLE + SEOUL_SKIP)):
            broad.append(row)
    return water, broad


def main():
    os.makedirs(DATA, exist_ok=True)
    status = {"실행시각": datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"), "검색어별": {}, "오류": []}
    if not KEY:
        status["오류"].append("DATA_GO_KR_KEY 비밀값이 없음 (저장소 Settings > Secrets 확인)")
        json.dump(status, open(os.path.join(DATA, "status.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("인증키 없음")
        return 1

    cutoff = (TODAY - datetime.timedelta(days=DAYS)).strftime("%Y%m%d")
    today = TODAY.strftime("%Y%m%d")
    raw = {}
    sample_fields = None
    for kw in WATER_KW + BROAD_KW:
        try:
            total, first = call({"numOfRows": ROWS, "pageNo": 1, "title": kw})
            if sample_fields is None and first:
                sample_fields = list(first[0].keys())
            last = max(1, (total + ROWS - 1) // ROWS)
            got = 0
            for page in range(last, max(0, last - MAX_PAGES), -1):
                _, items = (total, first) if page == 1 else call({"numOfRows": ROWS, "pageNo": page, "title": kw})
                for it in items:
                    if it.get("idx"):
                        it["_kw"] = kw
                        raw.setdefault(it["idx"], it)
                got += len(items)
                regs = [ymd(x.get("regdate")) for x in items if ymd(x.get("regdate"))]
                if regs and min(regs) < cutoff:
                    break
            status["검색어별"][kw] = f"전체 {total}건 중 최근분 {got}건 읽음"
        except Exception as e:  # noqa: BLE001
            status["검색어별"][kw] = "실패"
            status["오류"].append(f"{kw}: {redact(e)}")
    status["응답 항목"] = sample_fields

    try:
        prev_seen = set(json.load(open(os.path.join(DATA, "seen.json"), encoding="utf-8")))
    except Exception:  # noqa: BLE001
        prev_seen = set()
    first_run = not prev_seen

    water, broad = [], []
    for idx, it in raw.items():
        title = it.get("title", "")
        reg, end = ymd(it.get("regdate")), ymd(it.get("enddate"))
        if reg and reg < cutoff:
            continue
        if end and end < today:
            continue
        if any(x in title for x in EXCLUDE_KW):
            continue
        region = region_of(it)
        if not region:
            continue
        row = {
            "idx": idx, "기관": it.get("insttname", ""), "지역": region, "제목": title,
            "등록일": reg, "마감일": end, "구분": it.get("type02", "") or it.get("type01", ""),
            "신규": (not first_run) and idx not in prev_seen,
            "링크": f"https://www.gojobs.go.kr/apmView.do?empmnsn={idx}",
        }
        t = title
        for w in WATER_FALSE:
            t = t.replace(w, "")
        org = it.get("insttname", "")
        # 기관구분 코드(g01~g04)는 type02에 들어 있음
        kind = next((v for v in (it.get("type02", ""), it.get("type01", "")) if v.startswith("g")), "")
        if any(k in t for k in WATER_KW):
            if kind != "g04":
                water.append(row)
            continue
        if kind == "g02" or (kind == "g03" and any(c in org for c in LOCAL_CORP)):
            if any(x in org for x in BROAD_SKIP_ORG) or any(x in title for x in BROAD_SKIP_TITLE):
                continue
            broad.append(row)

    # 나라일터: 공고 본문을 열어 직무 확인. 본문을 못 읽으면 지금처럼 제목으로 분류
    narailter_body(water + broad, status)
    dropped = []
    for r in water:
        kind, hits, snip, note = r.pop("_본문")
        tag_title(r, hits if kind == "water" else [], snip, note if kind == "unknown" else "")
    keep = []
    for r in broad:
        kind, hits, snip, note = r.pop("_본문")
        if kind == "water":          # 본문에 상하수도 업무가 있음 → 상하수도 관련으로 올림
            tag_title(r, hits, snip)
            water.append(r)
        elif kind == "other":        # 본문을 읽었는데 상하수도 업무가 없음 → 뺌
            dropped.append(f"{r['기관']} | {r['제목'][:60]} | 직무: {snip}")
        else:                        # 본문 확인 못 함 → 제목 기준 그대로 '포괄 제목'에 남김
            tag_title(r, [], "", note)
            keep.append(r)
    broad = keep
    status["나라일터 본문 확인"]["본문 보고 뺀 공고"] = dropped

    alio_water, alio_broad, alio_ids = [], [], set()
    try:
        arows = alio_fetch(status)
        alio_ids = {"A" + str(r.get("recrutPblntSn")) for r in arows if r.get("recrutPblntSn")}
        alio_water, alio_broad = alio_select(arows, prev_seen, first_run, today)
    except Exception as e:  # noqa: BLE001
        status["오류"].append(f"잡알리오: {redact(e)}")

    ce_water, ce_broad, ce_ids = [], [], set()
    try:
        crows = cleaneye_fetch(status)
        ce_ids = {"C" + r["NO"] for r in crows if r.get("NO")}
        ce_water, ce_broad = cleaneye_select(crows, prev_seen, first_run, today)
    except Exception as e:  # noqa: BLE001
        status["오류"].append(f"클린아이: {redact(e)}")

    se_water, se_broad, se_ids = [], [], set()
    try:
        srows = seoul_fetch(status)
        se_water, se_broad = seoul_select(srows, prev_seen, first_run, today)
        se_ids = {r["idx"] for r in se_water + se_broad}
    except Exception as e:  # noqa: BLE001
        status["오류"].append(f"서울시: {e}")

    for lst in (water, broad, alio_water, alio_broad, ce_water, ce_broad, se_water, se_broad):
        lst.sort(key=lambda r: (not r["신규"], r["마감일"] or "99999999"))

    json.dump(sorted(prev_seen | set(raw.keys()) | alio_ids | ce_ids | se_ids), open(os.path.join(DATA, "seen.json"), "w", encoding="utf-8"))
    json.dump({"기준일": today, "상하수도_제목": water, "포괄_제목": broad,
               "공공기관_상하수도": alio_water, "공공기관_확인필요": alio_broad,
               "지방공기업_상하수도": ce_water, "지방공기업_확인필요": ce_broad,
               "서울시_상하수도": se_water, "서울시_확인필요": se_broad},
              open(os.path.join(DATA, "latest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    status["결과"] = {"상하수도 제목": len(water), "포괄 제목(본문 확인 필요)": len(broad), "읽은 공고": len(raw),
                    "공공기관 상하수도": len(alio_water), "공공기관 확인 필요": len(alio_broad),
                    "지방공기업 상하수도": len(ce_water), "지방공기업 확인 필요": len(ce_broad),
                    "서울시 상하수도": len(se_water), "서울시 확인 필요": len(se_broad)}
    json.dump(status, open(os.path.join(DATA, "status.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def fmt(d):
        return f"{d[:4]}-{d[4:6]}-{d[6:]}" if d else "미확인"

    lines = [f"# 나라일터·잡알리오·클린아이·서울시 API 수집 결과 ({status['실행시각']})", "",
             f"- 대상: 최근 {DAYS}일 등록, 접수 마감 전, 서울·경기·인천·전라·충청",
             f"- 상하수도 제목 {len(water)}건 / 포괄 제목 {len(broad)}건"
             + (" (첫 실행이라 '신규' 표시 없음)" if first_run else ""), ""]
    if status["오류"]:
        lines += ["## 수집 오류", ""] + [f"- {e}" for e in status["오류"]] + [""]
    lines.insert(4, f"- 공공기관(잡알리오): 상하수도 제목 {len(alio_water)}건 / 상하수도 기관 기타 공고 {len(alio_broad)}건")
    lines.insert(5, f"- 서울시 채용시험: 상하수도 관련 {len(se_water)}건 / 포괄 제목 {len(se_broad)}건")
    lines.insert(6, f"- 지방공기업(클린아이): 상하수도 관련 {len(ce_water)}건 / 기술 분야 확인 필요 {len(ce_broad)}건")
    bi = status.get("나라일터 본문 확인", {})
    lines.insert(7, f"- 나라일터 본문 확인: {bi.get('열어 봄', 0)}건 열어 봄 / 본문 확인됨 {bi.get('본문 확인됨', 0)}건 / "
                    f"본문 못 읽음 {bi.get('본문 못 읽음', 0)}건(제목으로 분류) / 본문 보고 뺀 공고 {len(bi.get('본문 보고 뺀 공고', []))}건")
    lines.insert(8, "- 제목 뒤 표시: (근거: 본문 …) 본문에서 찾은 상하수도 말, [직무: …] 본문의 직무·근무처, (본문 확인 못 함: …) 제목으로만 분류함")
    for head, lst in (("## 상하수도 관련 (제목·본문 기준)", water), ("## 포괄 제목 (본문을 못 읽어 제목으로 분류, 분야 확인 필요)", broad),
                      ("## 공공기관(잡알리오) 상하수도 관련 (제목·본문 기준)", alio_water),
                      ("## 공공기관(잡알리오) 상하수도 기관의 기타 공고 (분야 확인 필요)", alio_broad),
                      ("## 지방공기업·공단(클린아이) 상하수도 관련 (제목·모집분야·직무 기준)", ce_water),
                      ("## 지방공기업·공단(클린아이) 기술 분야 공고 (상하수도 시설 여부 확인 필요)", ce_broad),
                      ("## 서울시 채용시험 상하수도 관련 (제목·본문 기준)", se_water),
                      ("## 서울시 채용시험 포괄 제목 (분야 확인 필요)", se_broad)):
        lines += [head, "", "| 신규 | 기관 | 지역 | 제목 | 등록일 | 마감일 | 링크 |", "|---|---|---|---|---|---|---|"]
        for r in lst:
            t = r["제목"].replace("|", "/")
            lines.append(f"| {'신규' if r['신규'] else ''} | {r['기관']} | {r['지역']} | {t} | "
                         f"{fmt(r['등록일'])} | {fmt(r['마감일'])} | {r['링크']} |")
        lines.append("")
    open(os.path.join(DATA, "latest.md"), "w", encoding="utf-8").write("\n".join(lines))
    print(json.dumps(status["결과"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
