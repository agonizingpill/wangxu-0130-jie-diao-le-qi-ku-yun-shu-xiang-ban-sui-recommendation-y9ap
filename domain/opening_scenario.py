"""题目故事的可重建场景与端到端自检。

数字口径与谜面一致：

* 车上还空 **12 公斤**；
* 两支双簧管装箱各重 **12 公斤**，领班同一天给的搬运分一个 **9**、一个 **2**，
  两份评分距今 **3600 天**（旧评分仍须生效，等重时 9 分那支上车）；
* 两支长笛连箱各重 **6 公斤**，长笛二重奏需要两支齐运（合计 12 公斤）；
* 两个节目各自都装得下，开场只定一个（已登海报的双簧管独奏顺序优先）；
* 四支乐器各有 **24** 份核准荐单（合计 96 张）；
* 连排 **40** 次开场，至少 **38** 次在 **6 毫秒**内报出可演节目；
* 场号报幕重试不重复开场；晚到巡演撤销记录后停演，原场号再报也开不回；
  按场号查询可见当时节目、各声部乐器号与当前停演状态。

可独立运行 ``python3 -m domain.opening_scenario``，或
``python3 -m app opening-scenario``。
"""
import json
import time
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from runtime import storage
from domain import (
    cases,
    instruments,
    opening,
    preferences,
    recommendations,
    tours,
)

CAPACITY_KG = opening.STORY_CAPACITY_KG          # 12
RATING_AGE_DAYS = opening.STORY_RATING_AGE_DAYS  # 3600
RECS_PER_INSTRUMENT = 24                         # 4 支乐器 × 24 份荐单 = 96
RUNS = 40
THRESHOLD_MS = 6.0
REQUIRED_FAST = 38

STORY_TOUR = 'tour-opening-story'
SHOW_NO = 'show-opening-001'
CANCEL_REF = 'cancel-tour-opening-late-1'

# 质量由既有装箱口径计算：mass = instrument.weight + SHELL[shell]
# 泡沫壳 +2kg、木壳 +8kg。故双簧管 weight=10 + foam 2 = 12kg；
# 长笛 weight=4 + foam 2 = 6kg。
STORY_INSTRUMENTS = [
    {
        'ref': 'oboe-rated-9', 'family': 'oboe', 'weight': 10,
        'case_ref': 'case-oboe-rated-9', 'shell': 'foam', 'capacity': 32,
        'pref_ref': 'pref-oboe-rated-9', 'performer': '双簧管甲', 'ease': 9,
        'backdate_rating': True,
    },
    {
        'ref': 'oboe-rated-2', 'family': 'oboe', 'weight': 10,
        'case_ref': 'case-oboe-rated-2', 'shell': 'foam', 'capacity': 32,
        'pref_ref': 'pref-oboe-rated-2', 'performer': '双簧管乙', 'ease': 2,
        'backdate_rating': True,
    },
    {
        'ref': 'flute-one', 'family': 'flute', 'weight': 4,
        'case_ref': 'case-flute-one', 'shell': 'foam', 'capacity': 20,
        'pref_ref': 'pref-flute-one', 'performer': '长笛学员甲', 'ease': 8,
        'backdate_rating': False,
    },
    {
        'ref': 'flute-two', 'family': 'flute', 'weight': 4,
        'case_ref': 'case-flute-two', 'shell': 'foam', 'capacity': 20,
        'pref_ref': 'pref-flute-two', 'performer': '长笛学员乙', 'ease': 8,
        'backdate_rating': False,
    },
]


def rating_day_iso(age_days=RATING_AGE_DAYS):
    """The common day on which the foreman scored both oboes (3600 days ago)."""
    return (date.today() - timedelta(days=age_days)).isoformat()


def build_story(conn, *, recs_per_instrument=RECS_PER_INSTRUMENT):
    """Create the full opening story on an open connection and register catalog."""
    tours.apply(conn, {'ref': STORY_TOUR, 'city': '海州', 'days': 14}, 'operator')
    rating_day = rating_day_iso()
    backdated_prefs = []
    recommendation_total = 0
    for item in STORY_INSTRUMENTS:
        instruments.apply(conn, {
            'ref': item['ref'], 'tour_key': STORY_TOUR,
            'family': item['family'], 'weight': item['weight'],
            'tours': STORY_TOUR,
        }, 'operator')
        cases.apply(conn, {
            'ref': item['case_ref'], 'instrument_key': item['ref'],
            'shell': item['shell'], 'capacity': item['capacity'],
            'instruments': item['ref'],
        }, 'operator')
        preferences.apply(conn, {
            'ref': item['pref_ref'], 'case_key': item['case_ref'],
            'performer': item['performer'], 'ease': item['ease'],
            'cases': item['case_ref'],
        }, 'operator')
        if item['backdate_rating']:
            # 两份搬运分是领班同一天给的，把偏好修订时间回拨到 3600 天前的同一日。
            conn.execute(
                "UPDATE preferences_revisions SET recorded_at=? WHERE ref=?",
                (f'{rating_day} 09:30:00', item['pref_ref']))
            backdated_prefs.append(item['pref_ref'])
        for index in range(recs_per_instrument):
            recommendations.apply(conn, {
                'ref': f"rec-{item['ref']}-{index:03d}",
                'preference_key': item['pref_ref'], 'case_key': item['case_ref'],
                'approved': True, 'preferences': item['pref_ref'],
                'cases': item['case_ref'],
            }, 'operator')
            recommendation_total += 1
    for spec in opening.STORY_PROGRAMS:
        opening.register_program(conn, spec, 'operator')
    return {
        'tour': STORY_TOUR,
        'instruments': len(STORY_INSTRUMENTS),
        'instrument_refs': [item['ref'] for item in STORY_INSTRUMENTS],
        'recommendations': recommendation_total,
        'recs_per_instrument': recs_per_instrument,
        'programs': len(opening.STORY_PROGRAMS),
        'program_refs': [spec['ref'] for spec in opening.STORY_PROGRAMS],
        'parts': sum(len(spec['parts']) for spec in opening.STORY_PROGRAMS),
        'capacity_kg': CAPACITY_KG,
        'rating_age_days': RATING_AGE_DAYS,
        'rating_day': rating_day,
        'backdated_preferences': backdated_prefs,
        'oboe_rating_9': 'oboe-rated-9',
        'oboe_rating_2': 'oboe-rated-2',
        'flutes': ['flute-one', 'flute-two'],
        'show_no': SHOW_NO,
    }


seed_story = build_story


def measure_planning(conn, *, runs=RUNS, threshold_ms=THRESHOLD_MS,
                     required=REQUIRED_FAST, warmup=0, body=None):
    """Time ``plan_opening`` over ``runs`` consecutive calls."""
    body = body or {'capacity_kg': CAPACITY_KG, 'tour': STORY_TOUR,
                     'preference_age_days': RATING_AGE_DAYS}
    for _ in range(warmup):
        opening.plan_opening(conn, body, 'viewer')
    timings_ms = []
    winners = []
    for _ in range(runs):
        started = time.perf_counter_ns()
        result = opening.plan_opening(conn, body, 'viewer')
        timings_ms.append((time.perf_counter_ns() - started) / 1_000_000.0)
        winners.append(result.get('program_ref'))
    fast = sum(duration < threshold_ms for duration in timings_ms)
    ordered = sorted(timings_ms)
    return {
        'runs': runs,
        'threshold_ms': threshold_ms,
        'required_fast': required,
        'fast_runs': fast,
        'passes': fast >= required,
        'winners_consistent': len(set(winners)) == 1,
        'winner': winners[0] if winners else None,
        'min_ms': round(min(timings_ms), 4),
        'median_ms': round(ordered[runs // 2], 4),
        'max_ms': round(max(timings_ms), 4),
        'timings_ms': [round(value, 4) for value in timings_ms],
    }


def _story_path(directory):
    return Path(directory) / 'opening-story.sqlite3'


def replay(path=None):
    """Build the story at ``path`` (or a temp DB) and replay every acceptance clause."""
    owns_path = path is None
    if owns_path:
        directory = TemporaryDirectory(prefix='opening-story-')
        path = _story_path(directory.name)
    path = Path(path)
    report = {}
    try:
        with storage.transaction(path) as conn:
            report['seed'] = build_story(conn)

        # —— 规划与 SLA（只读事务，连排 40 次）——
        with storage.transaction(path, write=False) as conn:
            plan = opening.plan_opening(
                conn, {'capacity_kg': CAPACITY_KG, 'tour': STORY_TOUR,
                       'preference_age_days': RATING_AGE_DAYS}, 'viewer')
            report['plan'] = {
                'status': plan['status'], 'program': plan['program_ref'],
                'parts': plan['parts'], 'part_instruments': plan['part_instruments'],
                'total_mass_kg': plan['total_mass_kg'],
                'feasible_programs': plan['feasible_programs'],
            }
            report['sla'] = measure_planning(conn)
            # 两个节目各自都装得下。
            report['both_programs_fit'] = {
                item['program_ref']: (item['feasible'], item['total_mass_kg'])
                for item in plan['programs']}
            # 载重降到 11kg：两个节目都要 12kg，哪个都凑不齐 → 留空。
            empty = opening.plan_opening(
                conn, {'capacity_kg': 11, 'tour': STORY_TOUR}, 'viewer')
            report['empty_at_11kg'] = {
                'status': empty['status'], 'program': empty['program_ref'],
                'reasons': {item['program_ref']: item['reason']
                            for item in empty['programs']}}
            # 单独排长笛二重奏也能齐两部乐器。
            duet = opening.plan_opening(
                conn, {'capacity_kg': CAPACITY_KG, 'tour': STORY_TOUR,
                       'program': 'program-flute-duet'}, 'viewer')
            report['duet'] = {
                'status': duet['status'], 'program': duet['program_ref'],
                'part_instruments': duet['part_instruments'],
                'total_mass_kg': duet['total_mass_kg']}

        # —— 报幕 / 重试 / 晚到撤销 / 查询 ——
        announce_body = {'show': SHOW_NO, 'capacity_kg': CAPACITY_KG,
                         'tour': STORY_TOUR, 'preference_age_days': RATING_AGE_DAYS}
        with storage.transaction(path) as conn:
            first = opening.announce_opening(conn, announce_body, 'operator')
            second = opening.announce_opening(conn, dict(announce_body), 'operator')
            report['announce_retry_identical'] = first == second
            report['announced'] = {
                'show': first['show'], 'program': first['program_ref'],
                'title': first['program_title'],
                'part_instruments': first['part_instruments'],
                'total_mass_kg': first['total_mass_kg'], 'status': first['status'],
            }
            show_rows = conn.execute(
                'SELECT COUNT(*) AS n FROM opening_shows WHERE show_no=?',
                (SHOW_NO,)).fetchone()['n']
            report['show_row_count_after_retry'] = show_rows

            cancel = opening.receive_cancellation(conn, {
                'cancellation': CANCEL_REF, 'tour': STORY_TOUR,
                'reason': '晚到的巡演撤销记录：本场停演',
            }, 'operator')
            report['cancellation'] = {
                'status': cancel['status'], 'shows': cancel['shows'],
                'ref': cancel['cancellation_ref']}

            inspected = opening.inspect_opening(conn, {'show_no': SHOW_NO}, 'viewer')
            report['inspect_after_cancel'] = {
                'status': inspected['status'], 'stopped': inspected['stopped'],
                'program': inspected['program_ref'],
                'title': inspected['program_title'],
                'part_instruments': inspected['part_instruments'],
                'cancellation_ref': (inspected.get('cancellation') or {}).get('ref'),
            }
            # 撤销后再拿原场号报幕：返回同一张单、仍停演，绝不重开。
            reannounce = opening.announce_opening(conn, dict(announce_body), 'operator')
            report['reannounce_after_cancel'] = {
                'status': reannounce['status'], 'stopped': reannounce['stopped'],
                'program': reannounce['program_ref'],
                'part_instruments': reannounce['part_instruments'],
            }
            report['show_row_count_final'] = conn.execute(
                'SELECT COUNT(*) AS n FROM opening_shows WHERE show_no=?',
                (SHOW_NO,)).fetchone()['n']
            report['cancel_rows'] = conn.execute(
                'SELECT COUNT(*) AS n FROM opening_cancellations').fetchone()['n']

        expected_part = {'part-oboe': ['oboe-rated-9']}
        acceptance = {
            'seed_4_instruments_96_recommendations':
                report['seed']['instruments'] == 4
                and report['seed']['recommendations'] == 96
                and report['seed']['recs_per_instrument'] == 24,
            'solo_picks_9_rating_oboe_despite_3600_days':
                report['plan']['program'] == 'program-oboe-solo'
                and report['plan']['part_instruments'] == expected_part,
            'old_ratings_still_count_with_age_param':
                report['plan']['part_instruments'] == expected_part,
            'both_programs_fit_at_12kg':
                report['both_programs_fit'] == {
                    'program-oboe-solo': (True, 12),
                    'program-flute-duet': (True, 12)},
            'duet_assembles_both_flutes_12kg':
                report['duet']['status'] == 'packed'
                and report['duet']['part_instruments'] == {'part-flute': ['flute-one', 'flute-two']}
                and report['duet']['total_mass_kg'] == 12,
            'empty_when_none_fits_at_11kg':
                report['empty_at_11kg']['status'] == 'empty'
                and report['empty_at_11kg']['program'] is None,
            'sla_38_of_40_within_6ms': report['sla']['passes']
                and report['sla']['winners_consistent'],
            'announce_retry_is_idempotent':
                report['announce_retry_identical']
                and report['show_row_count_after_retry'] == 1,
            'late_cancellation_stops_show':
                report['cancellation']['status'] == 'stopped'
                and report['inspect_after_cancel']['status'] == 'stopped'
                and report['inspect_after_cancel']['stopped'] is True
                and report['inspect_after_cancel']['cancellation_ref'] == CANCEL_REF,
            'query_keeps_program_parts_snapshot':
                report['inspect_after_cancel']['program'] == 'program-oboe-solo'
                and report['inspect_after_cancel']['title'] == '双簧管独奏'
                and report['inspect_after_cancel']['part_instruments'] == expected_part,
            'reannounce_original_show_cannot_reopen':
                report['reannounce_after_cancel']['status'] == 'stopped'
                and report['reannounce_after_cancel']['stopped'] is True
                and report['reannounce_after_cancel']['part_instruments'] == expected_part
                and report['show_row_count_final'] == 1,
        }
        report['acceptance'] = acceptance
        report['passed'] = all(acceptance.values())
        return report
    finally:
        if owns_path:
            directory.cleanup()


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', help='SQLite file; defaults to a temporary database')
    args = parser.parse_args(argv)
    if args.database:
        report = replay(Path(args.database))
    else:
        with TemporaryDirectory(prefix='opening-story-') as directory:
            report = replay(_story_path(directory))
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0 if report.get('passed') else 1


if __name__ == '__main__':
    raise SystemExit(main())
