ARG BASE_IMAGE=<approved-container-registry>/python:3.12-slim
FROM ${BASE_IMAGE}

ARG PIP_INDEX_URL=<approved-python-index-url>
ENV PIP_INDEX_URL=${PIP_INDEX_URL} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv/podium
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY data ./data

RUN useradd --system --uid 10001 --no-create-home podium && chown -R podium /srv/podium
USER podium

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
