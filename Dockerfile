# Multi-stage Dockerfile for building & reproducing LLVM BOLT --threaded-dispatch
# directly from a clean GitHub clone (no prebuilt binaries required).

ARG LLVM_REPO=https://github.com/llvm/llvm-project.git
ARG LLVM_COMMIT=ad1e9e566d084646daad6fb5cc47fc932b0fdea4

FROM ubuntu:26.04 AS base
ARG UBUNTU_MIRROR
ENV DEBIAN_FRONTEND=noninteractive
RUN if [ -n "$UBUNTU_MIRROR" ]; then \
      sed -i "s|^URIs: .*|URIs: ${UBUNTU_MIRROR%/}/|" /etc/apt/sources.list.d/ubuntu.sources; \
    fi && \
    printf 'Acquire::Retries "5";\nAcquire::http::Timeout "30";\n' > /etc/apt/apt.conf.d/80-retries && \
    rm -f /etc/apt/apt.conf.d/docker-clean

FROM base AS build-deps
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    apt-get update --error-on=any && \
    apt-get install -y --no-install-recommends \
      git ca-certificates cmake ninja-build clang lld gcc g++ make python3 && \
    rm -rf /var/lib/apt/lists/*

FROM build-deps AS builder
ARG LLVM_REPO
ARG LLVM_COMMIT

WORKDIR /src
COPY bolt-threaded-dispatch.patch /src/bolt-threaded-dispatch.patch
COPY benchmarks /src/benchmarks

# Fetch exact baseline LLVM commit and apply --threaded-dispatch patch
RUN sed -i 's/\r$//' /src/bolt-threaded-dispatch.patch && \
    git init /src/llvm-project && \
    cd /src/llvm-project && \
    git remote add origin "${LLVM_REPO}" && \
    git fetch --depth 1 origin "${LLVM_COMMIT}" && \
    git checkout -q FETCH_HEAD && \
    git apply /src/bolt-threaded-dispatch.patch

# Build llvm-bolt, merge-fdata, and bolt_rt (X86 target only, Release + Assertions)
RUN cmake -G Ninja -S /src/llvm-project/llvm -B /src/build \
      -DCMAKE_BUILD_TYPE=Release \
      -DLLVM_ENABLE_ASSERTIONS=ON \
      -DLLVM_ENABLE_PROJECTS="bolt" \
      -DLLVM_TARGETS_TO_BUILD="X86" \
      -DCMAKE_C_COMPILER=clang \
      -DCMAKE_CXX_COMPILER=clang++ \
      -DLLVM_USE_LINKER=lld \
      -DLLVM_PARALLEL_LINK_JOBS=2 && \
    ninja -C /src/build bolt && \
    strip /src/build/bin/llvm-bolt /src/build/bin/merge-fdata

# Build all 6 benchmarks with -no-pie -fcf-protection=none -Wl,--emit-relocs
RUN mkdir -p /out/benchmarks/lua /out/benchmarks/vm_bench /out/benchmarks/fsm_bench /out/benchmarks/negative && \
    tar -xzf /src/benchmarks/lua/lua-5.4.7.tar.gz -C /tmp && \
    make -C /tmp/lua-5.4.7 -j"$(nproc)" posix \
      MYCFLAGS="-O2 -no-pie -fno-pic -fcf-protection=none -fno-reorder-blocks-and-partition -DLUA_USE_JUMPTABLE=0" \
      MYLDFLAGS="-no-pie -Wl,--emit-relocs -Wl,-znow" && \
    cp /tmp/lua-5.4.7/src/lua /out/benchmarks/lua/lua && \
    cp /src/benchmarks/lua/*.lua /out/benchmarks/lua/ && \
    CFLAGS="-O2 -no-pie -fno-pic -fcf-protection=none -fno-reorder-blocks-and-partition -Wl,--emit-relocs -Wl,-znow" && \
    gcc $CFLAGS /src/benchmarks/vm_bench/vm_bench.c -o /out/benchmarks/vm_bench/vm_bench && \
    cp /src/benchmarks/vm_bench/vm_bench.c /out/benchmarks/vm_bench/ && \
    gcc $CFLAGS /src/benchmarks/fsm_bench/fsm_bench.c -o /out/benchmarks/fsm_bench/fsm_bench && \
    cp /src/benchmarks/fsm_bench/fsm_bench.c /out/benchmarks/fsm_bench/ && \
    for n in neg_matmul neg_gather neg_skewed_switch; do \
      gcc $CFLAGS /src/benchmarks/negative/${n}.c -o /out/benchmarks/negative/${n}; \
      cp /src/benchmarks/negative/${n}.c /out/benchmarks/negative/; \
    done

# Minimal runtime image (~180 MB)
FROM base AS runtime

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    apt-get update --error-on=any && \
    apt-get install -y --no-install-recommends \
      python3 binutils zlib1g liblzma5 libstdc++6 && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /workspace
COPY --from=builder /src/build/bin/llvm-bolt /workspace/bin/llvm-bolt
COPY --from=builder /src/build/bin/merge-fdata /workspace/bin/merge-fdata
COPY --from=builder /src/build/lib/libbolt_rt_instr.a /workspace/lib/libbolt_rt_instr.a
COPY --from=builder /src/build/lib/libbolt_rt_hugify.a /workspace/lib/libbolt_rt_hugify.a
COPY --from=builder /out/benchmarks /workspace/benchmarks
COPY scripts/run_all.sh /workspace/scripts/run_all.sh
COPY scripts/container_eval.py /workspace/scripts/container_eval.py
COPY docker/README.md /workspace/README.md

RUN sed -i 's/\r$//' /workspace/scripts/run_all.sh && \
    chmod +x /workspace/bin/* /workspace/scripts/run_all.sh /workspace/scripts/container_eval.py

CMD ["/workspace/scripts/run_all.sh"]
