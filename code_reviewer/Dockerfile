## Python builder — installs CLI tools and python deps, then discarded
FROM dhi.io/python:3.14-alpine-dev AS builder

RUN apk add --no-cache curl ca-certificates git && \
    mkdir -p /usr/local/bin

# GitHub CLI
ARG GH_VERSION=2.71.0
RUN ARCH=$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/') && \
    mkdir -p /tmp/gh-extract && \
    curl -fsSL "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_${ARCH}.tar.gz" \
    | tar -xz -C /tmp/gh-extract && \
    find /tmp/gh-extract -name gh -type f -exec mv {} /usr/local/bin/gh \; && \
    rm -rf /tmp/gh-extract

# Gitleaks (secret scanner)
ARG GITLEAKS_VERSION=8.30.0
RUN ARCH=$(uname -m | sed 's/x86_64/x64/;s/aarch64/arm64/') && \
    curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_${ARCH}.tar.gz" \
    | tar -xz -C /usr/local/bin gitleaks

# GitLab CLI
ARG GLAB_VERSION=1.88.0
RUN ARCH=$(uname -m | sed 's/x86_64/amd64/;s/aarch64/arm64/') && \
    mkdir -p /tmp/glab-extract && \
    curl -fsSL "https://gitlab.com/api/v4/projects/gitlab-org%2Fcli/packages/generic/glab/${GLAB_VERSION}/glab_${GLAB_VERSION}_linux_${ARCH}.tar.gz" \
    | tar -xz -C /tmp/glab-extract && \
    find /tmp/glab-extract -name glab -type f -exec mv {} /usr/local/bin/glab \; && \
    rm -rf /tmp/glab-extract

# Python deps
RUN pip install --no-cache-dir uv
RUN adduser -D -u 1000 reviewate
COPY --chown=reviewate:reviewate pyproject.toml uv.lock /app/
RUN cd /app && uv sync --frozen --no-dev --no-install-project


## Node installer — installs Claude Code CLI, then discarded
FROM dhi.io/node:24-alpine3.23-dev AS node-installer
RUN npm install -g @anthropic-ai/claude-code --allow-scripts @anthropic-ai/claude-code


## Runtime stage — only what's needed to run
FROM dhi.io/python:3.14-alpine-dev

RUN apk add --no-cache git ca-certificates curl

# Claude Code CLI — standalone binary, no Node.js runtime needed at runtime
COPY --from=node-installer /usr/local/bin/claude /usr/local/bin/claude

# Copy CLI tools from builder
COPY --from=builder /usr/local/bin/gh /usr/local/bin/gh
COPY --from=builder /usr/local/bin/gitleaks /usr/local/bin/gitleaks
COPY --from=builder /usr/local/bin/glab /usr/local/bin/glab

# Non-root user
RUN adduser -D -u 1000 reviewate
USER reviewate
WORKDIR /home/reviewate

# Copy venv from builder
COPY --from=builder --chown=reviewate:reviewate /app/.venv /app/.venv

# Copy source
COPY --chown=reviewate:reviewate . /app/code_reviewer/

# Make `reviewate` available as a command for CI (GitHub Actions, GitLab CI)
# Mirrors the ENTRYPOINT setup since CI runners override the entrypoint
RUN printf '#!/bin/sh\nmkdir -p /tmp/.claude\necho '"'"'{"hasCompletedOnboarding":true}'"'"' > /tmp/.claude.json\nexport HOME=/tmp\nulimit -s unlimited\nexec python /app/code_reviewer/main.py "$@"\n' > /app/.venv/bin/reviewate && chmod +x /app/.venv/bin/reviewate

ENV REVIEWATE_CONTAINER_MODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:${PATH}" \
    GH_CONFIG_DIR="/tmp/gh" \
    GLAB_CONFIG_DIR="/tmp/glab"

ENTRYPOINT ["sh", "-c", "mkdir -p /tmp/.claude && echo '{\"hasCompletedOnboarding\":true}' > /tmp/.claude.json && export HOME=/tmp && ulimit -s unlimited && exec python /app/code_reviewer/main.py \"$@\"", "--"]
