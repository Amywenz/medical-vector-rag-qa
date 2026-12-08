# 方案 B 运行镜像：只装运行期依赖，不含语料 / 模型权重 / 密钥。
# backup 容器复用同一镜像（不同 command），所以 git 与 openssh-client 必须装。
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Asia/Shanghai

RUN apt-get update && apt-get install -y --no-install-recommends \
        git openssh-client ca-certificates curl tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先装依赖再拷代码：改业务代码不会让依赖层缓存失效
COPY requirements.txt ./
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY . .

# 非 root 运行；数据目录提前建好并授权（compose 会把宿主 ./data 挂到这里）
RUN useradd --create-home --uid 10001 medqa \
    && mkdir -p /app/data /app/logs /app/backups /app/backup_repo /app/evidence \
    && chown -R medqa:medqa /app
USER medqa

EXPOSE 8000

CMD ["uvicorn", "GUI:app", "--host", "0.0.0.0", "--port", "8000"]
