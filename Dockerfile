# ig-audit на Fly.io: веб-сервис server.py + конвейер audit.py.
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Данные проверок живут на томе Fly (/data), код ждёт их в /app/data.
RUN rm -rf /app/data && ln -s /data /app/data
ENV PORT=8080 PYTHONUNBUFFERED=1
CMD ["python", "server.py"]
