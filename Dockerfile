FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY insights.py serve_client.py ./
COPY variables/__init__.py variables/defaults.json ./variables/
COPY ClientSite/ ./ClientSite/
USER 10001:10001
CMD ["python", "insights.py"]
