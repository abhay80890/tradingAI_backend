# =============================================================================
# Stage 1: Build & Dependency Wheel Compilation
# =============================================================================
FROM python:3.12-slim AS builder

WORKDIR /build

# Install system compile tools & library headers needed for building C extensions / wheels
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --upgrade pip setuptools wheel

# Copy dependency specifications and compile wheels without pip caching
COPY pyproject.toml .
RUN pip install --no-cache-dir --user --no-build-isolation .


# =============================================================================
# Stage 2: Minimal Production Runtime
# =============================================================================
FROM python:3.12-slim AS runner

WORKDIR /app

# Install minimal runtime shared libraries (libpq5 for PostgreSQL)
# Notice: gcc, g++, build tools, and package caches are completely excluded
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create dedicated non-root application user and group for hardened security
RUN groupadd -r -g 1001 appgroup && \
    useradd -r -u 1001 -g appgroup -s /sbin/nologin -d /app appuser && \
    mkdir -p /app/uploads/reports && \
    chown -R appuser:appgroup /app/uploads

# Copy installed Python packages from the builder stage
COPY --from=builder --chown=appuser:appgroup /root/.local /app/.local

# Ensure executables from ~/.local/bin are in PATH
ENV PATH="/app/.local/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Copy application source code with non-root ownership
COPY --chown=appuser:appgroup . .

# Switch to unprivileged non-root user
USER appuser

# Expose standard application port
EXPOSE 8000

# Healthcheck for container orchestration
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Production command: Gunicorn process manager with Uvicorn worker class
# Formula: (2 x CPUs) + 1 workers, or parameterized via WEB_CONCURRENCY
CMD ["gunicorn", "main:app", \
     "--workers", "4", \
     "--worker-class", "uvicorn.workers.UvicornWorker", \
     "--bind", "0.0.0.0:8000", \
     "--timeout", "120", \
     "--keep-alive", "5", \
     "--access-logfile", "-", \
     "--error-logfile", "-"]
