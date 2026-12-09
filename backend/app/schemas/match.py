"""匹配接口的请求和响应模型。

对外只给「档位 + 三档决策」，不只甩一个百分数：模型打分本身有十来分的抖动，
摆到个位是假精确。

hits/gaps 里的 text 都是原文摘录，命中摘简历、缺口摘 JD，
跟评测脚本核对 evidence 用的是同一套规则。
"""

from typing import Literal

from pydantic import BaseModel, Field

Band = Literal["0-39", "40-64", "65-84", "85-100"]
Decision = Literal["推荐投递", "可以试试", "不建议"]


class RequirementItem(BaseModel):
    """一条录用条件的判定结果。"""

    no: int = Field(description="该条录用条件在 JD 中的序号")
    text: str = Field(description="原文摘录：命中为简历依据，缺口为岗位要求")
    verified: bool = Field(
        default=True,
        description="该摘录是否能在对应原文中定位到；false 表示模型可能转述或编造",
    )


class MatchMeta(BaseModel):
    """调用元信息，便于前端展示耗时与排查问题。"""

    model: str = Field(description="实际使用的模型名")
    elapsed_ms: int = Field(description="服务端总耗时，毫秒")
    unverified_count: int = Field(
        default=0, description="无法在原文中定位的依据条数，用于提示结果可信度"
    )
    cached: bool = Field(default=False, description="这份结果是缓存里拿的，没有重新调模型")


class MatchResponse(BaseModel):
    """匹配结果。"""

    score: int = Field(ge=0, le=100, description="百分制匹配分")
    band: Band = Field(description="分数档位")
    decision: Decision = Field(description="三档决策，给用户看的结论")
    direction_ok: bool = Field(description="岗位方向是否与候选人一致")
    summary: str = Field(description="一句话总结")
    hits: list[RequirementItem] = Field(description="已满足的条件")
    gaps: list[RequirementItem] = Field(description="未满足的条件")
    meta: MatchMeta


class ErrorResponse(BaseModel):
    """统一错误结构，前端只读 detail。"""

    detail: str
