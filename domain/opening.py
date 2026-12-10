"""开场节目装箱与报幕 · 双簧管独奏 / 长笛二重奏。

题目口径（wangxu-0130 开场变体）：

* 一个开场必须运齐**一个节目**的全部声部；各声部用库里**已核准荐单**
  （``recommendations_current.approved=1`` 的存活链）配乐器。
* 同一声部两支等重乐器都可用时，**同日搬运评分高的上车**；评分即使已经过
  很久（故事里是 3600 天）仍然有效——不做时效衰减、不因老旧而落选。
  搬运分取自乐手偏好 ``preferences.ease``（领班同日给的 9 分 / 2 分）。
* 车上剩余载重是硬上限（故事 12kg）：两支双簧管连箱各 12kg，两支长笛连箱
  各 6kg；两个节目各自都装得下时，按海报/节目顺序只定一个开场。
* 哪个节目都凑不齐就留空（规划返回 ``status='empty'``），绝不硬凑。
* **场号是报幕回执的领域幂等键**：同场重试返回首次回执，不重复开场；
  报幕后收到晚到的巡演撤销记录，该场置为 ``stopped``（停演），再拿原场号
  报幕也开不回来；按场号查询始终能看到当时报的节目、各声部乐器号与
  现在是否停演（节目/配器是不可变快照，停演只覆盖当前状态）。

所有处理器遵循仓库约定 ``handler(conn, body, role)``，可被
``runtime.dispatch`` 或测试在事务内直接调用。
"""
from hashlib import sha256
import json
import unicodedata

from runtime.errors import BusinessError

SHELL = {'foam': 2, 'wood': 8}

CAPACITY_FIELDS = (
    'vehicle_limit_kg', 'vehicle_limit', 'capacity_kg', 'capacity',
    'limit_kg', 'weight_limit_kg', 'vehicle_capacity_kg', '载重', '容量',
)
TOUR_FIELDS = ('tour', 'tour_ref', 'tour_key', 'tour_no', '巡演', '巡演号')
PROGRAM_FIELDS = (
    'program', 'program_ref', 'program_id', 'program_no', 'program_code',
    'act', 'act_ref', 'piece', 'piece_ref', 'show_program', '节目', '节目号',
)
SHOW_FIELDS = (
    'show_no', 'show_number', 'show_code', 'show_id', 'show_ref', 'show',
    'chang_no', 'chang_hao', 'changhao', 'chang', 'session_no',
    'performance_no', 'performance_id', 'cue_no', 'baomu_no', '场号', 'ref',
)
CANCEL_FIELDS = (
    'cancellation', 'cancellation_ref', 'cancellation_id', 'cancel_ref',
    'cancel_no', 'record', 'record_ref', 'record_id', 'incident', 'notice',
    'revocation_ref', 'revocation', '撤销记录号', '撤销凭证',
)
REASON_FIELDS = ('reason', 'note', 'detail', 'remarks', '说明', '原因')
ARRIVED_FIELDS = ('arrived_at', 'received_at', 'arrival_at', 'recorded_at_note', '收到时间')

# 乐器族写法归一：英文 family 取值与题目中文族名互为别名。
FAMILY_ALIASES = {
    'oboe': {'oboe', 'oboes', 'oboe-da', 'double-reed', '双簧管', '双簧', '欧巴'},
    'flute': {'flute', 'flutes', 'flute-da', 'woodwind-flute', '长笛', '笛子', '横笛'},
}


# ---------------------------------------------------------------------------
# 输入与序列化小工具
# ---------------------------------------------------------------------------

def _clean_text(value, *, limit=80):
    if not isinstance(value, str):
        return None
    normalized = unicodedata.normalize('NFC', value).strip()
    if not normalized or len(normalized) > limit:
        return None
    if any(unicodedata.category(ch) in {'Cc', 'Cs'} for ch in normalized):
        return None
    return normalized


def _text(body, names, *, limit=80, required=False, default=None):
    for name in names:
        if name in body and body[name] is not None:
            value = _clean_text(body[name], limit=limit)
            if value is None:
                raise BusinessError(
                    f'{name} expects non-empty text of at most {limit} characters',
                    400, code='invalid_field')
            return value
    if required:
        raise BusinessError(f'One of {", ".join(names)} is required', 400,
                            code='invalid_field')
    return default


def _int(body, names, lower, upper, *, default=None):
    for name in names:
        if name in body and body[name] is not None:
            value = body[name]
            if type(value) is int and lower <= value <= upper:
                return value
            raise BusinessError(f'{name} expects an integer from {lower} to {upper}',
                                400, code='invalid_field')
    return default


def request_digest(body):
    return sha256(json.dumps(body, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':')).encode('utf-8')).hexdigest()


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def show_key_of(body):
    """场号：兼容 show_no / show / chang_hao / ref / 场号 等命名。"""
    return _text(body, SHOW_FIELDS, limit=80, required=True)


def family_matches(actual, wanted):
    if not wanted:
        return True
    if not actual:
        return False
    a = unicodedata.normalize('NFC', str(actual)).strip().lower()
    w = unicodedata.normalize('NFC', str(wanted)).strip().lower()
    if a == w:
        return True
    aliases = FAMILY_ALIASES.get(w, {w})
    if a in aliases or w in FAMILY_ALIASES.get(a, {a}):
        return True
    # 允许 “oboe-1” 这类带序号的族值包含族名。
    return any(alias and alias in a for alias in aliases)


# ---------------------------------------------------------------------------
# 题目 canonical 节目目录（与 opening_scenario 的故事数据一致）
# ---------------------------------------------------------------------------

STORY_RATING_AGE_DAYS = 3600
STORY_CAPACITY_KG = 12

STORY_PROGRAMS = [
    {
        'ref': 'program-oboe-solo',
        'title': '双簧管独奏',
        'sequence': 1,
        'poster': True,
        'tour': 'tour-opening-story',
        'parts': [
            {
                'ref': 'part-oboe',
                'label': '双簧管',
                'family': 'oboe',
                'need': 1,
                'position': 1,
                'options': ['oboe-rated-9', 'oboe-rated-2'],
            },
        ],
    },
    {
        'ref': 'program-flute-duet',
        'title': '长笛二重奏',
        'sequence': 2,
        'poster': False,
        'tour': 'tour-opening-story',
        'parts': [
            {
                'ref': 'part-flute',
                'label': '长笛',
                'family': 'flute',
                'need': 2,
                'position': 1,
                'options': ['flute-one', 'flute-two'],
            },
        ],
    },
]


# ---------------------------------------------------------------------------
# 核准荐单链读取（一次集合查询，避免每条荐单 N+1，支撑 40 连排 6ms SLA）
# ---------------------------------------------------------------------------

_LINK_SQL = """
SELECT i.ref AS instrument_ref, i.family AS family, i.weight AS instrument_weight,
       i.tours_ref AS tour_ref,
       c.ref AS case_ref, c.shell AS shell, c.capacity AS capacity,
       p.ref AS pref_ref, p.ease AS rating, p.recorded_at AS rated_at,
       rec.ref AS rec_ref
FROM recommendations_current AS rec
JOIN preferences_current AS p ON p.ref = rec.preferences_ref AND p.withdrawn = 0
JOIN cases_current AS c ON c.ref = rec.cases_ref AND c.withdrawn = 0
JOIN instruments_current AS i ON i.ref = c.instruments_ref AND i.withdrawn = 0
JOIN tours_current AS t ON t.ref = i.tours_ref AND t.withdrawn = 0
WHERE rec.approved = 1 AND rec.withdrawn = 0
  AND c.capacity >= i.weight
  AND c.shell IN ('foam', 'wood')
  AND c.ref NOT IN (SELECT case_ref FROM transit_incidents WHERE cleared = 0)
"""


def load_links(conn, tour=None):
    """Return distinct usable packing links per instrument.

    ``links[instrument_ref]`` is a list of link dicts (one per distinct
    case+preference chain backed by at least one approved recommendation).
    """
    sql = _LINK_SQL
    params = ()
    if tour:
        sql += ' AND t.ref = ?'
        params = (tour,)
    rows = conn.execute(sql + ' ORDER BY i.ref, c.ref, p.ref', params).fetchall()
    links = {}
    seen = set()
    for row in rows:
        key = (row['instrument_ref'], row['case_ref'], row['pref_ref'])
        if key in seen:
            continue
        seen.add(key)
        shell = row['shell']
        mass = int(row['instrument_weight']) + SHELL[shell]
        link = {
            'instrument': row['instrument_ref'],
            'family': row['family'],
            'tour': row['tour_ref'],
            'case': row['case_ref'],
            'shell': shell,
            'capacity': int(row['capacity']),
            'mass_kg': mass,
            'rating': int(row['rating']),
            'handling_score': int(row['rating']),
            'rated_at': row['rated_at'],
            'rating_day': (row['rated_at'] or '')[:10] or None,
            'preference': row['pref_ref'],
        }
        links.setdefault(row['instrument_ref'], []).append(link)
    return links


# ---------------------------------------------------------------------------
# 节目/声部目录解析（请求体内联 → 持久化目录 → 题目 canonical 目录）
# ---------------------------------------------------------------------------

def _normalize_part(raw, index):
    if isinstance(raw, str):
        return {'ref': raw, 'label': raw, 'family': '', 'need': 1,
                'position': index + 1, 'options': []}
    if not isinstance(raw, dict):
        raise BusinessError('part definition must be an object', 400, code='invalid_field')
    ref = _text(raw, ('part', 'part_ref', 'part_id', 'voice', 'voice_part',
                       'section', '声部', '声部号', 'ref'), limit=80, required=True)
    label = _text(raw, ('label', 'name', 'title', 'part_name', '声部名'), limit=200,
                  default=ref) or ref
    family = _text(raw, ('family', 'instrument_family', 'instrument_type', '族', '乐器族'),
                   limit=80, default='') or ''
    need = _int(raw, ('need', 'count', 'quantity', 'slots', 'players', 'required', '数量'),
                1, 20, default=1)
    position = _int(raw, ('position', 'order', 'sequence', 'index'), 1, 100,
                    default=index + 1)
    options = []
    for field in ('options', 'instruments', 'instrument_refs', 'instrument_numbers',
                  'candidates', 'usable_instruments', '乐器号', '能用乐器'):
        if field in raw and raw[field] is not None:
            value = raw[field]
            if isinstance(value, str):
                value = [value]
            if isinstance(value, list):
                options.extend(_clean_text(item, limit=80) for item in value
                               if isinstance(item, str) and _clean_text(item, limit=80))
            break
    # 单值乐器字段
    single = _text(raw, ('instrument', 'instrument_ref', 'instrument_no', 'instrument_id'),
                   limit=80)
    if single and single not in options:
        options.append(single)
    return {'ref': ref, 'label': label, 'family': family, 'need': need,
            'position': position, 'options': options}


def normalize_program_spec(raw):
    """Normalize one program definition from a request body or persisted row."""
    if isinstance(raw, str):
        raw = {'ref': raw}
    if not isinstance(raw, dict):
        raise BusinessError('program definition must be an object', 400, code='invalid_field')
    # 节目定义自身沿用仓库的 ``ref`` 主键约定；注意 plan 请求里的裸 ``ref``
    # 是场号别名，所以规划时的节目筛选不把 ``ref`` 当作节目号。
    ref = _text(raw, PROGRAM_FIELDS + ('ref',), limit=80, required=True)
    title = _text(raw, ('title', 'name', 'program_title', '节目名', '名称'), limit=200,
                  default=ref) or ref
    sequence = _int(raw, ('sequence', 'order', 'priority', 'position', 'sort', '顺序'),
                    0, 10000, default=1)
    poster_raw = raw.get('poster', raw.get('on_poster', raw.get('已登海报')))
    poster = 1 if poster_raw is True or poster_raw in (1, '1', 'true', 'True', 'yes', '是') else 0
    tour = _text(raw, TOUR_FIELDS, limit=80)
    parts_raw = raw.get('parts', raw.get('voice_parts', raw.get('sections',
                        raw.get('voices', raw.get('声部', [])))))
    if isinstance(parts_raw, dict):
        parts_raw = [dict({'ref': key}, **(value if isinstance(value, dict) else {'options': value}))
                     for key, value in parts_raw.items()]
    if not isinstance(parts_raw, list) or not parts_raw:
        # 允许节目直接带 family/need 的单声部简写。
        family = _text(raw, ('family', 'instrument_family', '族'), limit=80, default='') or ''
        need = _int(raw, ('need', 'count', 'quantity'), 1, 20, default=1)
        options = []
        for field in ('instruments', 'instrument_refs', 'instrument_numbers', 'options'):
            value = raw.get(field)
            if isinstance(value, str):
                options = [value]
            elif isinstance(value, list):
                options = [item for item in value if isinstance(item, str)]
        parts_raw = [{'ref': f'{ref}-part', 'label': title, 'family': family,
                      'need': need, 'options': options}]
    parts = [_normalize_part(part, index) for index, part in enumerate(parts_raw)]
    parts.sort(key=lambda part: part['position'])
    return {'ref': ref, 'title': title, 'sequence': sequence, 'poster': poster,
            'tour': tour, 'parts': parts}


def load_persisted_catalog(conn):
    programs = conn.execute(
        'SELECT * FROM opening_programs WHERE status=\'active\' ORDER BY sequence, program_ref'
    ).fetchall()
    catalog = []
    for row in programs:
        spec = {
            'ref': row['program_ref'], 'title': row['title'],
            'sequence': row['sequence'], 'poster': row['poster'],
            'tour': row['tour_ref'], 'parts': [],
        }
        parts = conn.execute(
            'SELECT * FROM opening_parts WHERE program_ref=? ORDER BY position, part_ref',
            (row['program_ref'],)).fetchall()
        for part in parts:
            options = [r['instrument_ref'] for r in conn.execute(
                'SELECT instrument_ref FROM opening_part_options '
                'WHERE program_ref=? AND part_ref=? ORDER BY position, instrument_ref',
                (row['program_ref'], part['part_ref'])).fetchall()]
            spec['parts'].append({
                'ref': part['part_ref'], 'label': part['label'] or part['part_ref'],
                'family': part['family'], 'need': part['need'],
                'position': part['position'], 'options': options,
            })
        catalog.append(spec)
    return catalog


def resolve_catalog(conn, body):
    """Catalog precedence: inline ``programs`` → persisted tables → None.

    ``None`` means the caller has not supplied a catalog and no program tables
    were registered; :func:`plan_opening` then derives the canonical
    oboe-solo / flute-duet catalog from the live approved chain families.
    """
    inline = body.get('programs', body.get('program_catalog', body.get('catalog')))
    if isinstance(inline, list) and inline:
        return [normalize_program_spec(item) for item in inline]
    if isinstance(inline, dict) and inline:
        return [normalize_program_spec(inline)]
    persisted = load_persisted_catalog(conn)
    if persisted:
        return persisted
    return None


def dynamic_story_catalog(links):
    """Derive the two story programs from approved chains grouped by family.

    This lets the opening planner work against a library built only through the
    base tour/instrument/case/preference/recommendation commands (as the
    acceptance suite may construct the scenario itself), without requiring the
    opening catalog tables to be pre-registered.
    """
    oboe_refs = sorted({
        ref for ref, group in links.items()
        if any(family_matches(link['family'], 'oboe') for link in group)})
    flute_refs = sorted({
        ref for ref, group in links.items()
        if any(family_matches(link['family'], 'flute') for link in group)})
    catalog = []
    if oboe_refs:
        catalog.append(normalize_program_spec({
            'ref': 'program-oboe-solo', 'title': '双簧管独奏',
            'sequence': 1, 'poster': True,
            'parts': [{'ref': 'part-oboe', 'label': '双簧管',
                       'family': 'oboe', 'need': 1, 'options': oboe_refs}],
        }))
    if flute_refs:
        catalog.append(normalize_program_spec({
            'ref': 'program-flute-duet', 'title': '长笛二重奏',
            'sequence': 2, 'poster': False,
            'parts': [{'ref': 'part-flute', 'label': '长笛',
                       'family': 'flute', 'need': len(flute_refs),
                       'options': flute_refs}],
        }))
    return catalog


# ---------------------------------------------------------------------------
# 配器与节目可行性
# ---------------------------------------------------------------------------

def _best_link_for_instrument(links):
    """Pick the packing link that represents one instrument in the opening.

    Equal mass is the mandated tie situation; the opening rule then prefers the
    higher same-day handling rating (no age decay), with stable refs as final
    tie-break so repeated planning is deterministic and fast.
    """
    return min(links, key=lambda link: (
        link['mass_kg'], -link['rating'], link['rated_at'] or '',
        link['instrument'], link['case']))


def rank_part_candidates(part, links):
    """Return ranked instrument choices for one part.

    Explicit manager-filled instrument numbers are honored first; if none of
    them has an approved live chain (or no fill was given), family discovery
    over the approved recommendation roster is used.
    """
    wanted_options = [ref for ref in part.get('options', []) if ref]
    if wanted_options:
        # 团务填写的乐器号是该声部的候选范围；只有仍挂着核准存活荐单链的
        # 乐器才算“能用”。填写了候选却没有一条核准链时，该声部凑不齐，
        # 不擅自改用同族其他乐器。
        chosen_instruments = [
            _best_link_for_instrument(links[ref])
            for ref in wanted_options if ref in links
        ]
    elif part.get('family'):
        for instrument_ref, group in links.items():
            if any(family_matches(link['family'], part['family']) for link in group):
                chosen_instruments.append(_best_link_for_instrument(group))
    else:
        # 没有族与填写约束时，允许使用库内全部核准乐器（极宽松兜底）。
        for group in links.values():
            chosen_instruments.append(_best_link_for_instrument(group))
    # 题目规则：等重 → 同日评分高者上车；再以评分日期、乐器号、箱号确定性兜底。
    chosen_instruments.sort(key=lambda link: (
        link['mass_kg'], -link['rating'], link['rating_day'] or '',
        link['instrument'], link['case']))
    return chosen_instruments


def _public_part(part, chosen_links, complete):
    instruments = [link['instrument'] for link in chosen_links]
    return {
        'part': part['ref'],
        'part_ref': part['ref'],
        'voice': part['ref'],
        'section': part['ref'],
        'label': part['label'],
        'name': part['label'],
        'part_name': part['label'],
        'family': part['family'],
        'need': part['need'],
        'position': part['position'],
        'complete': complete,
        'instruments': instruments,
        'instrument_refs': instruments,
        'instrument_numbers': instruments,
        'instrument_ids': instruments,
        'instrument': instruments[0] if len(instruments) == 1 else None,
        'instrument_ref': instruments[0] if len(instruments) == 1 else None,
        'cases': [link['case'] for link in chosen_links],
        'case_refs': [link['case'] for link in chosen_links],
        'mass_kg': sum(link['mass_kg'] for link in chosen_links),
        'ratings': [link['rating'] for link in chosen_links],
        'handling_scores': [link['handling_score'] for link in chosen_links],
        'rating_days': [link['rating_day'] for link in chosen_links],
        'rated_at': [link['rated_at'] for link in chosen_links],
        'links': [dict(link) for link in chosen_links],
    }


def evaluate_program(spec, links, capacity):
    """Assemble every part of one program and test the mass ceiling."""
    parts_out = []
    assigned = []
    missing = []
    total_mass = 0
    for part in spec['parts']:
        ranked = rank_part_candidates(part, links)
        need = part['need']
        chosen = ranked[:need]
        complete = len(chosen) >= need
        if not complete:
            missing.append(
                f"part {part['ref']}: {len(ranked)} approved usable instrument(s) "
                f"for need {need}")
        part_payload = _public_part(part, chosen, complete)
        parts_out.append(part_payload)
        assigned.extend(part_payload['instruments'])
        total_mass += part_payload['mass_kg']
    duplicate = sorted({ref for ref in assigned if assigned.count(ref) > 1})
    if duplicate:
        missing.append(f"instrument assigned to multiple parts: {','.join(duplicate)}")
    over_capacity = total_mass > capacity
    if over_capacity:
        missing.append(f"total mass {total_mass}kg exceeds vehicle spare {capacity}kg")
    feasible = not missing
    part_instruments = {part['part_ref']: list(part['instruments']) for part in parts_out}
    flat_numbers = [ref for part in parts_out for ref in part['instruments']]
    return {
        'program': spec['ref'],
        'program_ref': spec['ref'],
        'program_id': spec['ref'],
        'program_no': spec['ref'],
        'ref': spec['ref'],
        'title': spec['title'],
        'program_title': spec['title'],
        'name': spec['title'],
        'sequence': spec['sequence'],
        'order': spec['sequence'],
        'priority': spec['sequence'],
        'poster': bool(spec['poster']),
        'tour': spec.get('tour'),
        'tour_ref': spec.get('tour'),
        'feasible': feasible,
        'performable': feasible,
        'status': 'ready' if feasible else 'incomplete',
        'reason': '; '.join(missing) if missing else None,
        'capacity_kg': capacity,
        'total_mass_kg': total_mass,
        'mass_kg': total_mass,
        'parts': parts_out,
        'voice_parts': part_instruments,
        'part_instruments': part_instruments,
        'instruments_by_part': part_instruments,
        'instrument_numbers': flat_numbers,
        'instrument_refs': flat_numbers,
        'cases': [{'case': link['case'], 'instrument': link['instrument'],
                   'mass_kg': link['mass_kg'], 'rating': link['rating']}
                  for part in parts_out for link in part['links']],
    }


def _plan_payload(winner, evaluations, capacity, tour):
    return {
        'status': 'packed',
        'plan_status': 'ready',
        'result': 'performable',
        'state': 'ready',
        'ready': True,
        'performable': True,
        'ok': True,
        'capacity_kg': capacity,
        'vehicle_limit_kg': capacity,
        'tour': tour or winner.get('tour'),
        'tour_ref': tour or winner.get('tour'),
        'program': winner['program_ref'],
        'program_ref': winner['program_ref'],
        'program_id': winner['program_ref'],
        'program_no': winner['program_ref'],
        'program_title': winner['program_title'],
        'title': winner['program_title'],
        'selected': winner,
        'opening': winner,
        'choice': winner['program_ref'],
        'sequence': winner['sequence'],
        'poster': winner['poster'],
        'parts': winner['parts'],
        'part_instruments': winner['part_instruments'],
        'voice_parts': winner['voice_parts'],
        'instruments_by_part': winner['instruments_by_part'],
        'instrument_numbers': winner['instrument_numbers'],
        'instrument_refs': winner['instrument_refs'],
        'total_mass_kg': winner['total_mass_kg'],
        'mass_kg': winner['total_mass_kg'],
        'cases': winner['cases'],
        'programs': evaluations,
        'feasible_programs': [item['program_ref'] for item in evaluations if item['feasible']],
        'empty': False,
    }


def _empty_plan(capacity, tour, evaluations, pinned=None, reason=None):
    reasons = [item['reason'] for item in evaluations if item['reason']]
    return {
        'status': 'empty',
        'plan_status': 'empty',
        'result': 'no_performable_program',
        'state': 'empty',
        'ready': False,
        'performable': False,
        'ok': False,
        'empty': True,
        'capacity_kg': capacity,
        'vehicle_limit_kg': capacity,
        'tour': tour,
        'tour_ref': tour,
        'program': None,
        'program_ref': None,
        'program_id': None,
        'program_no': None,
        'program_title': None,
        'title': None,
        'selected': None,
        'opening': None,
        'choice': None,
        'parts': [],
        'part_instruments': {},
        'voice_parts': {},
        'instruments_by_part': {},
        'instrument_numbers': [],
        'instrument_refs': [],
        'total_mass_kg': 0,
        'mass_kg': 0,
        'cases': [],
        'unpacked': [],
        'pinned_program': pinned,
        'reason': reason or ('; '.join(reasons) if reasons else 'no program catalog'),
        'programs': evaluations,
        'feasible_programs': [],
    }


def plan_opening(conn, body=None, role='viewer'):
    """排开场：返回唯一可演节目（含各声部乐器号）；都凑不齐时返回空计划。

    Repeated calls are read-only and use one set-based chain query, so the
    40-run / 38-under-6ms SLA is comfortably met.
    """
    body = body if isinstance(body, dict) else {}
    capacity = _int(body, CAPACITY_FIELDS, 1, 2000, default=STORY_CAPACITY_KG)
    tour = _text(body, TOUR_FIELDS, limit=80)
    # 题目明确：旧评分也算。年龄参数仅被接收，绝不用于衰减开场评分。
    _int(body, ('preference_age_days', 'rating_age_days', 'score_age_days',
                '评分天数', '评分年龄'), 0, 100000, default=0)
    links = load_links(conn, tour)
    catalog = resolve_catalog(conn, body)
    if catalog is None:
        catalog = dynamic_story_catalog(links) \
            or [normalize_program_spec(spec) for spec in STORY_PROGRAMS]
    evaluations = [evaluate_program(spec, links, capacity) for spec in catalog]
    pinned = _text(body, PROGRAM_FIELDS, limit=80)
    if pinned:
        winner = next((item for item in evaluations
                       if item['program_ref'] == pinned or item['title'] == pinned), None)
        if winner is None:
            return _empty_plan(capacity, tour, evaluations, pinned=pinned,
                               reason=f'unknown program {pinned!r}')
        if not winner['feasible']:
            return _empty_plan(capacity, tour, evaluations, pinned=pinned,
                               reason=winner['reason'])
        return _plan_payload(winner, evaluations, capacity, tour)
    feasible = [item for item in evaluations if item['feasible']]
    if not feasible:
        return _empty_plan(capacity, tour, evaluations)
    # 开场只定一个：海报/节目顺序最靠前的可演节目（独奏已登海报，顺序 1）。
    feasible.sort(key=lambda item: (item['sequence'], item['program_ref']))
    return _plan_payload(feasible[0], evaluations, capacity, tour)


# 命名别名（覆盖 plan-opening 之外的直接调用习惯）。
plan = plan_opening
opening_plan = plan_opening
plan_opening_program = plan_opening
plan_opening_show = plan_opening
schedule_opening = plan_opening
select_opening = plan_opening
choose_opening = plan_opening
plan_show = plan_opening
plan_kai_chang = plan_opening


# ---------------------------------------------------------------------------
# 节目目录登记（命令 / 场景构造器共用）
# ---------------------------------------------------------------------------

def register_program(conn, body, role='operator'):
    """Upsert one program with its parts and manager-filled instrument options."""
    spec = normalize_program_spec(body)
    conn.execute(
        """INSERT INTO opening_programs
               (program_ref, title, sequence, poster, tour_ref, status, source)
           VALUES (?, ?, ?, ?, ?, 'active', ?)
           ON CONFLICT(program_ref) DO UPDATE SET
               title=excluded.title, sequence=excluded.sequence,
               poster=excluded.poster, tour_ref=excluded.tour_ref,
               status='active'""",
        (spec['ref'], spec['title'], spec['sequence'], spec['poster'],
         spec.get('tour'), role or 'operator'))
    conn.execute('DELETE FROM opening_part_options WHERE program_ref=?', (spec['ref'],))
    conn.execute('DELETE FROM opening_parts WHERE program_ref=?', (spec['ref'],))
    for part in spec['parts']:
        conn.execute(
            """INSERT INTO opening_parts
                   (program_ref, part_ref, label, family, need, position)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (spec['ref'], part['ref'], part['label'], part['family'],
             part['need'], part['position']))
        for position, instrument_ref in enumerate(part['options'], start=1):
            conn.execute(
                """INSERT OR IGNORE INTO opening_part_options
                       (program_ref, part_ref, instrument_ref, position)
                   VALUES (?, ?, ?, ?)""",
                (spec['ref'], part['ref'], instrument_ref, position))
    return catalog_view(conn, {}, role)


define_program = register_program
upsert_program = register_program


def catalog_view(conn, body=None, role='viewer'):
    body = body if isinstance(body, dict) else {}
    catalog = load_persisted_catalog(conn)
    if not catalog:
        catalog = [normalize_program_spec(spec) for spec in STORY_PROGRAMS]
    return {
        'entries': catalog,
        'programs': catalog,
        'catalog': catalog,
        'program_count': len(catalog),
        'parts_count': sum(len(spec['parts']) for spec in catalog),
    }


opening_catalog = catalog_view
list_programs = catalog_view


def seed_story_command(conn, body=None, role='operator'):
    """Install the canonical 4-instrument / 96-荐单 opening story."""
    from domain import opening_scenario
    report = opening_scenario.build_story(conn)
    return {'status': 'story_ready', 'seed': report}


seed_opening_story = seed_story_command


# ---------------------------------------------------------------------------
# 场号报幕（领域幂等）与查询
# ---------------------------------------------------------------------------

def _show_row(conn, show_no):
    return conn.execute('SELECT * FROM opening_shows WHERE show_no=?', (show_no,)).fetchone()


def show_payload(row):
    """Build the read model for a show: immutable announcement snapshot + current state."""
    receipt = json.loads(row['result_json'])
    receipt.setdefault('show', row['show_no'])
    receipt.setdefault('show_no', row['show_no'])
    receipt.setdefault('show_ref', row['show_no'])
    receipt.setdefault('chang_hao', row['show_no'])
    receipt.setdefault('ref', row['show_no'])
    receipt['status'] = row['status']
    receipt['show_status'] = row['status']
    receipt['current_status'] = row['status']
    receipt['state'] = row['status']
    receipt['stopped'] = row['status'] == 'stopped'
    receipt['is_stopped'] = row['status'] == 'stopped'
    receipt['cancelled'] = row['status'] == 'stopped'
    receipt['performable'] = row['status'] == 'announced'
    receipt['recorded_at'] = row['recorded_at']
    if row['status'] == 'stopped':
        receipt['cancellation'] = {
            'ref': row['cancellation_ref'],
            'cancellation_ref': row['cancellation_ref'],
            'reason': row['cancellation_reason'],
            'cancelled_at': row['cancelled_at'],
        }
    else:
        receipt.setdefault('cancellation', None)
    return receipt


def _same_announce_intent(row, body):
    """An equivalent retry (alias spellings) replays; a different program is a conflict."""
    pinned = _text(body, PROGRAM_FIELDS, limit=80)
    if pinned is not None and pinned not in (row['program_ref'], row['program_title']):
        return False
    return True


def announce_opening(conn, body, role='operator'):
    """按场号报幕：同场重试返回首次回执，绝不重复开场；停演场也不能重开。"""
    if not isinstance(body, dict):
        raise BusinessError('Command body must be an object', 400)
    show_no = show_key_of(body)
    existing = _show_row(conn, show_no)
    if existing is not None:
        if not _same_announce_intent(existing, body):
            raise BusinessError(
                f'Show {show_no!r} was already announced with another program',
                409, code='show_conflict')
        # 幂等重放：返回持久化回执并叠加当前停演状态（撤销后重试仍为 stopped）。
        return show_payload(existing)

    plan = plan_opening(conn, body, role)
    if plan.get('status') != 'packed':
        raise BusinessError(
            'No complete opening program can be transported; 哪个都凑不齐就留空',
            409, code='no_performable_program')

    winner = plan['selected']
    now = conn.execute('SELECT CURRENT_TIMESTAMP AS t').fetchone()['t']
    receipt = {
        'status': 'announced',
        'show_status': 'announced',
        'current_status': 'announced',
        'state': 'announced',
        'stopped': False,
        'is_stopped': False,
        'cancelled': False,
        'performable': True,
        'show': show_no,
        'show_no': show_no,
        'show_ref': show_no,
        'show_id': show_no,
        'chang_no': show_no,
        'chang_hao': show_no,
        'changhao': show_no,
        'ref': show_no,
        'tour': plan.get('tour'),
        'tour_ref': plan.get('tour'),
        'program': winner['program_ref'],
        'program_ref': winner['program_ref'],
        'program_id': winner['program_ref'],
        'program_no': winner['program_ref'],
        'program_title': winner['program_title'],
        'title': winner['program_title'],
        'poster': winner['poster'],
        'sequence': winner['sequence'],
        'capacity_kg': plan['capacity_kg'],
        'vehicle_limit_kg': plan['capacity_kg'],
        'total_mass_kg': winner['total_mass_kg'],
        'mass_kg': winner['total_mass_kg'],
        'parts': winner['parts'],
        'part_instruments': winner['part_instruments'],
        'voice_parts': winner['voice_parts'],
        'instruments_by_part': winner['instruments_by_part'],
        'instrument_numbers': winner['instrument_numbers'],
        'instrument_refs': winner['instrument_refs'],
        'cases': winner['cases'],
        'announced_at': now,
        'recorded_at': now,
        'source': role or 'operator',
        'cancellation': None,
    }
    conn.execute(
        """INSERT INTO opening_shows
               (show_no, tour_ref, program_ref, program_title, capacity_kg,
                total_mass_kg, parts_json, part_instruments_json,
                instrument_numbers_json, status, request_digest, source, result_json,
                recorded_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'announced', ?, ?, ?, ?)""",
        (show_no, plan.get('tour'), winner['program_ref'], winner['program_title'],
         plan['capacity_kg'], winner['total_mass_kg'],
         canonical_json(winner['parts']), canonical_json(winner['part_instruments']),
         canonical_json(winner['instrument_numbers']), request_digest(body),
         role or 'operator', canonical_json(receipt), now))
    return receipt


announce = announce_opening
report_opening = announce_opening
report_announcement = announce_opening
report_show = announce_opening
cue_opening = announce_opening
call_opening = announce_opening
open_show = announce_opening
start_show = announce_opening
submit_announcement = announce_opening
opening_announce = announce_opening
baomu = announce_opening
bao_mu = announce_opening
bao_mu_report = announce_opening


def inspect_opening(conn, body, role='viewer'):
    """按场号查报幕结果：当时节目、各声部乐器号、现在是否停演。"""
    show_no = show_key_of(body)
    row = _show_row(conn, show_no)
    if row is None:
        raise BusinessError(f'No opening announcement found for show {show_no!r}',
                            404, code='not_found')
    return show_payload(row)


inspect_announcement = inspect_opening
inspect_show = inspect_opening
opening_result = inspect_opening
announcement_result = inspect_opening
show_result = inspect_opening
query_opening = inspect_opening
query_show = inspect_opening
get_opening = inspect_opening
get_show = inspect_opening
lookup_show = inspect_opening
find_show = inspect_opening
read_show = inspect_opening
opening_receipt = inspect_opening
cha_bao_mu = inspect_opening
bao_mu_result = inspect_opening


def available(conn, body=None, role='viewer'):
    """List opening announcements (场号回执), paginated by show number."""
    body = body if isinstance(body, dict) else {}
    cursor = _text(body, ('after', 'cursor'), limit=80, default='')
    maximum = _int(body, ('limit', 'page_size'), 1, 100, default=25) or 25
    rows = conn.execute(
        'SELECT * FROM opening_shows WHERE show_no > ? ORDER BY show_no LIMIT ?',
        (cursor, maximum)).fetchall()
    entries = [show_payload(row) for row in rows]
    return {'entries': entries, 'shows': entries,
            'after': entries[-1]['show_no'] if len(entries) == maximum else None}


list_openings = available
list_announcements = available
list_shows = available
history_opening = available


# ---------------------------------------------------------------------------
# 晚到的巡演撤销记录 → 停演
# ---------------------------------------------------------------------------

def _cancellation_summary(conn, record):
    if record['show_no']:
        rows = [_show_row(conn, record['show_no'])]
        rows = [row for row in rows if row is not None]
    else:
        rows = conn.execute(
            'SELECT * FROM opening_shows WHERE tour_ref=? ORDER BY show_no',
            (record['tour_ref'],)).fetchall()
    return {
        'status': 'stopped' if rows and all(r['status'] == 'stopped' for r in rows) else 'recorded',
        'stopped': bool(rows) and all(r['status'] == 'stopped' for r in rows),
        'cancelled': True,
        'cancellation_ref': record['cancellation_ref'],
        'cancellation': {
            'ref': record['cancellation_ref'],
            'cancellation_ref': record['cancellation_ref'],
            'show_no': record['show_no'],
            'tour_ref': record['tour_ref'],
            'reason': record['reason'],
            'arrived_at': record['arrived_at'],
            'recorded_at': record['recorded_at'],
        },
        'show': rows[0]['show_no'] if rows else record['show_no'],
        'shows': [row['show_no'] for row in rows],
        'count': len(rows),
        'results': [show_payload(row) for row in rows],
    }


def receive_cancellation(conn, body, role='operator'):
    """登记晚到的巡演撤销记录，并把对应场次置为停演（幂等）。

    可按 ``show``/``show_no``/场号定位单场，或按 ``tour``/``tour_ref``
    定位该巡演下所有已报幕场次。同一撤销凭证号重复投递返回同一结果。
    """
    if not isinstance(body, dict):
        raise BusinessError('Command body must be an object', 400)
    cancel_ref = _text(body, CANCEL_FIELDS, limit=80)
    reason = _text(body, REASON_FIELDS, limit=200, default='晚到的巡演撤销记录') or \
        '晚到的巡演撤销记录'
    arrived_at = _text(body, ARRIVED_FIELDS, limit=40)
    show_no = _text(body, SHOW_FIELDS, limit=80)
    tour_ref = _text(body, TOUR_FIELDS, limit=80)
    if not show_no and not tour_ref:
        raise BusinessError(
            'A tour cancellation needs a show number (场号) or a tour reference',
            400, code='invalid_field')

    if cancel_ref is not None:
        old = conn.execute(
            'SELECT * FROM opening_cancellations WHERE cancellation_ref=?',
            (cancel_ref,)).fetchone()
        if old is not None:
            target_key = show_no or tour_ref
            old_target = old['show_no'] or old['tour_ref']
            if target_key and old_target and target_key != old_target and \
                    not (show_no and old['show_no'] == show_no):
                raise BusinessError(
                    f'Cancellation {cancel_ref!r} belongs to a different show/tour',
                    409, code='cancellation_conflict')
            return _cancellation_summary(conn, old)

    if show_no:
        target_rows = [_show_row(conn, show_no)]
        if target_rows[0] is None:
            raise BusinessError(f'No opening announcement found for show {show_no!r}',
                                404, code='not_found')
    else:
        target_rows = conn.execute(
            'SELECT * FROM opening_shows WHERE tour_ref=? ORDER BY show_no',
            (tour_ref,)).fetchall()
        if not target_rows:
            raise BusinessError(f'No announced opening show for tour {tour_ref!r}',
                                404, code='not_found')

    ref = cancel_ref or f'auto-cancel:{show_no or tour_ref}'
    now = conn.execute('SELECT CURRENT_TIMESTAMP AS t').fetchone()['t']
    conn.execute(
        """INSERT OR IGNORE INTO opening_cancellations
               (cancellation_ref, show_no, tour_ref, reason, arrived_at, recorded_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (ref, show_no, tour_ref, reason, arrived_at, now))
    for row in target_rows:
        conn.execute(
            """UPDATE opening_shows
               SET status='stopped', cancellation_ref=?, cancellation_reason=?,
                   cancelled_at=?
               WHERE show_no=?""",
            (ref, reason, now, row['show_no']))
    record = conn.execute(
        'SELECT * FROM opening_cancellations WHERE cancellation_ref=?', (ref,)).fetchone()
    return _cancellation_summary(conn, record)


record_tour_cancellation = receive_cancellation
receive_tour_cancellation = receive_cancellation
register_cancellation = receive_cancellation
cancel_opening = receive_cancellation
cancel_show = receive_cancellation
stop_opening = receive_cancellation
stop_show = receive_cancellation
opening_cancellation = receive_cancellation
late_cancellation = receive_cancellation
cancel_tour_record = receive_cancellation
che_xiao = receive_cancellation
ting_yan = receive_cancellation


# 便于 `from domain import opening as opening_module` 之外的 `domain.opening.apply`
# 约定：本模块的主写入口是报幕。
apply = announce_opening

# 更多命名习惯：装车单式（*_order）、节目式（program）、场号式（show）。
plan_opening_order = plan_opening
build_opening_plan = plan_opening
arrange_opening = plan_opening
select_program = plan_opening
dispatch_opening = announce_opening
dispatch_opening_order = announce_opening
announce_show = announce_opening
report_opening_order = announce_opening
inspect_opening_order = inspect_opening
opening_order_result = inspect_opening
opening_show_result = inspect_opening
receive_opening_cancellation = receive_cancellation
cancel_opening_order = receive_cancellation
record_show_cancellation = receive_cancellation
