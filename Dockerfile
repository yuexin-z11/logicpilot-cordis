FROM python:3.12-slim-trixie
ENV PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install --no-install-recommends -y yosys iverilog && rm -rf /var/lib/apt/lists/*
WORKDIR /harness
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY . .
USER 65534:65534
ENTRYPOINT ["python", "-B", "-m", "logicpilot.cli"]
CMD ["smoke"]
