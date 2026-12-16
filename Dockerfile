FROM ubuntu:24.04 AS build
# SHA-256-compatible repository checkout is handled by the CI workflows.
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -o Acquire::http::No-Cache=true -o Acquire::Retries=3 && \
    apt-get install -y --no-install-recommends -o Acquire::Retries=3 \
    python3.12 python3.12-dev python3.12-venv g++ cmake make curl unzip ca-certificates \
    zlib1g-dev nlohmann-json3-dev pkg-config && \
    rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN python3.12 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt

# yt-dlp needs a supported JavaScript runtime to solve YouTube challenges.
# Install Deno in the build stage, then copy only the binary into the runtime image.
ARG DENO_VERSION=2.9.8
RUN ARCH="$(dpkg --print-architecture)"; \
    case "$ARCH" in \
      amd64) DENO_ARCH=x86_64 ;; \
      arm64) DENO_ARCH=aarch64 ;; \
      *) echo "Unsupported architecture for Deno: $ARCH" >&2; exit 1 ;; \
    esac; \
    curl -fsSL "https://github.com/denoland/deno/releases/download/v${DENO_VERSION}/deno-${DENO_ARCH}-unknown-linux-gnu.zip" -o /tmp/deno.zip; \
    unzip -q /tmp/deno.zip deno -d /usr/local/bin; \
    chmod 0755 /usr/local/bin/deno; \
    deno --version; \
    rm -f /tmp/deno.zip

ARG NTG_VERSION=v2.1.0
RUN ARCH="$(dpkg --print-architecture)"; \
    if [ "$ARCH" = "amd64" ]; then NTG_ARCH=x86_64; else NTG_ARCH=arm64; fi; \
    mkdir -p music/third_party/ntgcalls/lib music/third_party/ntgcalls/include /tmp/ntg; \
    curl -fsSL "https://github.com/pytgcalls/ntgcalls/releases/download/${NTG_VERSION}/ntgcalls.linux-${NTG_ARCH}-shared_libs.zip" -o /tmp/ntg.zip; \
    unzip -q /tmp/ntg.zip -d /tmp/ntg; \
    cp "$(find /tmp/ntg -name libntgcalls.so -print -quit)" music/third_party/ntgcalls/lib/; \
    cp "$(find /tmp/ntg -name ntgcalls.h -print -quit)" music/third_party/ntgcalls/include/; \
    rm -rf /tmp/ntg /tmp/ntg.zip
COPY . .
RUN cmake -S music -B music/build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build music/build --parallel 2

FROM ubuntu:24.04 AS runtime
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3.12 ffmpeg ca-certificates libstdc++6 zlib1g libssl3 libcurl4 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY --from=build /usr/local/bin/deno /usr/local/bin/deno
COPY --from=build /app /app
ENV PATH="/opt/venv/bin:$PATH"
ENV MUSIC_ENGINE_BIN="/app/music/build/music-engine"
RUN deno --version && python -c "import yt_dlp, yt_dlp_ejs; print('yt-dlp and yt-dlp-ejs ready')"
CMD ["python", "bot.py"]
