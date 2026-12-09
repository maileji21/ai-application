"""模型选择相关的请求 / 响应模型。"""

from pydantic import BaseModel, Field


class LLMTestRequest(BaseModel):
    """测试连接请求。"""

    provider: str = Field(min_length=1, description="模型来源，如 zhipu / deepseek")
    model: str = Field(default="", description="模型名；custom 来源必填")
    api_key: str = Field(min_length=1, description="用户自己的 API Key")
    base_url: str = Field(default="", description="接口地址，custom 来源必填")


class LLMTestResponse(BaseModel):
    """测试连接结果。"""

    ok: bool = Field(description="是否连通")
    message: str = Field(description="失败原因，已做 key 打码")
    reply: str | None = Field(default=None, description="模型回的一句短文本")


class LLMModelsRequest(BaseModel):
    """拉取模型列表请求。

    不需要传 model，这次本来就是去问「有哪些模型」。
    """

    provider: str = Field(min_length=1, description="模型来源")
    api_key: str = Field(default="", description="用户自己的 API Key；平台默认来源可以不填")
    base_url: str = Field(default="", description="接口地址，custom 来源必填")


class LLMModelsResponse(BaseModel):
    """拉取模型列表结果。"""

    ok: bool = Field(description="是否拉到")
    models: list[str] = Field(default_factory=list, description="平台返回的模型名，已排序")
    message: str = Field(description="给人看的一句话")
