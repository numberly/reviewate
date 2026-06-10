# Multi-stage Dockerfile for Reviewate Backend (FastAPI + Python 3.14)

# ===========================
# Stage 1: Builder
# ===========================
FROM dhi.io/python:3.14-alpine-dev AS builder

# Install system dependencies (build tools for C extensions like psycopg2)
RUN apk add --no-cache gcc g++ make postgresql-dev musl-dev curl

# Install uv (fast Python package installer)
RUN pip install --no-cache-dir uv

# Set working directory
WORKDIR /app

# Copy dependency files
COPY pyproject.toml uv.lock ./

# Create venv and install Python dependencies
RUN uv venv /app/.venv && \
    VIRTUAL_ENV=/app/.venv uv pip install --no-cache -e .

# ===========================
# Stage 2: Runtime
# ===========================
FROM dhi.io/python:3.14-alpine-dev AS runtime

# Install runtime dependencies only
RUN apk add --no-cache libpq curl

# Create non-root user for security
# Create docker group for socket access (GID will be overridden by group_add in compose)
RUN addgroup -g 999 docker && \
    adduser -D -u 1000 reviewate && \
    addgroup reviewate docker

# Set working directory
WORKDIR /app

# Copy venv from builder
COPY --from=builder /app/.venv /app/.venv

# Copy application code (world-readable for k8s security context compatibility)
COPY . .
RUN chmod -R a+rX /app

# Create necessary directories
RUN mkdir -p /etc/reviewate-certs && \
    chown -R reviewate:reviewate /etc/reviewate-certs

ENV PATH="/app/.venv/bin:${PATH}"

# Switch to non-root user
USER reviewate

# Expose port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Start server via venv Python
CMD ["python", "run.py"]
