FROM python:3.12-slim

WORKDIR /app

# 套用 Debian 安全性修補以通過釋出映像檔漏洞掃描
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

# Associate the public GHCR package with its source for permission provenance.
LABEL org.opencontainers.image.source="https://github.com/tommylin15/life_assistant"

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Cloud Run must begin listening promptly. Schema migrations stay versioned
# and CI-validated, while the FastAPI startup safety net creates additive
# tables until migrations are moved to a dedicated VPC-capable runner/job.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
