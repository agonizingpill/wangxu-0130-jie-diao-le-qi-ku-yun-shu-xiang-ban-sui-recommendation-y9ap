# 业务操作路径

巡演乐器防震运输箱组合 → 满足乐手装卸偏好与车辆载重的装箱建议

| 接续来源 | 操作 | 可核验结果 |
|---|---|---|
| 上游登记 | `tour` | `{"rank": 1, "score": 83}` |
| tours | `instrument` | `{"rank": 1, "score": 82}` |
| instruments | `case` | `{"rank": 1, "score": 100}` |
| cases | `preference` | `{"rank": 1, "score": 94}` |
| preferences、cases | `recommendation` | `{"rank": 1, "score": 100}` |

先执行 `python3 -m app demo`。示例会在临时数据库内重放当前结果、传入脏输入、撤回源记录、重新读取下游结果。`fixtures/desk.json` 可作为真实输入格式示例。


## 装运事故

`report-case-damage` 接收箱体 `case`、事件凭证 `incident` 和 `reason`。同凭证重试可安全获得原有状态，原因或箱体更改需使用新凭证。

## 开场节目装箱与报幕

`plan-opening` 排开场：节目由声部组成，每个声部用库内 `approved=1` 的核准荐单链配乐器；候选排序为 `(连箱质量, -搬运评分 ease, 评分日期, 乐器号)`，所以同一声部两支等重乐器（双簧管各 12kg，评分 9/2 且同为 3600 天前）由 9 分那支上车，旧评分不衰减。长笛二重奏的长笛声部需要两支连箱各 6kg 的长笛齐运；节目总质量超过 `capacity_kg`（默认/故事值 12）或任一声部凑不齐则该节目不可演。多个节目可演时按 `sequence`（已登海报的独奏为 1）只定一个；全部不可演时结果为 `status=empty`。

`announce-opening` 以 `show`/`show_no`/`chang_hao`/`场号` 为领域幂等键报幕，持久化当时节目与各声部乐器号快照；同场重试返回同一回执、`opening_shows` 不新增行。`receive-cancellation` 接收晚到的巡演撤销记录（按 `cancellation` 凭证去重，可按 `show` 或 `tour` 定位），把场次置为 `stopped`；此后用原场号再报幕只返回叠加停演状态的原快照，不能重开。`inspect-opening` 按场号查询，返回当时报的节目、各声部乐器号和现在是否停演。完整故事与 SLA（4 乐器 × 24 荐单、40 连排至少 38 次 <6ms）见 [docs/opening.md](opening.md) 与 `python3 -m app opening-scenario`。
