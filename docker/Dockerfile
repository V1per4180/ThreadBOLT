FROM ubuntu:26.04

ENV DEBIAN_FRONTEND=noninteractive

RUN sed -i 's|http://archive.ubuntu.com/ubuntu|http://mirrors.tuna.tsinghua.edu.cn/ubuntu|g; s|http://security.ubuntu.com/ubuntu|http://mirrors.tuna.tsinghua.edu.cn/ubuntu|g' /etc/apt/sources.list /etc/apt/sources.list.d/*.sources 2>/dev/null || true && \
    apt-get update && \
    apt-get install -y --no-install-recommends \
      python3 \
      binutils \
      zlib1g \
      liblzma5 \
      libstdc++6 && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /workspace

COPY bin/ /workspace/bin/
COPY lib/ /workspace/lib/
COPY benchmarks/ /workspace/benchmarks/
COPY scripts/ /workspace/scripts/
COPY README.md /workspace/README.md

RUN chmod +x /workspace/bin/* /workspace/scripts/*.sh /workspace/scripts/*.py \
    /workspace/benchmarks/lua/lua \
    /workspace/benchmarks/vm_bench/vm_bench \
    /workspace/benchmarks/fsm_bench/fsm_bench \
    /workspace/benchmarks/negative/neg_matmul \
    /workspace/benchmarks/negative/neg_gather \
    /workspace/benchmarks/negative/neg_skewed_switch

CMD ["/workspace/scripts/run_all.sh"]
