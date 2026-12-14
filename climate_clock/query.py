"""查询词规范化：全角转半角、行政后缀剥离、省市限定解析、拼音候选。"""

import re
import unicodedata
from dataclasses import dataclass

PROVINCES = (
    "北京", "天津", "上海", "重庆", "河北", "山西", "辽宁", "吉林", "黑龙江",
    "江苏", "浙江", "安徽", "福建", "江西", "山东", "河南", "湖北", "湖南",
    "广东", "广西", "海南", "四川", "贵州", "云南", "西藏", "陕西", "甘肃",
    "青海", "宁夏", "新疆", "台湾", "香港", "澳门", "内蒙古",
)

PROVINCE_SUFFIXES = (
    "维吾尔自治区", "壮族自治区", "回族自治区", "特别行政区", "自治区", "省", "市",
)

DISTRICT_SUFFIXES = (
    "自治县", "自治旗", "街道", "县", "区", "旗", "镇", "乡", "盟", "市",
)

try:  # 可选依赖：没有 pypinyin 时跳过拼音回退
    from pypinyin import lazy_pinyin
except ImportError:  # pragma: no cover - 取决于环境
    lazy_pinyin = None


# 单个坐标分量：度[°] 分['] 秒["] 半球字母（前/后均可）；
# 分秒必须带符号，避免把 "31.23 121.47" 粘连成一个 token；
# 后缀半球字母后用负向前瞻，避免把 "33.87 W70.55" 的 W 误记为前一个分量的后缀。
_COORD_TOKEN = re.compile(
    r"(?<![0-9A-Za-z°'\"])\s*(?P<hemi_pre>[NSEWnsew])?\s*"
    r"(?P<sign>[+-])?\s*(?P<deg>\d{1,3}(?:\.\d+)?)\s*°?\s*"
    r"(?:(?P<min>\d{1,2}(?:\.\d+)?)\s*'\s*)?"
    r"(?:(?P<sec>\d{1,2}(?:\.\d+)?)\s*\"\s*)?"
    r"(?:(?P<hemi_post>[NSEWnsew])(?![0-9A-Za-z]))?"
)

_CN_COMPASS = (
    ("北纬", "N"), ("南纬", "S"), ("东经", "E"), ("西经", "W"),
    ("纬度", ""), ("经度", ""), ("度", "°"), ("分", "'"), ("秒", '"'),
)


@dataclass(frozen=True)
class ParsedQuery:
    raw: str
    term: str
    core: str
    province: str
    city: str
    pinyin: str
    variants: tuple[str, ...]


def normalize_text(text):
    text = unicodedata.normalize("NFKC", text or "")
    text = text.replace("，", ",").replace("、", ",").replace("　", " ").replace("·", " ")
    return re.sub(r"\s+", " ", text).strip()


def parse_coords(text):
    """解析经纬度文本，返回 (lat, lon) 或 None。

    支持 ``31.2304,121.4737``、``31.23N 121.47E``、
    ``31°13'49"N 121°28'25"E``、``北纬31.23 东经121.47`` 等写法。
    """
    if not text:
        return None
    # 先处理分秒符号：NFKC 会把 ″ 拆成两个 ′，所以要在归一化之前替换
    raw = str(text).replace("″", '"').replace("′", "'").replace("’", "'")
    raw = unicodedata.normalize("NFKC", raw)
    for cn, en in _CN_COMPASS:
        raw = raw.replace(cn, en)
    raw = raw.replace("，", ",").replace("；", ",").replace("、", ",").replace("　", " ")

    # 仍含汉字（如“三门”）即不当作坐标
    if any("\u4e00" <= ch <= "\u9fff" for ch in raw):
        return None

    tokens = []
    spans = []
    for match in _COORD_TOKEN.finditer(raw):
        value = float(match.group("deg"))
        if match.group("min"):
            value += float(match.group("min")) / 60.0
        if match.group("sec"):
            value += float(match.group("sec")) / 3600.0
        if match.group("sign") == "-":
            value = -value
        hemi = (match.group("hemi_pre") or match.group("hemi_post") or "").upper()
        if hemi in ("S", "W"):
            value = -abs(value)
        tokens.append((value, hemi))
        spans.append(match.span())

    # 两个分量之间只允许分隔符，否则说明有字符没被识别（如 "31.23N121.47E"）
    cursor = 0
    for start, end in spans:
        if raw[cursor:start].strip(" ,;、/"):
            return None
        cursor = end
    if raw[cursor:].strip(" ,;、/"):
        return None

    if len(tokens) != 2:
        return None

    lats = [v for v, h in tokens if h in ("N", "S")]
    lons = [v for v, h in tokens if h in ("E", "W")]
    plain = [v for v, h in tokens if not h]

    lat = lats[0] if lats else None
    lon = lons[0] if lons else None
    if lat is None and plain:
        lat = plain.pop(0)
    if lon is None and plain:
        lon = plain.pop(0)
    if lat is None or lon is None:
        return None

    # 容忍“经度, 纬度”的书写顺序
    if abs(lat) > 90 and abs(lon) <= 90:
        lat, lon = lon, lat
    if abs(lat) > 90 or abs(lon) > 180:
        return None
    return round(lat, 6), round(lon, 6)


def strip_admin_suffix(term):
    """去掉“县/区/镇/乡/街道”等后缀，至少保留 2 个字。"""
    for suffix in sorted(DISTRICT_SUFFIXES, key=len, reverse=True):
        if term.endswith(suffix) and len(term) - len(suffix) >= 2:
            return term[: -len(suffix)]
    return term


def _extract_province(term):
    for province in sorted(PROVINCES, key=len, reverse=True):
        if not term.startswith(province):
            continue
        rest = term[len(province):]
        for suffix in PROVINCE_SUFFIXES:
            if rest.startswith(suffix):
                rest = rest[len(suffix):]
                break
        return province, rest
    return "", term


def _extract_city(term):
    """把“台州市三门县”拆成 city=台州、rest=三门县，避免误拆“三门峡市”。"""
    index = term.find("市")
    if 1 <= index <= 5 and len(term) > index + 1:
        return term[:index], term[index + 1:]
    return "", term


def to_pinyin(term):
    if lazy_pinyin is None or not term:
        return ""
    if not all("\u4e00" <= ch <= "\u9fff" for ch in term):
        return ""
    return "".join(lazy_pinyin(term)).title()


def parse_query(raw):
    normalized = normalize_text(raw)
    head, qualifiers = normalized, []
    if "," in normalized:
        parts = [part.strip() for part in normalized.split(",") if part.strip()]
        head = parts[0] if parts else ""
        qualifiers = parts[1:]

    province, city = "", ""
    for qualifier in qualifiers:
        q_province, q_rest = _extract_province(qualifier)
        if q_province and not q_rest:
            province = province or q_province
        elif qualifier.endswith("市"):
            city = city or strip_admin_suffix(qualifier)

    term = head
    embedded_province, rest = _extract_province(term)
    if embedded_province:
        province = province or embedded_province
        term = rest or embedded_province

    embedded_city, rest = _extract_city(term)
    if embedded_city:
        city = city or embedded_city
        term = rest

    core = strip_admin_suffix(term) or term or head
    pinyin = to_pinyin(core)

    variants = []

    def add(value):
        value = normalize_text(value)
        if value and value not in variants:
            variants.append(value)

    add(core)
    if term and term != core:
        add(term)
    if province and province != core:
        add(f"{core}, {province}")
    if pinyin:
        add(pinyin)

    return ParsedQuery(
        raw=normalized,
        term=term,
        core=core,
        province=province,
        city=city,
        pinyin=pinyin,
        variants=tuple(variants),
    )
