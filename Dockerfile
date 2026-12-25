# syntax=docker/dockerfile:1

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --system --gid 10001 zplly \
    && useradd --system --uid 10001 --gid zplly --home-dir /var/lib/zplly \
       --shell /usr/sbin/nologin zplly \
    && install -d -o zplly -g zplly -m 0755 /etc/zplly /var/lib/zplly

# Build the wheel first (`uv build` or `python -m build`) and pass the repository
# root as the build context so dist/zplly-*.whl is available here.
COPY dist/zplly-*.whl /tmp/
RUN python -m pip install --no-cache-dir "$(ls /tmp/zplly-*.whl)[server]" \
    && rm -f /tmp/zplly-*.whl

WORKDIR /var/lib/zplly
USER 10001:10001

EXPOSE 8000

ENTRYPOINT ["zplly", "serve"]
CMD ["--config", "/etc/zplly/zplly.toml"]
