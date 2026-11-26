# OnboardingAgent in a container: same Python, same libraries, any OS.
# Build:  docker build -t onboarding-agent .
# Use:    docker run --rm -v "$PWD/data:/app/data" -v "$PWD/outputs:/app/outputs" onboarding-agent oa score baseline
#         docker run --rm -it --env-file .env -v "$PWD/data:/app/data" -v "$PWD/outputs:/app/outputs" \
#             -v "$PWD/recipes:/app/recipes" onboarding-agent oa onboard data/clients/client_08 --client acme
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_SYSTEM_PYTHON=1
RUN pip install --no-cache-dir uv==0.13.10 && apt-get update && apt-get install -y --no-install-recommends util-linux \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml uv.lock .python-version README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev
COPY config.yaml ./
COPY config ./config
COPY tests ./tests

# Run as a normal user, not root: AI-written code never runs with admin rights.
RUN useradd --create-home agent && chown -R agent /app
USER agent
ENV PATH="/app/.venv/bin:$PATH"
CMD ["oa", "--help"]
