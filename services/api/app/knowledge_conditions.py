"""Bounded, condition-aware Wiki retrieval for both query and research."""
import re
from dataclasses import dataclass

from pydantic import BaseModel, Field

RULE_PROMPT = """【角色】问数业务口径检索规划师。
【任务】根据 request 和 confirmed_answers，只提取需要查阅资料才能确定的业务定义、指标公式、统计范围、纳入排除规则或时间口径。已明确的口径不重复检索。
【边界】普通筛选的字段名、具体取值、名称、简称、代码、枚举对照不检索，后续系统按实际字段查字典。不要把普通条件改写为“某某定义”来搜索。仅计数、求和、去重、指定日期或范围不构成待查口径。若概念本身需要业务规则才能判断，仍须保留，不能当普通取值跳过。
【拆解】topic 保留完整业务概念，不写问句。keywords 给出可组合定位该概念的 2~3 个独立核心词，中文优先 2~6 字，保留有意义的英文或缩写。若原文有简称，keywords 优先用其规范全称加其他独立核心词，topic 可保留原话。不要把同一词的不同表达当作两个独立核心词。不拆单字，不把同一词重复拆成包含关系，避免泛词。synonyms 最多两个等义短语，可变换语序或用公认别名，不得改变时间、对象和计算范围；没有可靠同义表达就留空。
【示例】按指定颜色和地点筛选后统计去重数量 → {"rules":[]}
东区设备的故障停机时长怎么算 → {"rules":[{"topic":"故障停机时长","keywords":["故障","停机","时长"],"synonyms":["故障停机时间"]}]}
【输出】只返回 JSON，rules 最多五项，不猜测结论。没有待查规则时返回 {"rules":[]}。"""


class RuleTerms(BaseModel):
    topic: str
    keywords: list[str] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)


class RuleSelection(BaseModel):
    rules: list[RuleTerms | str] = Field(default_factory=list, max_length=5)


KEYWORD_PROMPT = """【角色】业务知识检索规划师
【任务】按需求和用户确认口径拆出独立的知识条件，优先保留不同维度、取值和统计规则。
【拆解】每个条件用 topic 指定最短且有区分度的字段、维度或业务概念，用 value 保留用户明确给出的枚举值、短语或代码。相同取值涉及多个维度时逐维度列出。不同取值分别列出。
【检索】topic 和 value 要能分别在资料中检索。alt 是 topic 的短同义词或原文中的字段名。避免拼接长句。缺少维度时直接用具体概念作 topic，value 留空。禁止猜测编码、字段名和阈值，不把编码、字段、含义等泛词作为独立条件。
【规则】页面按字面匹配。topic 优先使用 2 至 4 字的维度名，alt 优先使用原文中更短的核心词，不翻译英文。取值须逐字出现在用户输入中。问是否计入、怎么统计时只抽相关概念和规则关键词，不猜测结论。字段、编码、如何计算等问法不单独检索。
【示例】
线上下单和线上退款各用什么字段和编码 → [{"topic":"下单渠道","value":"线上","alt":"下单"},{"topic":"退款渠道","value":"线上","alt":"退款"}]
设备处于运行中且为高危，状态和风险等级分别是什么代码 → [{"topic":"设备状态","value":"运行中","alt":"状态"},{"topic":"风险等级","value":"高危","alt":"风险"}]
本月交付如何计算，取消订单算吗 → [{"topic":"交付","value":"","alt":"本月"},{"topic":"取消","value":"","alt":"取消订单"}]
同一商户有多条记录怎么办 → [{"topic":"去重","value":"","alt":"多条记录"}]
【输出】返回 JSON 对象，conditions 最多 5 项，每项对应一个独立条件。"""


class Condition(BaseModel):
    topic: str = Field(max_length=64)
    value: str = Field(default="", max_length=64)
    alt: str = Field(default="", max_length=64)


class KnowledgeSelection(BaseModel):

    conditions: list[Condition] = Field(default_factory=list, max_length=5)


GENERIC = {"代码", "编码", "字段", "含义", "定义", "取值", "码值", "字段定义", "编码规范",
           "对应关系", "代码表", "码表", "字典", "信息", "类型", "数据", "规则", "统计"}


def specific(text):
    return text.strip() if text.strip() not in GENERIC else ""


def contains(text, term):
    if not term:
        return False
    # A literal code must not match the suffix of another code or identifier.
    if re.fullmatch(r"[a-zA-Z0-9_-]+", term):
        return bool(re.search(r"(?<![a-zA-Z0-9_])" + re.escape(term) + r"(?![a-zA-Z0-9_])", text, re.I))
    return term.casefold() in text.casefold()


@dataclass(frozen=True)
class Need:
    topic: str
    value: str = ""
    alt: str = ""

    @property
    def terms(self):
        return tuple(dict.fromkeys(filter(None, (self.topic, self.value, self.alt))))

    def score(self, title, text):
        subjects = (self.topic, self.alt)
        titled = any(contains(title, t) for t in subjects)
        found = titled or any(contains(text, t) for t in subjects)
        value = contains(text, self.value) or contains(title, self.value)
        return 8 * (found and (not self.value or value)) + 4 * titled + 2 * value + found

    def covered(self, title, text):
        if not text.strip() or self.score(title, text) < 8:
            return False
        if not self.value:
            return True
        # A value in an unrelated column or section is not a matching pair.
        headings = {}
        header = ""
        previous = ""
        for line in text.splitlines():
            heading = re.match(r"^(#{1,6})\s", line)
            if heading:
                depth = len(heading[1])
                headings = {i: h for i, h in headings.items() if i < depth}
                headings[depth] = line
            if "|" not in line:
                header = ""
            elif re.fullmatch(r"[|:\s-]+", line) and "-" in line:
                header = previous
            previous = line
            if contains(line, self.value):
                context = " ".join([title, *headings.values(), header, line])
                if any(contains(context, t) for t in (self.topic, self.alt)):
                    return True
        return False


def needs_for(selection, original):
    needs = []
    for item in selection.conditions:
        topic, value, alt = map(specific, (item.topic, item.value, item.alt))
        if alt.isascii() and alt.casefold() not in original.casefold():
            alt = ""
        if value and not contains(original, value):
            value = ""
        topic = re.sub(r"(?<=.)(?:字段|代码|编码|含义|计算)$", "", topic)
        if not value and len(alt) < len(topic) and alt not in original:
            alt = ""
        if not topic:
            topic, value = value, ""
        if topic:
            needs.append(Need(topic, value, alt))
    return list(dict.fromkeys(needs))


def schedule(needs, candidates, seen, limit):
    """Give each condition a first choice before filling spare slots."""
    rankings = []
    for need in needs:
        ranked = []
        for key, info in candidates.items():
            if key in seen or not set(need.terms).intersection(info["terms"]):
                continue
            names = "\n".join([info["title"], *info.get("names", [])])
            score = need.score(names, info["preview"])
            ranked.append((-score, -len(set(need.terms).intersection(info["terms"])), info["rank"], key))
        rankings.append(sorted(ranked))
    chosen = []
    for ranking in rankings:
        if ranking and ranking[0][-1] not in chosen:
            chosen.append(ranking[0][-1])
    for *_, key in sorted(item for ranking in rankings for item in ranking):
        if key not in chosen:
            chosen.append(key)
    return chosen[:limit]
