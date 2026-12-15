# ThreadBOLT：基于 LLVM BOLT 的跳转表线索化分发优化

本项目基于主线 LLVM BOLT（Commit `ad1e9e566d084646daad6fb5cc47fc932b0fdea4`）设计并实现了独立优化 Pass `--threaded-dispatch`。针对字节码解释器、虚拟机与状态机中的集中式跳转表分发枢纽，Pass 能够自动识别 1–3 块链式分发结构，通过香农熵过滤与体积预算控制，将分发链内联复制到高频前驱块尾部并共享同一 `.rodata` 跳转表，在打破间接分支预测混杂、消除多余无条件跳转的同时，保证无效负载零代码改动与零性能回退。

---

## 项目结构

```text
.
├── bolt-threaded-dispatch.patch   # LLVM BOLT 完整源码补丁（含 ThreadedDispatch Pass、流水线注册与 2 个 LIT 单元测试）
├── 设计文档.md                     # 完整设计文档（问题分析、核心设计、实现细节、实验验证与局限性）
├── Dockerfile                     # 多阶段构建镜像（从基线 LLVM 自动打补丁编译 llvm-bolt 与 6 个基准）
├── .github/workflows/docker.yml   # GitHub Actions 自动构建并发布至 GHCR
├── docker/
│   ├── Dockerfile                 # 本地精简打包用 Dockerfile
│   └── README.md                  # 容器内运行说明
├── benchmarks/                    # 6 个评测负载（3 有效 + 3 无效）
│   ├── lua/                       # Lua 5.4.7（-DLUA_USE_JUMPTABLE=0）及 train/test/cold 脚本
│   ├── vm_bench/                  # 26 操作码字节码虚拟机基准
│   ├── fsm_bench/                 # 32 状态协议状态机基准
│   └── negative/                  # 无效负载：neg_matmul / neg_gather / neg_skewed_switch
├── scripts/                       # 自动化构建、评测与归因脚本
│   ├── run_all.sh                 # 容器一键评测入口
│   ├── container_eval.py          # 交替轮次测速与多输入正确性校验
│   ├── run_experiments.py         # 完整实验（主对比、消融、dyno-stats、Valgrind）脚本
│   ├── run_benchmark.py           # 单基准运行与计时工具
│   ├── build_benchmarks.sh        # 本地基准编译脚本
│   └── build_docker.sh            # 本地镜像构建脚本
└── results/                       # 实验归档数据（主对比、消融、dyno-stats、Valgrind 分支预测模拟）
```

---

## 核心实验结果摘要

相对主线 `BOLT-Default`（`-reorder-blocks=ext-tsp -reorder-functions=cdsort -split-functions -icp=all`），开启 `--threaded-dispatch` 后：

| 负载 | 类别 | 加速比 (TD vs Default) | 热 `.text` 变化 | `.rodata` 变化 | 间接分支误预测率变化 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `lua` (5.4.7) | 有效（真实解释器） | **1.181x (+15.33%)** | +704 B (+1.54%) | +0 B | 92.53% → **59.29%** (-33.24 pp) |
| `vm_bench` | 有效（26-op VM） | **1.075x (+6.94%)** | +337 B (+26.45%) | +0 B | 100.00% → **64.00%** (-36.00 pp) |
| `fsm_bench` | 有效（32 状态 FSM） | **1.366x (+26.80%)** | +689 B (+53.12%) | +0 B | 100.00% → **15.46%** (-84.54 pp) |
| `neg_matmul` / `neg_gather` / `neg_skewed_switch` | 无效负载（3 项） | 零回退 | **+0 B (0.00%)** | **+0 B** | 反汇编完全一致 |

完整实验设计与分析见 [设计文档.md](设计文档.md)。

---

## 快速复现（Docker）

### 方式一：直接拉取 GHCR 预构建镜像（推荐，秒级复现）

```bash
docker pull ghcr.io/<your-github-user>/bolt-threaded-dispatch:latest
docker run --rm ghcr.io/<your-github-user>/bolt-threaded-dispatch:latest
```

### 方式二：克隆仓库后本地从源码一键构建

```bash
git clone https://github.com/<your-github-user>/<your-repo>.git
cd <your-repo>

# 自动拉取基线 LLVM、应用 bolt-threaded-dispatch.patch、编译 llvm-bolt 与 6 个基准
docker build -t bolt-threaded-dispatch:latest .

# 中国大陆网络环境可切换清华镜像源加速拉取 llvm-project：
# docker build --build-arg LLVM_REPO=https://mirrors.tuna.tsinghua.edu.cn/git/llvm-project.git -t bolt-threaded-dispatch:latest .

# 运行全流程插桩、重写、正确性比对与性能对比
docker run --rm bolt-threaded-dispatch:latest
```

### 测速说明
- 容器入口脚本会先完成插桩与二进制重写，再以交替轮次（`Base → BOLT-Default → BOLT-TD`）测速，降低动态调频与核迁移引入的测量波动；
- 如需绑定指定 CPU 核心（如 P-core 0），可传入环境变量：
  ```bash
  docker run --rm -e BOLT_PIN_CORE=0 bolt-threaded-dispatch:latest
  ```
- 建议在 **x86_64 Linux / WSL2 且插电高性能模式**下运行性能对比。
