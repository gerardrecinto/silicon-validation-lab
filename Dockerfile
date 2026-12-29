# The firmware under test is built from a pinned commit of ai-accelerator-firmware-library.
FROM node:24-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web .
RUN npx vite build

FROM python:3.13-slim-bookworm AS firmware
ARG FIRMWARE_SHA=0e175ad0a018080dea943d141edb907af53c75df
RUN apt-get update && apt-get install -y --no-install-recommends git make ca-certificates \
    gcc-arm-none-eabi binutils-arm-none-eabi libnewlib-arm-none-eabi && rm -rf /var/lib/apt/lists/*
RUN git clone -q https://github.com/gerardrecinto/ai-accelerator-firmware-library /src \
    && git -C /src checkout -q $FIRMWARE_SHA && make -C /src -s fw BUILD=/out && echo $FIRMWARE_SHA > /out/sha

FROM python:3.13-slim-bookworm AS app
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY lab lab
COPY agent agent
USER 65532:65532

FROM app AS api
COPY --from=web /web/dist /app/static
ENV LAB_STATIC=/app/static LAB_HOST=0.0.0.0
CMD ["python", "-m", "lab.api"]

FROM app AS agent
USER root
RUN apt-get update && apt-get install -y --no-install-recommends qemu-system-arm && rm -rf /var/lib/apt/lists/*
COPY --from=firmware /out/hwtest.elf /out/sha /firmware/
USER 65532:65532
CMD ["sh", "-c", "LAB_ELF=/firmware/hwtest.elf LAB_ELF_SHA=$(cat /firmware/sha) exec python -m lab.demo"]
