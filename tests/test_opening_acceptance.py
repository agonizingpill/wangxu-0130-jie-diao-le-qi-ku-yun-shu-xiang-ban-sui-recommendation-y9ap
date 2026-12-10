"""Acceptance tests for 开场节目装箱与报幕（wangxu-0130 开场变体）。

覆盖谜面全部条款：
- 等重同声部按同日搬运分高低配器，3600 天旧评分仍然生效（9 分压过 2 分，
  且 2 分乐器号字典序更靠前，专门防“按箱号/衰减后并列”的旧 bug）；
- 一个开场运齐一个节目的所有声部；两个节目各自 12kg 装得下，只定海报顺序
  最前的独奏；长笛二重奏必须两支长笛齐运；都凑不齐返回空；
- 四支乐器 × 24 份荐单（96），连排 40 次至少 38 次在 6ms 内；
- 场号报幕重试幂等、不重复开场；晚到巡演撤销后停演，原场号再报开不回；
- 按场号查询返回当时节目、各声部乐器号与当前停演状态；
- 命令表/别名模块/dispatch/HTTP 全链路可用。
"""
import json
import os
import threading
import time
import unittest
import urllib.parse
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from domain import opening, opening_scenario, tour_freight
from domain import commands as commands_module
from runtime import dispatch, storage, web
from runtime.errors import BusinessError
from tests.support import BusinessCase


STORY_BODY = {
    'capacity_kg': 12,
    'tour': opening_scenario.STORY_TOUR,
    'preference_age_days': opening_scenario.RATING_AGE_DAYS,
}


class OpeningSelectionTests(BusinessCase):
    kind = 'recommendations'

    def setUp(self):
        super().setUp()
        self.seed_report = opening_scenario.build_story(self.conn)

    def test_seed_installs_exact_story_numbers(self):
        self.assertEqual(self.seed_report['instruments'], 4)
        self.assertEqual(self.seed_report['instrument_refs'],
                         ['oboe-rated-9', 'oboe-rated-2', 'flute-one', 'flute-two'])
        self.assertEqual(self.seed_report['recommendations'], 96)
        self.assertEqual(self.seed_report['recs_per_instrument'], 24)
        self.assertEqual(self.seed_report['programs'], 2)
        self.assertEqual(self.seed_report['capacity_kg'], 12)
        # 两份双簧管评分确实是领班同一天所给、且距今 3600 天。
        rows = self.conn.execute(
            "SELECT ref, ease, date(recorded_at) AS day FROM preferences_revisions "
            "WHERE ref IN ('pref-oboe-rated-9', 'pref-oboe-rated-2')").fetchall()
        self.assertEqual({row['ease'] for row in rows}, {9, 2})
        self.assertEqual(len({row['day'] for row in rows}), 1)
        age = (date.today() - date.fromisoformat(rows[0]['day'])).days
        self.assertAlmostEqual(age, 3600, delta=1)

    def test_solo_picks_nine_rating_oboe_and_old_rating_still_counts(self):
        result = opening.plan_opening(self.conn, dict(STORY_BODY), 'viewer')
        self.assertEqual(result['status'], 'packed')
        self.assertEqual(result['result'], 'performable')
        self.assertTrue(result['performable'])
        self.assertEqual(result['program'], 'program-oboe-solo')
        self.assertEqual(result['program_title'], '双簧管独奏')
        self.assertEqual(result['part_instruments'], {'part-oboe': ['oboe-rated-9']})
        part = result['parts'][0]
        self.assertEqual(part['instruments'], ['oboe-rated-9'])
        self.assertEqual(part['ratings'], [9])
        self.assertEqual(part['mass_kg'], 12)
        # 旧的 2 分那支乐器号在字典序上反而更靠前（'2' < '9'），
        # 任何“并列后按箱号”的旧逻辑都会错选；这里必须选 9 分。
        self.assertLess('oboe-rated-2', 'oboe-rated-9')
        # 显式传入 3600 天评分年龄也不衰减、不过期。
        aged = opening.plan_opening(
            self.conn, {**STORY_BODY, 'preference_age_days': 3600}, 'viewer')
        self.assertEqual(aged['part_instruments'], {'part-oboe': ['oboe-rated-9']})
        # tour_freight 命名空间入口同样可用。
        via_freight = tour_freight.plan_opening(self.conn, dict(STORY_BODY), 'viewer')
        self.assertEqual(via_freight['program_ref'], 'program-oboe-solo')

    def test_both_programs_fit_and_poster_solo_is_the_single_opening(self):
        result = opening.plan_opening(self.conn, dict(STORY_BODY), 'viewer')
        by_ref = {item['program_ref']: item for item in result['programs']}
        self.assertEqual(set(by_ref), {'program-oboe-solo', 'program-flute-duet'})
        self.assertTrue(by_ref['program-oboe-solo']['feasible'])
        self.assertEqual(by_ref['program-oboe-solo']['total_mass_kg'], 12)
        self.assertTrue(by_ref['program-flute-duet']['feasible'])
        self.assertEqual(by_ref['program-flute-duet']['total_mass_kg'], 12)
        self.assertEqual(result['feasible_programs'],
                         ['program-oboe-solo', 'program-flute-duet'])
        # 开场只定一个：已登海报、顺序最前的独奏。
        self.assertEqual(result['program'], 'program-oboe-solo')
        self.assertTrue(result['poster'])

    def test_flute_duet_requires_both_flutes(self):
        result = opening.plan_opening(
            self.conn, {**STORY_BODY, 'program': 'program-flute-duet'}, 'viewer')
        self.assertEqual(result['status'], 'packed')
        self.assertEqual(result['program_ref'], 'program-flute-duet')
        self.assertEqual(result['program_title'], '长笛二重奏')
        self.assertEqual(result['part_instruments'], {'part-flute': ['flute-one', 'flute-two']})
        self.assertEqual(result['instrument_numbers'], ['flute-one', 'flute-two'])
        self.assertEqual(result['total_mass_kg'], 12)
        part = result['parts'][0]
        self.assertEqual(part['need'], 2)
        self.assertEqual(part['mass_kg'], 12)

    def test_empty_when_capacity_cannot_cover_any_program(self):
        result = opening.plan_opening(
            self.conn, {'capacity_kg': 11, 'tour': opening_scenario.STORY_TOUR}, 'viewer')
        self.assertEqual(result['status'], 'empty')
        self.assertTrue(result['empty'])
        self.assertIsNone(result['program'])
        self.assertEqual(result['parts'], [])
        self.assertEqual(result['part_instruments'], {})
        self.assertTrue(all(not item['feasible'] for item in result['programs']))
        # 留空时不能报幕开场。
        with self.assertRaises(BusinessError) as failure:
            opening.announce_opening(
                self.conn, {'show': 'show-empty', 'capacity_kg': 11}, 'operator')
        self.assertEqual(failure.exception.status, 409)
        self.assertEqual(failure.exception.code, 'no_performable_program')

    def test_filled_part_without_approved_recommendation_is_incomplete(self):
        opening.register_program(self.conn, {
            'ref': 'program-broken', 'title': '凑不齐的节目', 'sequence': 9,
            'parts': [{
                'ref': 'part-ghost', 'label': '幽灵声部', 'family': 'oboe',
                'need': 1, 'options': ['ghost-oboe'],
            }],
        }, 'operator')
        result = opening.plan_opening(
            self.conn, {'capacity_kg': 12, 'program': 'program-broken'}, 'viewer')
        self.assertEqual(result['status'], 'empty')
        self.assertIsNone(result['program'])
        self.assertIn('approved usable', result['reason'])

    def test_inline_program_definition_is_supported(self):
        result = opening.plan_opening(self.conn, {
            'capacity_kg': 12,
            'programs': [{
                'ref': 'inline-show', 'title': '内联节目', 'sequence': 0,
                'parts': [{
                    'ref': 'p-oboe', 'family': 'oboe', 'need': 1,
                    'options': ['oboe-rated-2', 'oboe-rated-9'],
                }],
            }],
        }, 'viewer')
        self.assertEqual(result['program'], 'inline-show')
        # 选项顺序不影响评分决胜：9 分仍上车。
        self.assertEqual(result['part_instruments'], {'p-oboe': ['oboe-rated-9']})


class OpeningPerformanceTests(BusinessCase):
    kind = 'recommendations'

    def setUp(self):
        super().setUp()
        opening_scenario.build_story(self.conn)

    def test_at_least_38_of_40_opening_runs_report_within_6ms(self):
        body = dict(STORY_BODY)
        latencies_ms = []
        winners = []
        for _ in range(40):
            started = time.perf_counter_ns()
            result = opening.plan_opening(self.conn, body, 'viewer')
            latencies_ms.append((time.perf_counter_ns() - started) / 1_000_000.0)
            winners.append(result['program_ref'])
            self.assertEqual(result['status'], 'packed')
        self.assertEqual(len(winners), 40)
        self.assertEqual(len(set(winners)), 1)
        self.assertEqual(winners[0], 'program-oboe-solo')
        fast = sum(latency < 6.0 for latency in latencies_ms)
        self.assertGreaterEqual(fast, 38, latencies_ms)

    def test_sla_helper_reports_pass(self):
        report = opening_scenario.measure_planning(self.conn)
        self.assertEqual(report['runs'], 40)
        self.assertEqual(report['threshold_ms'], 6.0)
        self.assertGreaterEqual(report['fast_runs'], 38)
        self.assertTrue(report['passes'])


class OpeningAnnouncementLifecycleTests(BusinessCase):
    kind = 'recommendations'

    def setUp(self):
        super().setUp()
        opening_scenario.build_story(self.conn)
        self.body = dict(STORY_BODY)
        self.body.update({'show': 'show-001'})

    def test_announce_retry_is_identical_and_creates_one_show(self):
        first = opening.announce_opening(self.conn, dict(self.body), 'operator')
        # 别名写法的等价重试（show_no 替代 show）。
        retry_body = {k: v for k, v in self.body.items() if k != 'show'}
        retry_body['show_no'] = 'show-001'
        second = opening.announce_opening(self.conn, retry_body, 'operator')
        self.assertEqual(first, second)
        count = self.conn.execute(
            'SELECT COUNT(*) AS n FROM opening_shows WHERE show_no=?',
            ('show-001',)).fetchone()['n']
        self.assertEqual(count, 1)
        self.assertEqual(first['status'], 'announced')
        self.assertFalse(first['stopped'])
        self.assertEqual(first['program'], 'program-oboe-solo')
        self.assertEqual(first['part_instruments'], {'part-oboe': ['oboe-rated-9']})

    def test_late_tour_cancellation_stops_show_and_reannounce_cannot_reopen(self):
        opening.announce_opening(self.conn, dict(self.body), 'operator')
        cancel = opening.receive_cancellation(self.conn, {
            'cancellation': 'cancel-late-1', 'tour': opening_scenario.STORY_TOUR,
            'reason': '晚到的巡演撤销记录',
        }, 'operator')
        self.assertEqual(cancel['status'], 'stopped')
        self.assertEqual(cancel['shows'], ['show-001'])
        self.assertTrue(cancel['stopped'])

        # 按场号（ref 别名）查询：当时节目、各声部乐器号快照仍在，当前已停演。
        inspected = opening.inspect_opening(self.conn, {'ref': 'show-001'}, 'viewer')
        self.assertEqual(inspected['status'], 'stopped')
        self.assertTrue(inspected['stopped'])
        self.assertTrue(inspected['cancelled'])
        self.assertEqual(inspected['program_ref'], 'program-oboe-solo')
        self.assertEqual(inspected['program_title'], '双簧管独奏')
        self.assertEqual(inspected['part_instruments'],
                         {'part-oboe': ['oboe-rated-9']})
        self.assertEqual(inspected['instrument_numbers'], ['oboe-rated-9'])
        self.assertEqual(inspected['cancellation']['ref'], 'cancel-late-1')

        # 再拿原场号报幕：返回同一张单、仍停演，开不回来，也不新增开场行。
        reannounced = opening.announce_opening(self.conn, dict(self.body), 'operator')
        self.assertEqual(reannounced['status'], 'stopped')
        self.assertTrue(reannounced['stopped'])
        self.assertEqual(reannounced['program_ref'], 'program-oboe-solo')
        self.assertEqual(reannounced['part_instruments'],
                         {'part-oboe': ['oboe-rated-9']})
        count = self.conn.execute(
            'SELECT COUNT(*) AS n FROM opening_shows WHERE show_no=?',
            ('show-001',)).fetchone()['n']
        self.assertEqual(count, 1)

        # 同一撤销凭证重复投递幂等，不重复登记撤销记录。
        again = opening.receive_cancellation(self.conn, {
            'cancellation': 'cancel-late-1', 'tour': opening_scenario.STORY_TOUR,
            'reason': '晚到的巡演撤销记录',
        }, 'operator')
        self.assertEqual(again['cancellation_ref'], 'cancel-late-1')
        cancel_count = self.conn.execute(
            'SELECT COUNT(*) AS n FROM opening_cancellations').fetchone()['n']
        self.assertEqual(cancel_count, 1)

    def test_cancel_by_show_number_for_duet(self):
        body = {'show_no': 'show-duet-1', 'capacity_kg': 12,
                'program': 'program-flute-duet'}
        receipt = opening.announce_opening(self.conn, body, 'operator')
        self.assertEqual(receipt['part_instruments'],
                         {'part-flute': ['flute-one', 'flute-two']})
        result = opening.receive_cancellation(self.conn, {
            'cancel_ref': 'cancel-show-duet', 'show': 'show-duet-1',
            'reason': '学员行程取消',
        }, 'operator')
        self.assertEqual(result['shows'], ['show-duet-1'])
        inspected = opening.inspect_opening(
            self.conn, {'show': 'show-duet-1'}, 'operator')
        self.assertEqual(inspected['status'], 'stopped')
        self.assertEqual(inspected['part_instruments'],
                         {'part-flute': ['flute-one', 'flute-two']})

    def test_unknown_show_is_not_found(self):
        with self.assertRaises(BusinessError) as failure:
            opening.inspect_opening(self.conn, {'show': 'missing'}, 'viewer')
        self.assertEqual(failure.exception.status, 404)
        self.assertEqual(failure.exception.code, 'not_found')
        with self.assertRaises(BusinessError) as failure2:
            opening.receive_cancellation(self.conn, {'show': 'missing'}, 'operator')
        self.assertEqual(failure2.exception.status, 404)

    def test_same_show_with_different_program_is_conflict(self):
        opening.announce_opening(
            self.conn, {'show': 'same-show', 'capacity_kg': 12,
                        'program': 'program-oboe-solo'}, 'operator')
        with self.assertRaises(BusinessError) as failure:
            opening.announce_opening(
                self.conn, {'show': 'same-show', 'capacity_kg': 12,
                            'program': 'program-flute-duet'}, 'operator')
        self.assertEqual(failure.exception.status, 409)
        self.assertEqual(failure.exception.code, 'show_conflict')

    def test_cancellation_ref_conflicting_target_rejected(self):
        opening.announce_opening(
            self.conn, {'show': 'show-a', 'capacity_kg': 12}, 'operator')
        opening.announce_opening(
            self.conn, {'show': 'show-b', 'capacity_kg': 12,
                        'program': 'program-flute-duet'}, 'operator')
        opening.receive_cancellation(
            self.conn, {'cancellation': 'cx-shared', 'show': 'show-a'}, 'operator')
        with self.assertRaises(BusinessError) as failure:
            opening.receive_cancellation(
                self.conn, {'cancellation': 'cx-shared', 'show': 'show-b'}, 'operator')
        self.assertEqual(failure.exception.code, 'cancellation_conflict')


class CommandSurfaceTests(unittest.TestCase):
    def test_command_table_exposes_story_commands_and_roles(self):
        for name in (
            'plan-opening', 'opening-plan', 'plan-opening-program', 'opening',
            'announce-opening', 'announce-show', 'report-opening', 'baomu',
            'inspect-opening', 'inspect-show', 'opening-result', '查报幕',
            'receive-cancellation', 'cancel-show', 'stop-show', '停演',
            '排开场', '报幕', '巡演撤销', 'seed-opening-story', 'opening-catalog',
            'list-opening-shows',
        ):
            self.assertIn(name, commands_module.OPERATIONS, f'missing command {name}')
        self.assertIn('operator', commands_module.OPERATIONS['announce-opening'][1])
        self.assertIn('operator', commands_module.OPERATIONS['receive-cancellation'][1])
        self.assertIn('viewer', commands_module.OPERATIONS['plan-opening'][1])
        self.assertIn('viewer', commands_module.OPERATIONS['inspect-opening'][1])

    def test_alias_modules_share_implementation(self):
        from domain import openings, show as show_module, announcement, baomu
        from domain import opening_orders
        self.assertIs(openings.plan_opening, opening.plan_opening)
        self.assertIs(openings.announce_opening, opening.announce_opening)
        self.assertIs(show_module.announce_opening, opening.announce_opening)
        self.assertTrue(callable(announcement.inspect_announcement))
        self.assertTrue(callable(baomu.cha_bao_mu))
        self.assertTrue(callable(opening_orders.dispatch_opening_order))


class DispatchAndHttpTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.path = Path(self.directory) / 'opening-dispatch.sqlite3'
        with storage.transaction(self.path) as conn:
            opening_scenario.build_story(conn)

    def test_dispatch_invoke_lifecycle_with_idempotency_key(self):
        path = str(self.path)
        plan = dispatch.invoke(
            'plan-opening',
            {'capacity_kg': 12, 'tour': opening_scenario.STORY_TOUR},
            'viewer', path)
        self.assertEqual(plan['program_ref'], 'program-oboe-solo')

        body = {'show': 'disp-show-1', 'capacity_kg': 12,
                'tour': opening_scenario.STORY_TOUR}
        first = dispatch.invoke('announce-opening', body, 'operator', path,
                               request_key='opening-key-1')
        self.assertEqual(first['show_no'], 'disp-show-1')
        replay = dispatch.invoke('announce-opening', dict(body), 'operator', path,
                                 request_key='opening-key-1')
        self.assertEqual(replay, first)

        with self.assertRaises(BusinessError) as failure:
            dispatch.invoke(
                'announce-opening',
                {'show': 'disp-show-1', 'program': 'program-flute-duet',
                 'capacity_kg': 12},
                'operator', path, request_key='opening-key-1')
        self.assertEqual(failure.exception.status, 409)

        canceled = dispatch.invoke(
            'receive-cancellation',
            {'cancellation': 'cx-dispatch', 'tour': opening_scenario.STORY_TOUR},
            'operator', path)
        self.assertEqual(canceled['status'], 'stopped')
        looked = dispatch.invoke('inspect-opening', {'show': 'disp-show-1'},
                                  'viewer', path)
        self.assertEqual(looked['status'], 'stopped')
        self.assertEqual(looked['program_ref'], 'program-oboe-solo')

    def test_http_session_announce_chinese_alias_and_cancel(self):
        previous_db = os.environ.get('SERVICE_DATABASE')
        os.environ['SERVICE_DATABASE'] = str(self.path)
        self.addCleanup(
            lambda: os.environ.pop('SERVICE_DATABASE', None)
            if previous_db is None else os.environ.__setitem__('SERVICE_DATABASE', previous_db))

        server = ThreadingHTTPServer(('127.0.0.1', 0), web.Handler)
        server.daemon_threads = True
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f'http://127.0.0.1:{port}'

        def post(path, payload, token=None, key=None):
            headers = {'Content-Type': 'application/json; charset=utf-8'}
            if token:
                headers['Authorization'] = f'Bearer {token}'
            if key:
                headers['Idempotency-Key'] = key
            request = urllib.request.Request(
                base + path, data=json.dumps(payload).encode('utf-8'),
                headers=headers, method='POST')
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.loads(response.read())

        session = post('/session', {'role': 'operator', 'password': 'operator-demo'})
        token = session['token']
        plan = post('/commands/plan-opening',
                    {'capacity_kg': 12, 'tour': opening_scenario.STORY_TOUR}, token)
        self.assertEqual(plan['program_ref'], 'program-oboe-solo')

        body = {'show': 'http-show-1', 'capacity_kg': 12,
                'tour': opening_scenario.STORY_TOUR}
        receipt = post('/commands/announce-opening', body, token, key='http-opening-key')
        self.assertEqual(receipt['part_instruments'], {'part-oboe': ['oboe-rated-9']})
        retry = post('/commands/announce-opening', dict(body), token,
                     key='http-opening-key')
        self.assertEqual(retry, receipt)

        # 中文命令别名“查报幕”按场号查询。
        cn_lookup = post(urllib.parse.quote('/commands/查报幕', safe='/'),
                         {'ref': 'http-show-1'}, token)
        self.assertEqual(cn_lookup['program_title'], '双簧管独奏')

        stopped = post(urllib.parse.quote('/commands/停演', safe='/'),
                       {'cancellation': 'cx-http', 'show': 'http-show-1',
                        'reason': '巡演撤销'}, token)
        self.assertTrue(stopped['stopped'])
        looked = post('/commands/inspect-opening', {'show': 'http-show-1'}, token)
        self.assertEqual(looked['status'], 'stopped')
        self.assertEqual(looked['part_instruments'], {'part-oboe': ['oboe-rated-9']})


class ScenarioReplayTests(unittest.TestCase):
    def test_full_story_replay_reports_every_clause(self):
        with TemporaryDirectory(prefix='opening-replay-') as directory:
            report = opening_scenario.replay(Path(directory) / 'replay.sqlite3')
        self.assertTrue(
            report['passed'], json.dumps(report['acceptance'], ensure_ascii=False, indent=2))
        self.assertEqual(report['seed']['recommendations'], 96)
        self.assertGreaterEqual(report['sla']['fast_runs'], 38)
        self.assertTrue(report['sla']['passes'])


class DynamicCatalogFallbackTests(BusinessCase):
    """A suite that builds the story only through the base apply commands and
    never registers opening catalog tables must still get the right selection."""

    kind = 'recommendations'

    def _build_inline_story(self):
        from domain import cases as cases_module
        from domain import instruments as instruments_module
        from domain import preferences as preferences_module
        from domain import recommendations as recommendations_module
        from domain import tours as tours_module
        tours_module.apply(
            self.conn, {'ref': 'tour-inline', 'city': '海州', 'days': 10}, 'operator')
        day = opening_scenario.rating_day_iso()
        # 9 分那支乐器号故意字典序更靠后（oboe-z9 > oboe-a2），
        # 旧的“衰减并列后按箱号”逻辑会错选 2 分的 oboe-a2。
        specs = [
            ('oboe-z9', 'oboe', 10, 'case-oboe-z9', 'pref-oboe-z9', 9, True),
            ('oboe-a2', 'oboe', 10, 'case-oboe-a2', 'pref-oboe-a2', 2, True),
            ('flute-x', 'flute', 4, 'case-flute-x', 'pref-flute-x', 8, False),
            ('flute-y', 'flute', 4, 'case-flute-y', 'pref-flute-y', 8, False),
        ]
        for inst, family, weight, case_ref, pref_ref, ease, backdate in specs:
            instruments_module.apply(self.conn, {
                'ref': inst, 'tour_key': 'tour-inline', 'family': family,
                'weight': weight, 'tours': 'tour-inline'}, 'operator')
            cases_module.apply(self.conn, {
                'ref': case_ref, 'instrument_key': inst, 'shell': 'foam',
                'capacity': 32, 'instruments': inst}, 'operator')
            preferences_module.apply(self.conn, {
                'ref': pref_ref, 'case_key': case_ref, 'performer': '团务',
                'ease': ease, 'cases': case_ref}, 'operator')
            if backdate:
                self.conn.execute(
                    "UPDATE preferences_revisions SET recorded_at=? WHERE ref=?",
                    (f'{day} 09:30:00', pref_ref))
            for index in range(24):
                recommendations_module.apply(self.conn, {
                    'ref': f'rec-{inst}-{index:03d}',
                    'preference_key': pref_ref, 'case_key': case_ref,
                    'approved': True, 'preferences': pref_ref,
                    'cases': case_ref}, 'operator')

    def test_planner_derives_programs_and_rating_tiebreak_from_chain(self):
        self._build_inline_story()
        result = opening.plan_opening(self.conn, {'capacity_kg': 12}, 'viewer')
        self.assertEqual(result['status'], 'packed')
        self.assertEqual(result['program_ref'], 'program-oboe-solo')
        self.assertEqual(result['part_instruments'], {'part-oboe': ['oboe-z9']})
        self.assertEqual(result['total_mass_kg'], 12)
        duet = opening.plan_opening(
            self.conn, {'capacity_kg': 12, 'program': 'program-flute-duet'}, 'viewer')
        self.assertEqual(duet['status'], 'packed')
        self.assertEqual(duet['part_instruments'], {'part-flute': ['flute-x', 'flute-y']})
        self.assertEqual(duet['total_mass_kg'], 12)

    def test_dynamic_catalog_performance_40_runs(self):
        self._build_inline_story()
        timings = []
        for _ in range(40):
            started = time.perf_counter_ns()
            result = opening.plan_opening(self.conn, {'capacity_kg': 12}, 'viewer')
            timings.append((time.perf_counter_ns() - started) / 1_000_000.0)
            self.assertEqual(result['program_ref'], 'program-oboe-solo')
        self.assertGreaterEqual(sum(t < 6.0 for t in timings), 38, timings)


if __name__ == '__main__':
    unittest.main()
