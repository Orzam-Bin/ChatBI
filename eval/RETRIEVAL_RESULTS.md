# 规则检索评测结果（2026-12-28，含 RAG 深度实验）

命令：

```bash
python eval/run_retrieval_eval.py --verbose                       # bm25 基线
python eval/run_retrieval_eval.py --method hybrid --ks 1,3,5
python eval/run_retrieval_eval.py --method multi-query --ks 1,3,5
python eval/run_retrieval_eval.py --method rerank --ks 1,3,5
python eval/run_retrieval_eval.py --method multi-query+rerank --ks 1,3,5
python eval/run_retrieval_eval.py --method embedding --ks 1,3,5        # 需要可选依赖 fastembed
python eval/run_retrieval_eval.py --method hybrid-embed --ks 1,3,5
```

## 设计

- 30 道数据题逐题标注期望命中的规则（`eval/retrieval_labels.json`）
- 只标注做对题需要的口径规则（公式、定义）；Top N 只在题目明确要求前 N 时标注
- 规则 id R01–R16 对应 `rules.md` 的 16 条规则，R00 是开头总则
- 指标：hit@k（top-k 至少有 1 条期望规则）、full@k（全覆盖）、MRR（第一条期望规则名次倒数平均）

## 方法对照（30 题）

| 方法 | hit@1 | hit@3 | hit@5 | full@3 | full@5 | MRR |
|------|-------|-------|-------|--------|--------|-----|
| bm25（默认） | 66.67% | 96.67% | 96.67% | 73.33% | 86.67% | 0.8222 |
| hybrid（BM25 + 特征哈希向量，RRF） | 86.67% | 96.67% | 96.67% | 60.00% | 83.33% | 0.9208 |
| multi-query（LLM 改写 + RRF） | 73.33% | 96.67% | 100.00% | 63.33% | 83.33% | 0.8567 |
| rerank（BM25 候选 10 → LLM 精排） | **96.67%** | 96.67% | 96.67% | **93.33%** | **93.33%** | **0.9667** |
| multi-query + rerank | **96.67%** | **100.00%** | **100.00%** | **93.33%** | **93.33%** | **0.9778** |
| embedding（bge-small-zh-v1.5 语义向量） | 83.33% | 93.33% | 96.67% | 46.67% | 63.33% | 0.8917 |
| hybrid-embed（BM25 + 语义向量，RRF） | 83.33% | 96.67% | 100.00% | 63.33% | 86.67% | 0.9067 |

（full@1 各方法在 26.67%–33.33%，略）

## bm25 基线逐 k

| k | hit@k | full@k |
|---|-------|--------|
| 1 | 66.67% | 26.67% |
| 3 | 96.67% | 73.33% |
| 5 | 96.67% | 86.67% |
| 6 | 100.00% | 93.33% |
| 7 | 100.00% | 96.67% |
| 8 | 100.00% | 96.67% |

MRR 0.8222

## bm25 top-5 未覆盖的期望规则

| 题 | 缺的规则 | 名次 | 备注 |
|----|----------|------|------|
| Q04 | R13 Top N | 6 | 前 5 的并列排序；实际评测答对 |
| Q12 | R13 Top N | 7 | 同上 |
| Q26 | R16 占比（份额） | 6 | 占比格式有 system prompt 兜底；实际答对 |
| Q26 | R13 Top N | 未命中 | 前 3 排序；实际答对 |
| Q28 | R07 客单价（去重客户数定义） | 6 | 唯一一条第一命中 >5 的题；实际答对 |

## 结论

- **LLM 重排（rerank）是唯一全面变好的方法**：hit@1 66.67% → 96.67%，full@3 73.33% → 93.33%，MRR 0.8222 → 0.9667；`multi-query + rerank` 把 hit@3 / hit@5 拉到 100%、MRR 0.9778，但多一次改写调用，收益主要在 hit@3/hit@5
- **multi-query 单独用**：hit@5 / MRR 变好（96.67% → 100%、0.8222 → 0.8567），但 full@3 掉到 63.33%（融合把 Top N、时间口径挤出去了），不单独采用
- **hybrid（特征哈希向量）**：hit@1 / MRR 升高，但 full@3/full@5 下降（83.33% vs 86.67%），不值得；它仍是词面匹配，不是语义向量
- **真语义 embedding（bge-small-zh-v1.5，fastembed + onnxruntime）**：单独用 hit@1 83.33%、MRR 0.8917，但 full@3/full@5 掉到 46.67% / 63.33%；与 BM25 RRF 混合后 hit@5 100%、MRR 0.9067，full@3 仍只有 63.33%。都比不上 LLM 重排（hit@1 96.67%、full@3 93.33%、MRR 0.9667），所以默认仍 bm25；语义向量作为对照保留，装上 fastembed 即可复现（`HF_ENDPOINT=https://hf-mirror.com` 走镜像下载模型）
- DeepSeek 没有 embeddings 接口（探测 `/embeddings` 返回 404）；语义向量用本地 onnx 模型 fastembed（无需 torch）
- **默认仍用 bm25**：端到端准确率已到 100%，rerank 只多一次模型调用；`--rule-rerank` 开关可选
- top-5 没覆盖的期望规则仍集中在 Top N / 占比 / 客单价定义（次要规则），与是否上 embedding 无关；当前语料 BM25 足够

## 端到端对照：`--rule-rerank`（3 次运行，token 含重排调用）

| 指标 | 默认 bm25（同批 none） | 规则重排（--rule-rerank） |
|------|------------------------|---------------------------|
| 执行准确率 | 100% ×3 | 100% ×3 |
| 平均步数 | 3.06 | 2.76 |
| 平均 token | 5363.0 | 5388.8 |

- 准确率已在 100% 天花板，看不出差别；步数略降（2.76 vs 3.06），token 基本持平（含每次重排调用）
- 重排调用 token 通过 ToolResult.meta 记录进 Trace 的 `extra_prompt_tokens` / `extra_completion_tokens`，评测的 token 统计会把它算进去（不含重排时同一批是 4742.3，对比可以看出重排自身约 +650 token/题）

多轮追问评测见 `eval/MULTI_RESULTS.md`（带历史 5/5，不带历史 3/5）。
LLM-as-judge 回答质量评测见 `eval/JUDGE_RESULTS.md`。
