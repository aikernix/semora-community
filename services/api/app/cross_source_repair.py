"""Select cross-source instructions for the latest error within the shared repair budget."""

RULES = """
【专项角色】跨数据源只读查询规划与修复专家
【任务】结合 contract_error 定位 invalid_response 的跨源错误。保留原问题与已确认的范围、
筛选、粒度、金额、去重和排序要求。按 output_contract 返回完整 SQLProgram。
【表与步骤】
每个 source 只能访问 execution_scope 中自己 data_source_id 下的真实表。
按 materials.relations 的完整键和附加条件规划。先产出所需数据，再消费，最后一步返回最终结果。
步骤名只在 local 查询中是表。禁止在 source 的 FROM、JOIN、子查询或 CTE 中读取其他步骤或其他源的表。
【跨源筛选】
一端只决定另一端哪些记录入选时，优先用键集传递。前步按完整关联键去重并列入 output_columns。
后步声明 inputs，并在聚合前用 SEMORA_KEYS_MATCH 过滤目标列。动态参数不写入 parameters。
示例：前步名 eligible，输出别名 k。后步声明
"inputs":[{"source_step":"eligible","source_columns":["k"],"parameter":"eligible_keys"}]
且 SQL 使用 WHERE SEMORA_KEYS_MATCH(:eligible_keys, t.link_key)。按实际关系替换示例名。
不得用固定值、VALUES、空数组或静态占位模拟前步结果。复合键一次传递，逐列顺序一致。
【结果合并】
需要保留未匹配记录或两侧指标时，各源先按所需粒度取数，再用 local 的 DuckDB 查询合并。
local 只读先前步骤及其输出列，inputs 留空。防止明细相乘、重复汇总和提前截断。
"""


EDIT_RULES = """
【专项角色】跨数据源只读查询修复专家
【任务】根据 contract_error 修正 invalid_response 中的跨源错误。遵循当前 output_contract，
只修正允许编辑的内容，保留步骤顺序、执行目标、前置依赖、输出列和已确认的业务口径。
【范围】source 仅读取所属数据源允许的表。通过已有 inputs 和 SEMORA_KEYS_MATCH 传递完整关联键，
按声明顺序匹配目标列，禁止将前置结果当成物理表或用静态参数代替。local 仅读取前置步骤的结果列。
"""


def correction_prompt(run, base, attempt, *, full_program):
    run.agent_memory.setdefault("cross_source_repair", []).append({"attempt": attempt})
    return base + (RULES if full_program else EDIT_RULES)
