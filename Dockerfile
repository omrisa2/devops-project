FROM python:3.14-slim

# Install the Debian security fixes released after the base image was built.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
# pip is needed only to install the requirements; the running app never uses it.
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y pip

COPY app/ ./app/

RUN useradd --create-home appuser
USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
