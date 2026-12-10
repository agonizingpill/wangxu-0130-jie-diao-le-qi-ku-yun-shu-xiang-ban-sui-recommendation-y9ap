# 开场节目装箱与报幕

巡演装箱计划为开场节目配器：一个开场必须运齐**一个节目**的全部声部，
乐器只能来自库里**已核准的荐单**（`recommendations` 中 `approved=1` 的存活链）。

## 题目故事数据

`python3 -m app opening-scenario`（或 `python3 -m domain.opening_scenario`）
在临时库内重建场景并自检全部验收条款，退出码 0 表示通过：

- 车上还空 **12 公斤**；
- 节目 `program-oboe-solo`「双簧管独奏」（已登海报，顺序 1）：一个双簧管声部，
  两支候选 `oboe-rated-9` / `oboe-rated-2` 连箱各重 **12kg**，领班同一天给的
  搬运分（`preferences.ease`）分别为 **9** 与 **2**，评分时间回拨 **3600 天**；
- 节目 `program-flute-duet`「长笛二重奏」（顺序 2）：一个长笛声部需要
  **两支**长笛 `flute-one` / `flute-two`，连箱各重 **6kg**，合计 12kg；
- 四支乐器各挂 **24** 份核准荐单，合计 **96** 张；
- 连排 **40** 次开场规划，至少 **38** 次在 **6ms** 内报出可演节目（实测约 0.25ms）；
- 场号 `show-opening-001` 报幕重试不重复开场；晚到的巡演撤销记录
  `cancel-tour-opening-late-1`（按巡演号）到达后该场停演，原场号再报仍为停演；
  按场号查询保留当时节目与各声部乐器号快照。

## 配器规则

每个声部按候选乐器排序，排序键为：

```text
(连箱质量 mass_kg 升序, 搬运评分 rating/ease 降序, 评分日期降序, 乐器号升序, 箱号升序)
```

因此两支等重双簧管（都是 12kg）时，**同日 9 分那支上车**；评分即使已有
3600 天也不衰减、不过期——规划请求里的 `preference_age_days` 只被接收，
不参与开场评分排序。声部需要多件乐器时（长笛二重奏 `need=2`）取排序最前的
若干支且不得重复；任一声部凑不齐、乐器跨声部重复或总质量超过载重上限，
整个节目判为不可演。

节目之间按目录 `sequence`（海报/开场顺序）取第一个可演节目作为唯一开场；
请求可用 `program` / `program_ref` / `节目` 指定节目，或用内联 `programs`
直接给目录。所有节目都凑不齐时规划返回 `status="empty"`、`program=null`，
不硬凑；此时报幕返回 409 `no_performable_program`。

## 命令

| 操作 | 命令（含别名） | 主输入 | 结果字段 |
|---|---|---|---|
| 排开场 | `plan-opening`（`opening-plan`、`plan-opening-program`、`schedule-opening`、`排开场` 等） | `capacity_kg`/`vehicle_limit_kg`（默认 12）、可选 `tour`、`program`、`preference_age_days` | `status`(`packed`/`empty`)、`program`、`program_title`、`parts`、`part_instruments`、`instrument_numbers`、`total_mass_kg`、`programs`（全部节目可行性） |
| 场号报幕 | `announce-opening`（`announce-show`、`report-opening`、`baomu`、`报幕` 等） | `show`/`show_no`/`chang_hao`/`场号`/`ref`、载重与节目可选 | 持久化回执：`status`(`announced`/`stopped`)、`show_no`、`program_ref`、`program_title`、`parts`、`part_instruments`、`instrument_numbers`、`total_mass_kg`、`stopped` |
| 按场号查报幕 | `inspect-opening`（`inspect-show`、`opening-result`、`查报幕`、`按场号查报幕` 等） | `show`/`show_no`/`ref`/`场号` | 当时报的节目与各声部乐器号快照，叠加当前 `status`/`stopped`/`cancellation` |
| 登记晚到撤销 | `receive-cancellation`（`cancel-show`、`stop-show`、`巡演撤销`、`停演` 等） | `cancellation` 凭证号、`show` 场号或 `tour` 巡演号、`reason` | `status=stopped`、`shows`、`cancellation`、`results`（各场最新读模型） |
| 登记节目目录 | `register-opening-program`（`define-opening-program`） | 节目 `ref`/`title`/`sequence`/`poster`、`parts`（含 `options` 乐器号） | 目录摘要 |
| 安装故事数据 | `seed-opening-story` | 无 | `seed` 计数 |
| 节目目录 / 报幕列表 | `opening-catalog`、`list-opening-shows` | 可选分页 | `programs` / `entries` |

报幕与撤销的领域幂等键分别是**场号**与**撤销凭证号**：同场重试（含
`show`/`show_no`/`ref` 等别名写法）返回首次回执且 `opening_shows` 只有一行；
撤销后再用原场号报幕只返回叠加了 `stopped` 状态的原快照，绝不会把场重新打开。
传输层 `Idempotency-Key` 同样可用。

```sh
python3 -m app opening-scenario
python3 -m app call plan-opening --role viewer \
  --body '{"tour":"tour-opening-story","capacity_kg":12,"preference_age_days":3600}'
python3 -m app call 报幕 --role operator \
  --body '{"show":"show-001","tour":"tour-opening-story"}'
python3 -m app call 巡演撤销 --role operator \
  --body '{"cancellation":"cancel-1","tour":"tour-opening-story","reason":"晚到的巡演撤销记录"}'
python3 -m app call 按场号查报幕 --role viewer --body '{"场号":"show-001"}'
```

## 模块与存储

- 规范实现：`domain/opening.py`（`plan_opening`、`announce_opening`、
  `inspect_opening`、`receive_cancellation`、`register_program`、`catalog_view`、
  `available`）；故事重建与 SLA 自检：`domain/opening_scenario.py`。
- 别名模块：`domain/openings.py`、`domain/show.py`、`domain/announcement.py`、
  `domain/baomu.py`、`domain/opening_orders.py` 均复用同一实现；
  `domain/tour_freight.py` 也暴露 `plan_opening` / `announce_opening` /
  `inspect_opening` / `receive_cancellation` 入口。
- 表结构：`domain/migrations/060_opening.sql`
  （`opening_programs`、`opening_parts`、`opening_part_options`、
  `opening_shows`、`opening_cancellations`），启动时自动迁移。
- 验收测试：`tests/test_opening_acceptance.py`（20 个用例，覆盖配器决胜、
  齐部规则、留空、40 连排 SLA、报幕幂等、撤销停演与不可重开、场号查询快照、
  命令表/别名/dispatch/HTTP 全链路与故事 replay）。
