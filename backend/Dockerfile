# 依赖和代码分层拷贝：先把依赖装好（这层能缓存），再拷代码。
# 改代码不会触发重新装依赖，重建镜像通常几秒。
#
# 基础镜像做成参数：国内直连 Docker Hub 常常解析失败，
# 构建时用 --build-arg PYTHON_IMAGE=加速源/... 换掉即可。
ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}

# uv 用 pip 装，不从 ghcr 拉官方镜像：
# 国内 ghcr 经常能查到 tag、下载 layer 时却被重定向到解析不了的域名，白等一场。
# pip 走 PyPI，国内可直连。
RUN pip install --no-cache-dir uv

WORKDIR /app

# 只拷依赖清单：这一层只要 pyproject.toml / uv.lock 不变就一直命中缓存
COPY pyproject.toml uv.lock ./
# --frozen 严格按 lock 装，保证镜像里的版本和本地一致
# --no-dev 不要 pytest / ruff；--no-install-project 此时 app 还没拷进来
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY run_server.py ./
# 岗位画像要打进镜像，否则不挂卷时推荐功能起不来；
# 会话库、向量索引被 .dockerignore 排除了，不会带进镜像
COPY data/positions.json ./data/positions.json

# 用虚拟环境里的解释器，不依赖 PATH 猜测
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# 容器里不能只听 127.0.0.1，否则宿主机访问不到
EXPOSE 8000

# 直接起 uvicorn，不走 run_server.py：那个脚本会检测端口、开浏览器，在容器里没意义
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
