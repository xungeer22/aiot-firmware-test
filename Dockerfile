FROM python:3.11-slim

WORKDIR /app

# 安装系统依赖
RUN apt-get update && apt-get install -y \
    gcc \
    libbluetooth-dev \
    network-manager \
    iputils-ping \
    && rm -rf /var/lib/apt/lists/*

# 安装 Python 依赖
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 复制测试代码
COPY . .

# 创建报告目录
RUN mkdir -p reports/allure-results reports/logs

# 默认运行测试
CMD ["pytest", "-v", "--alluredir=reports/allure-results"]
