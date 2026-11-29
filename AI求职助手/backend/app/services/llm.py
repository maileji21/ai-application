import json
from app.config import LLM_API_KEY, LLM_MODEL
from zai import ZhipuAiClient


def structured_chat(task: str, content: str, json_example: str) -> dict:
    prompt = f"""
                 任务：{task}
                 只返回一个 JSON 对象，不要解释、不要代码块、不要 markdown。
                 JSON 结构：{json_example}
                 输入内容：{content}
              """
    client = ZhipuAiClient(api_key=LLM_API_KEY)
    response = client.chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "user", "content": prompt}
        ],
        response_format = {"type": "json_object"}
    )
    text = response.choices[0].message.content or ""
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        fix = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": text},
                {"role": "user",
                 "content": f"上面的输出不是合法JSON，解析错误：{e.msg}，出错位置在第 {e.pos} 个字符附近。只返回修正后的完整JSON，不要任何解释。"},
            ],
            response_format={"type": "json_object"},
        )
        fixed = fix.choices[0].message.content or ""
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            return {"raw": fixed}


if __name__ == "__main__":
    result = structured_chat(task="从简历文本中提取关键信息",
                             json_example='''{"name":"字符串","skills":["字符串",...]}''',
                             content="我叫张三，我学过python，C语言，Java")
    print(result)