FROM python:3.12.16-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.lock.txt ./
RUN python -m pip install --no-cache-dir --require-hashes -r requirements.lock.txt \
    && groupadd --gid 10001 nexusops \
    && useradd --uid 10001 --gid 10001 --create-home nexusops \
    && install -d -o nexusops -g nexusops /state
COPY . .
USER 10001:10001
