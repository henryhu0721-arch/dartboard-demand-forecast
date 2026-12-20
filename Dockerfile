FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY scripts ./scripts
# a synthetic sample is baked in so the container can run with no inputs
RUN python scripts/make_sample_data.py /app/data/sample

ENV PYTHONPATH=/app/src DATA_DIR=/app/data/sample OUT_DIR=/tmp/out
RUN useradd --create-home runner
USER runner
# `docker run -p 8000:8000 dartboard-forecast serve` starts the scenario API instead of the batch job
EXPOSE 8000

ENTRYPOINT ["python", "-m", "dartboard.cli"]
CMD ["run"]
