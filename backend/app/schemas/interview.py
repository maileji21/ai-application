"""面试相关接口的请求和响应模型。"""

from typing import Literal

from pydantic import BaseModel, Field

InterviewAction = Literal["followup", "next", "finish"]
InterviewPhase = Literal["asking", "done"]

class InterviewProgress(BaseModel):
    """面试进度：当前第几题、一共几题。"""

    current: int = Field(ge=1, description="当前第几题")
    total: int = Field(ge=1, description="计划总题数")


class InterviewStartResponse(BaseModel):
    """面试开始响应。"""

    session_id: str = Field(description="本场面试的编号")
    reply: str = Field(description="面试官的第一句话")
    progress: InterviewProgress = Field(description="面试进度 | 当前第几题、一共几题")
    phase: InterviewPhase = Field(default="asking",description="面试阶段 | 面试中、面试结束")


class InterviewReplyRequest(BaseModel):
    """面试回复请求。

    模型配置是可选的。库里存了这场面试但没存 key，所以服务重启后接着答题时，
    前端把 localStorage 里的配置再带一次就行，不带就用服务端默认模型。
    """

    session_id: str = Field(min_length=1, description="本场面试的编号")
    answer: str = Field(min_length=1, description="用户的回答", max_length=2000)
    provider: str | None = Field(default=None, description="模型来源，不填沿用会话里的")
    model: str | None = Field(default=None, description="模型名")
    api_key: str | None = Field(default=None, description="用户自己的 API Key")
    base_url: str | None = Field(default=None, description="接口地址，custom 来源必填")


class QuestionReview(BaseModel):
    """面试问题回顾。"""

    no: int = Field(ge=1, description="问题序号")
    question: str = Field(description="问题内容")
    answer: str = Field(description="用户回答")
    score: int = Field(ge=0, le=10, description="对用户本题回答的分数")
    comment: str = Field(description="对用户本题回答的一句点评")
    kind : Literal["main", "followup"] = "main"


class ASRResponse(BaseModel):
    """录音转文字的结果。"""

    text: str = Field(description="识别出的文本")


class CoveragePoint(BaseModel):
    """一个考察点的覆盖情况。"""

    point: str = Field(description="考察点内容")
    no: int | None = Field(default=None, description="被哪一题问到；没考到时为 null")


class InterviewReport(BaseModel):
    """面试报告。"""

    overall_score: int = Field(ge=0, le=100, description="百分制总分")
    summary: str = Field(description="面试总结")
    highlights: list[str] = Field(description="面试高亮")
    improvements: list[str] = Field(description="面试改进点")
    questions: list[QuestionReview] = Field(description="面试问题")
    coverage: list[CoveragePoint] = Field(
        default_factory=list, description="考察点覆盖情况；老报告没有这项时为空"
    )


class InterviewReplyResponse(BaseModel):
    """面试回复响应。"""

    reply: str = Field(description="面试官的回复")
    answer_score: int = Field(ge=0, le=10, description="对用户本轮回答的分数")
    comment: str = Field(description="对用户本轮回答的一句点评")
    progress: InterviewProgress = Field(description="面试进度 | 当前第几题、一共几题")
    phase: InterviewPhase = Field(default="asking",description="面试阶段 | 面试中、面试结束")
    action: InterviewAction = "next"


class InterviewHistoryItem(BaseModel):
    """历史面试列表的一项（摘要，不含 JD 全文）。"""

    session_id: str = Field(description="面试会话编号")
    jd_preview: str = Field(description="JD 摘要，前 40 字")
    answered: int = Field(ge=0, description="已答题数")
    total: int = Field(ge=1, description="计划总题数")
    phase: InterviewPhase = Field(description="面试阶段")
    overall_score: int | None = Field(default=None, description="总分，未生成报告时为 null")
    model: str = Field(description="这场用的模型")
    created_at: str = Field(description="创建时间")
    updated_at: str = Field(description="最后更新时间")


class InterviewDetail(BaseModel):
    """一场面试的完整状态，用于刷新页面后恢复答题。

    不含 llm_cfg：API Key 从来没落过库。
    """

    session_id: str = Field(description="面试会话编号")
    jd_text: str = Field(description="职位描述原文")
    resume_text: str = Field(description="简历原文")
    total: int = Field(ge=1, description="计划总题数")
    current: int = Field(ge=1, description="当前第几题")
    asked: list[QuestionReview] = Field(description="已问过的问答记录")
    phase: InterviewPhase = Field(description="面试阶段")
    current_question: str = Field(description="当前待回答的问题")
    current_kind: Literal["main", "followup"] = "main"