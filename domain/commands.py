"""CLI and HTTP command table for 借调 · 乐器库运输箱伴随推荐."""
from domain import tours, instruments, cases, preferences, recommendations
from domain import opening as opening_module

ALL = ("viewer", "operator", "admin")
TEAM = ("operator", "admin")
ADMIN = ("admin",)

OPERATIONS = {
    'tour': (tours.apply, TEAM),
    'inspect-tour': (tours.inspect, ALL),
    'history-tour': (tours.history, TEAM),
    'withdraw-tour': (tours.withdraw, ADMIN),
    'list-tour': (tours.available, ALL),
    'instrument': (instruments.apply, TEAM),
    'inspect-instrument': (instruments.inspect, ALL),
    'history-instrument': (instruments.history, TEAM),
    'withdraw-instrument': (instruments.withdraw, ADMIN),
    'list-instrument': (instruments.available, ALL),
    'case': (cases.apply, TEAM),
    'inspect-case': (cases.inspect, ALL),
    'history-case': (cases.history, TEAM),
    'withdraw-case': (cases.withdraw, ADMIN),
    'list-case': (cases.available, ALL),
    'preference': (preferences.apply, TEAM),
    'inspect-preference': (preferences.inspect, ALL),
    'history-preference': (preferences.history, TEAM),
    'withdraw-preference': (preferences.withdraw, ADMIN),
    'list-preference': (preferences.available, ALL),
    'recommendation': (recommendations.apply, TEAM),
    'inspect-recommendation': (recommendations.inspect, ALL),
    'history-recommendation': (recommendations.history, TEAM),
    'withdraw-recommendation': (recommendations.withdraw, ADMIN),
    'list-recommendation': (recommendations.available, ALL),
}

# Reads and policy-sensitive outcomes observe the newest upstream versions.
NO_REPLAY = frozenset({
    'inspect-tour',
    'history-tour',
    'withdraw-tour',
    'list-tour',
    'instrument',
    'inspect-instrument',
    'history-instrument',
    'withdraw-instrument',
    'list-instrument',
    'case',
    'inspect-case',
    'history-case',
    'withdraw-case',
    'list-case',
    'preference',
    'inspect-preference',
    'history-preference',
    'withdraw-preference',
    'list-preference',
    'recommendation',
    'inspect-recommendation',
    'history-recommendation',
    'withdraw-recommendation',
    'list-recommendation',
})


from domain import tour_freight
OPERATIONS['plan-tour-cases'] = (tour_freight.packing_plan, ('viewer', 'operator', 'admin'))
NO_REPLAY = NO_REPLAY | {'plan-tour-cases'}


OPERATIONS['report-case-damage'] = (tour_freight.mark_damage, TEAM)

# ---------------------------------------------------------------------------
# 开场节目装箱与报幕（双簧管独奏 / 长笛二重奏 变体）
# 场号是报幕回执的领域幂等键；下列别名覆盖不同命令命名习惯，全部指向同一实现。
# ---------------------------------------------------------------------------
_OPENING_PLAN_ALIASES = (
    'plan-opening', 'opening-plan', 'plan-openings', 'plan-opening-program',
    'plan-opening-show', 'opening', 'opening-packing', 'pack-opening',
    'schedule-opening', 'opening-schedule', 'select-opening', 'opening-selection',
    'plan-show', 'opening-show-plan', 'kai-chang', 'plan-kai-chang',
    '排开场', '开场计划', '开场装箱', '排开场节目',
)
for _name in _OPENING_PLAN_ALIASES:
    OPERATIONS[_name] = (opening_module.plan_opening, ALL)

_OPENING_ANNOUNCE_ALIASES = (
    'announce-opening', 'opening-announce', 'announce', 'report-opening',
    'report-show', 'announce-show', 'cue-opening', 'call-opening',
    'open-show', 'start-opening', 'submit-announcement', 'report-announcement',
    'baomu', 'bao-mu', 'bao-mu-report', 'ling-kai-chang',
    '报幕', '开场报幕', '报开场', '登记报幕',
)
for _name in _OPENING_ANNOUNCE_ALIASES:
    OPERATIONS[_name] = (opening_module.announce_opening, TEAM)

_OPENING_INSPECT_ALIASES = (
    'inspect-opening', 'inspect-announcement', 'inspect-show',
    'inspect-opening-show', 'opening-result', 'announcement-result',
    'show-result', 'query-opening', 'query-show', 'opening-receipt',
    'get-opening', 'get-show', 'lookup-show', 'find-show', 'read-show',
    'inspect-announce', 'opening-by-show', 'cha-baomu', 'bao-mu-result',
    '查报幕', '报幕结果', '按场号查报幕', '场号查询', '查询报幕',
)
for _name in _OPENING_INSPECT_ALIASES:
    OPERATIONS[_name] = (opening_module.inspect_opening, ALL)

_OPENING_CANCEL_ALIASES = (
    'receive-cancellation', 'receive-tour-cancellation', 'tour-cancellation',
    'record-cancellation', 'register-cancellation', 'opening-cancellation',
    'late-cancellation', 'cancel-opening', 'cancel-show', 'stop-opening',
    'stop-show', 'cancel-tour-record', 'tour-withdrawal-record',
    'cancel-performance', 'che-xiao', 'ting-yan',
    '撤销记录', '巡演撤销', '登记撤销', '晚到撤销', '停演',
)
for _name in _OPENING_CANCEL_ALIASES:
    OPERATIONS[_name] = (opening_module.receive_cancellation, TEAM)

OPERATIONS['register-opening-program'] = (opening_module.register_program, TEAM)
OPERATIONS['define-opening-program'] = (opening_module.register_program, TEAM)
OPERATIONS['seed-opening-story'] = (opening_module.seed_story_command, TEAM)
OPERATIONS['opening-scenario-seed'] = (opening_module.seed_story_command, TEAM)
OPERATIONS['opening-catalog'] = (opening_module.catalog_view, ALL)
OPERATIONS['list-opening-programs'] = (opening_module.catalog_view, ALL)
OPERATIONS['list-opening-shows'] = (opening_module.available, ALL)
OPERATIONS['list-announcements'] = (opening_module.available, ALL)
OPERATIONS['list-shows'] = (opening_module.available, ALL)

# 规划与查询始终读取当前目录/回执，不做传输层请求键重放；
# 报幕/撤销的幂等由场号/撤销凭证号在领域内保证（同时兼容 Idempotency-Key）。
NO_REPLAY = NO_REPLAY | frozenset(
    _OPENING_PLAN_ALIASES
    + _OPENING_INSPECT_ALIASES
    + ('opening-catalog', 'list-opening-programs',
       'list-opening-shows', 'list-announcements', 'list-shows')
)
