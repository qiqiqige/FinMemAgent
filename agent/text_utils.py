from __future__ import annotations

"""Text normalization and tokenisation utilities for financial Chinese text."""

import re
import unicodedata


# ---------------------------------------------------------------------------
# Chinese number (Chinese → Arabic)
# ---------------------------------------------------------------------------

_CN_NUM_MAP: dict[str, int] = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3,
    "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
    "十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000,
}

_CN_PCT_PATTERN = re.compile(
    r"百分之([零〇一二两三四五六七八九十百千万亿]+)"
)

_CN_NUM_PATTERN = re.compile(
    r"第([零〇一二两三四五六七八九十百千万亿]+)条"
)


def _cn_to_int(cn: str) -> int:
    """Convert a Chinese numeral string to integer.

    Robust implementation handling all common patterns:
      一百二十三 = 1*100 + 2*10 + 3 = 123
      三千零五 = 3*1000 + 0*100 + 5 = 3005
      十五 = 1*10 + 5 = 15
      二十 = 2*10 = 20
      三百二十 = 3*100 + 2*10 = 320
      五千 = 5*1000 = 5000
      二百五 = 2*100 + 5*10 = 250 (implied 十 after 百)
      二百零五 = 2*100 + 0 + 5 = 205 (零 blocks implied unit)
      两万三千 = 2*10000 + 3*1000 = 23000
    """
    if not cn:
        return 0

    digits = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3,
              "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    units = {"十": 10, "百": 100, "千": 1000, "万": 10000, "亿": 100000000}

    def _parse_sub10k(s: str) -> int:
        """Parse section like 一百二十三, 二百五, 十五, etc."""
        if not s:
            return 0
        result = 0
        cur_digit = 0
        has_digit = False
        last_unit = 0
        zero_skip = False  # True after 零, blocks implied unit for next bare digit

        for i, ch in enumerate(s):
            if ch == "零":
                zero_skip = True
                continue
            if ch in digits:
                cur_digit = digits[ch]
                has_digit = True
            elif ch in units:
                unit = units[ch]
                if not has_digit and not zero_skip:
                    cur_digit = 1  # Implicit 1 before unit
                result += cur_digit * unit
                cur_digit = 0
                has_digit = False
                last_unit = unit
                zero_skip = False  # Unit consumes the zero placeholder

        # Remaining digit after last unit
        if has_digit and cur_digit > 0:
            if zero_skip:
                # e.g. 二百零五: zero blocks implied unit, just add digit
                pass
            elif last_unit >= 100:
                # e.g. 二百五: implied 十 after 百
                cur_digit *= (last_unit // 10)
            elif last_unit >= 10 >= cur_digit > 0:
                pass  # e.g. 十五: already handled
            result += cur_digit

        return result

    # Handle 亿 and 万 splitting
    if "亿" in cn:
        parts = cn.split("亿", 1)
        left = _parse_sub10k(parts[0]) if parts[0] else 1
        right = _cn_to_int(parts[1]) if len(parts) > 1 and parts[1] else 0
        return left * 100000000 + right

    if "万" in cn:
        parts = cn.split("万", 1)
        left = _parse_sub10k(parts[0]) if parts[0] else 1
        right = _parse_sub10k(parts[1]) if len(parts) > 1 and parts[1] else 0
        return left * 10000 + right

    return _parse_sub10k(cn)


def normalize_chinese_numbers(text: str) -> str:
    """Convert Chinese number expressions to Arabic in text.

    Examples:
        百分之七十  → 70%
        第四十七条  → 第47条
        七十五      → 75
    """
    # 百分之X → X%
    def _pct_repl(m: re.Match) -> str:
        n = _cn_to_int(m.group(1))
        return f"{n}%"
    text = _CN_PCT_PATTERN.sub(_pct_repl, text)

    # 第X条 → 第N条
    def _clause_repl(m: re.Match) -> str:
        n = _cn_to_int(m.group(1))
        return f"第{n}条"
    text = _CN_NUM_PATTERN.sub(_clause_repl, text)

    return text


# ---------------------------------------------------------------------------
# Date normalisation
# ---------------------------------------------------------------------------

_DATE_CN_RE = re.compile(
    r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"
)


def normalize_dates(text: str) -> str:
    """Normalise Chinese-format dates to ISO-like form.

    2025年12月31日 → 2025-12-31
    """
    return _DATE_CN_RE.sub(r"\1-\2-\3", text)


# ---------------------------------------------------------------------------
# Text normalisation
# ---------------------------------------------------------------------------

def normalize_text(text: str, aggressive: bool = False) -> str:
    """Clean and normalise a text block.

    - Strip extra whitespace
    - Normalise fullwidth punctuation
    - Unify newline runs
    - Optionally remove soft hyphens / zero-width spaces
    """
    text = unicodedata.normalize("NFKC", text)
    # Fullwidth ASCII → halfwidth
    text = "".join(
        chr(ord(ch) - 0xFEE0) if 0xFF01 <= ord(ch) <= 0xFF5E else ch
        for ch in text
    )
    # Collapse whitespace
    text = re.sub(r"[ \t　]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Strip per-line
    text = "\n".join(ln.strip() for ln in text.splitlines())
    if aggressive:
        text = text.replace("­", "")   # soft hyphen
        text = text.replace("​", "")   # zero-width space
    return text.strip()


# ---------------------------------------------------------------------------
# Tokenisation (approximate)
# ---------------------------------------------------------------------------

def tokenize(text: str) -> list[str]:
    """Simple keyword-extraction tokeniser for Chinese text.

    Splits on punctuation / whitespace, filters short tokens,
    retains Chinese character sequences and alphanumeric runs.
    """
    # Split on non-word boundaries for CJK
    tokens: list[str] = []
    for part in re.split(r"[，。、；：？！\n\r\t /\\,.;:!?()（）\[\]【】\"'""''<>《》]",
                         text):
        part = part.strip()
        if not part or len(part) < 2:
            continue
        # If mostly CJK, keep as-is
        if any('一' <= ch <= '鿿' for ch in part):
            tokens.append(part)
        else:
            # Alphanumeric — split further by whitespace
            tokens.extend(p for p in part.split() if len(p) >= 2)
    return tokens


# ---------------------------------------------------------------------------
# Unit / Value parsing
# ---------------------------------------------------------------------------

_UNIT_PAT = re.compile(
    r"([\d,.]+)\s*(亿?元|万?元|%|个百分点|倍|亿美元|万亿美元|港元|美元)"
)

_CN_UNIT_MAP = {"亿元": 1e8, "万元": 1e4, "元": 1.0}


def parse_value_with_unit(text: str) -> dict[str, Any] | None:
    """Extract a numeric value and its unit from text.

    Returns {"raw": "6023.15亿元", "value": 6023.15, "unit": "亿元", "value_norm": 602315000000.0}
    """
    m = _UNIT_PAT.search(text)
    if not m:
        return None
    raw_val = m.group(1).replace(",", "")
    unit = m.group(2)
    try:
        val = float(raw_val)
    except ValueError:
        return None
    mult = _CN_UNIT_MAP.get(unit, 1.0)
    return {
        "raw": m.group(0),
        "value": val,
        "unit": unit,
        "value_norm": val * mult,
    }


# ---------------------------------------------------------------------------
# Entity extraction (simple rule-based)
# ---------------------------------------------------------------------------

_ENTITY_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("company", re.compile(
        r"([一-鿿]{2,20}(?:股份有限公司|有限责任公司|集团有限公司?|"
        r"公司|集团|企业|合作社))")),
    # Short company names without suffixes (30+ well-known Chinese companies)
    ("company_short", re.compile(
        r"(?:腾讯|华为|阿里|百度|京东|美团|小米|比亚迪|宁德时代|"
        r"字节跳动|网易|拼多多|快手|哔哩哔哩|携程|滴滴|蔚来|理想|小鹏|"
        r"中兴|格力|美的|海尔|万科|碧桂园|恒大|融创|保利|"
        r"平安|中信|招商银行|工商银行|建设银行|中国银行|农业银行|"
        r"中国平安|中国人寿|中国太保|新华保险|"
        r"蚂蚁|微众|网商|陆金所|苏宁|顺丰)")),
    ("regulation", re.compile(
        r"(?:《([^》]{2,60})》"                    # Captured: content inside 《》
        r"|(?<![一-鿿\d])([一-鿿]{2,10}(?:法|条例|办法|规定|指引|细则|通知|规则|指引))"
        r"(?![一-鿿]))")),                           # Bare regulation name with boundary checks
    ("ticker", re.compile(r"([0-9]{6}\.[A-Z]{2,4})")),
    ("year", re.compile(r"(\d{4})\s*年(?:度|报|报告|年报|数据|财务|报告期)?")),
]


def extract_entities(text: str) -> list[dict[str, str]]:
    """Extract named entities using simple regex patterns."""
    entities: list[dict[str, str]] = []
    seen: set[str] = set()
    for etype, pat in _ENTITY_PATTERNS:
        for m in pat.finditer(text):
            # Handle regex with multiple capturing groups: take first non-None group
            name = None
            for g in m.groups():
                if g is not None:
                    name = g.strip()
                    break
            if not name:
                continue
            if name not in seen:
                seen.add(name)
                entities.append({"type": etype, "name": name})
    return entities


# ---------------------------------------------------------------------------
# Metric extraction
# ---------------------------------------------------------------------------

# Core metrics from domain playbooks + common financial terms (~60 metrics)
_ALL_DOMAIN_METRICS: list[str] = [
    # financial_reports
    "营业收入", "营业成本", "净利润", "归母净利润", "扣非净利润",
    "资产负债率", "毛利率", "净利率", "ROE", "ROA", "EPS",
    "研发投入", "经营性现金流", "自由现金流",
    "总资产", "净资产", "少数股东权益",
    # regulatory
    "注册资本", "实缴资本", "担保金额", "募集资金",
    "持股比例", "表决权比例", "出席比例",
    # insurance
    "基本保险金额", "现金价值", "账户价值", "身故保险金",
    "生存保险金", "满期保险金", "退保金", "保险费",
    "等待期", "犹豫期", "宽限期", "保险期间",
    "免赔额", "赔付比例", "保险责任",
    # financial_contracts
    "票面利率", "发行金额", "到期日", "期限",
    "还本付息方式", "信用评级", "募集资金用途",
    "违约情形", "提前到期", "交叉违约",
    # research
    "营业收入预测", "净利润预测", "EPS预测", "目标价",
    "投资评级", "PE估值", "PB估值", "CAGR",
    "行业增速", "市场份额", "毛利率预测",
    # Additional abbreviations and English terms
    "YoY", "QoQ", "PE", "PB", "DCF",
    "每股收益", "净资产收益率", "权益报酬率",
    "流动比率", "速动比率", "存货周转率",
    "同比增长", "环比增长", "占比", "比例", "比率",
]

# Build regex pattern dynamically
_METRIC_PATTERNS: list[re.Pattern] = [
    re.compile("|".join(re.escape(m) for m in sorted(_ALL_DOMAIN_METRICS, key=len, reverse=True))),
    # Compound patterns: X占比, X增长率, X变化
    re.compile(r"(?:[一-鿿]{2,6}(?:占比|增长率|变化率|规模|金额|比例|率))"),
]


def extract_metrics(text: str) -> list[str]:
    """Extract financial metric names from text."""
    metrics: set[str] = set()
    for pat in _METRIC_PATTERNS:
        for m in pat.finditer(text):
            metrics.add(m.group(0))
    return sorted(metrics)


# ---------------------------------------------------------------------------
# Obligation term detection
# ---------------------------------------------------------------------------

_OBLIGATION_TERMS: dict[str, str] = {
    "应当": "must", "必须": "must", "须": "must",
    "不得": "forbidden", "严禁": "forbidden", "禁止": "forbidden",
    "可以": "may", "允许": "may",
    "无需": "not_required", "不必": "not_required",
}


def detect_obligations(text: str) -> list[dict[str, Any]]:
    """Detect obligation terms (应当/不得/可以/无需) in text."""
    results: list[dict[str, Any]] = []
    for term, category in _OBLIGATION_TERMS.items():
        for m in re.finditer(re.escape(term), text):
            ctx_start = max(0, m.start() - 20)
            ctx_end = min(len(text), m.end() + 40)
            results.append({
                "term": term,
                "category": category,
                "position": m.start(),
                "context": text[ctx_start:ctx_end],
            })
    return sorted(results, key=lambda x: x["position"])


# ---------------------------------------------------------------------------
# Clause reference extraction
# ---------------------------------------------------------------------------

_CLAUSE_REF_RE = re.compile(
    r"第\s*(\d+|[零〇一二两三四五六七八九十百千万]+)\s*(?:条|款|项|目|节|章)",
)

# Reverse: Arabic number → Chinese numeral (for query expansion)
_CN_DIGITS = "零一二三四五六七八九"
_CN_POS = ["", "十", "百", "千"]


def _int_to_cn(n: int) -> str:
    """Convert integer to Chinese numeral (for clause number expansion).

    Examples: 47 → 四十七, 123 → 一百二十三, 10 → 十
    """
    if n <= 0:
        return str(n)
    if n < 10:
        return _CN_DIGITS[n]
    if n < 100:
        tens = n // 10
        ones = n % 10
        prefix = "" if tens == 1 else _CN_DIGITS[tens]
        suffix = _CN_DIGITS[ones] if ones > 0 else ""
        return f"{prefix}十{suffix}"
    if n < 1000:
        hundreds = n // 100
        rest = n % 100
        prefix = _CN_DIGITS[hundreds]
        suffix = _int_to_cn(rest) if rest > 0 else ""
        return f"{prefix}百{suffix}"
    if n < 10000:
        thousands = n // 1000
        rest = n % 1000
        prefix = _CN_DIGITS[thousands]
        suffix = _int_to_cn(rest) if rest > 0 else ""
        return f"{prefix}千{suffix}"
    return str(n)


_CLAUSE_REF_RE_LOOSE = re.compile(
    r"(?:第\s*(\d+|[零〇一二两三四五六七八九十百千万]+)\s*(?:条|款|项|目|节|章)?|"
    r"(?:条款|第)\s*(\d+))",
)


# ---------------------------------------------------------------------------
# Information density scoring
# ---------------------------------------------------------------------------

def compute_density(text: str) -> float:
    """Compute information density score.

    Formula: count(numeric_values)*3 + count(entities)*2 + count(keywords)*1

    Higher score = more information-dense content, should be prioritized
    when packing evidence.
    """
    numeric_count = len(
        re.findall(r'\d+\.?\d*\s*(?:亿|万)?元?', text)
    )
    entities = extract_entities(text)
    keywords = tokenize(text)
    return numeric_count * 3.0 + len(entities) * 2.0 + len(keywords) * 1.0


def extract_key_sentences(
    text: str,
    keywords: list[str],
    max_sentences: int = 5,
) -> list[str]:
    """Extract the most relevant sentences based on keyword overlap.

    Useful for smart truncation: keep sentences that match question keywords
    and drop less relevant ones.
    """
    sentences = re.split(r'[。；\n]', text)
    scored: list[tuple[float, str]] = []

    for s in sentences:
        s = s.strip()
        if len(s) < 10:
            continue
        score = sum(
            1.0 for kw in keywords if kw in s
        )
        if score > 0:
            scored.append((score, s))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [s for _, s in scored[:max_sentences]]


def is_structural_boundary(text: str) -> bool:
    """Check if text starts with a structural boundary marker.

    Returns True for clause starts (第X条), section headings, or table markers.
    """
    if re.match(r'第\s*[零〇一二两三四五六七八九十百千万\d]+\s*(?:条|款|节|章)', text):
        return True
    if re.match(r'(?:^|\n)\s*(?:[一二三四五六七八九十]+、|[（(][一二三四五六七八九十]+[）)])', text):
        return True
    if text.strip().startswith('|') and '---' in text:
        return True
    return False


def extract_clause_refs(text: str) -> list[str]:
    """Extract clause references from text as normalised numbers.

    Returns Arabic numerals e.g. ["47", "81", "82"].
    Also generates Chinese numeral variants for fuzzy search.
    """
    refs: list[str] = []
    seen: set[str] = set()
    for m in _CLAUSE_REF_RE.finditer(text):
        num_str = m.group(1)
        if not num_str:
            continue
        if num_str.isdigit():
            arabic = num_str
        else:
            arabic = str(_cn_to_int(num_str))
        if arabic not in seen and arabic != "0":
            seen.add(arabic)
            refs.append(arabic)
            # Also add Chinese variant for fuzzy search
            cn_variant = _int_to_cn(int(arabic))
            if cn_variant and cn_variant not in seen:
                refs.append(cn_variant)
    return refs
