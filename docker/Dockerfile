# CFergo MCP 容器镜像
#
# 构建（在仓库根目录执行）：
#   docker build -f docker/Dockerfile -t cfergo-mcp:latest .
#
# 国内网络可替换基础镜像：
#   docker build -f docker/Dockerfile --build-arg PYTHON_IMAGE=docker.1ms.run/library/python:3.12-slim -t cfergo-mcp:latest .
#
# 运行时端口：
#   8000  MCP streamable-http 接口（/mcp），默认开启 Bearer 鉴权
#   8080  Web 管理后台（密码登录，首次启动密码打印在容器日志中）

ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}

# 可覆盖 PyPI 镜像源（国内构建可传 --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple）
ARG PIP_INDEX_URL=https://pypi.org/simple

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL} \
    XDG_CONFIG_HOME=/data \
    CFERGO_DATA_DIR=/data \
    CFERGO_MCP_HOST=0.0.0.0 \
    CFERGO_MCP_PORT=8000 \
    CFERGO_UI_HOST=0.0.0.0 \
    CFERGO_UI_PORT=8080 \
    CFERGO_UI_USER=admin

WORKDIR /app

# 先装依赖，利用构建缓存
COPY docker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --timeout 120 --retries 5 -r /tmp/requirements.txt

# 应用代码（.dockerignore 已排除构建产物与大体积数据）
COPY . /app

# 配置文件与持久化数据目录
RUN mkdir -p /data

EXPOSE 8000 8080
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import urllib.request,sys; r=urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4); sys.exit(0 if r.status==200 else 1)" || exit 1

# 启动器：打印初始密码 → 拉起 MCP HTTP 服务 → 启动 Web 管理后台
CMD ["python", "docker/webui/server.py"]
