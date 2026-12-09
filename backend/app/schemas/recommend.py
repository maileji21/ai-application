"""岗位推荐接口的请求/响应模型。"""

from pydantic import BaseModel, Field


class RecommendPick(BaseModel):
    """一条推荐结果。只描述岗位画像，不带 JD 原文。"""

    id: str = Field(description="岗位画像编号，对应 data/positions.json 里的 id")
    title: str = Field(description="岗位名称")
    industry: str = Field(default="", description="所属行业，如 半导体 / 制造业 / 互联网")
    direction: str = Field(default="", description="岗位方向，如 AI 应用 / 数据")
    score: int = Field(ge=0, le=100, description="适合度，模型给的 0-100 分")
    reason: str = Field(description="一句话推荐理由")
    gaps: list[str] = Field(default_factory=list, description="岗位要求但简历里没有的关键能力")
    skills: list[str] = Field(default_factory=list, description="这个岗位的通用能力要求")
    similarity: float | None = Field(default=None, description="向量相似度，1 最像")


class RecommendResponse(BaseModel):
    """岗位推荐结果。"""

    picks: list[RecommendPick] = Field(description="推荐的岗位，已按适合度降序")
    message: str | None = Field(default=None, description="附加说明，如岗位库为空")


class IndexResponse(BaseModel):
    """建索引的结果。"""

    count: int = Field(ge=0, description="库里的岗位条数")
    message: str = Field(description="说明")
