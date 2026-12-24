# 2026-12-24 研究代码

结论见 `docs/research-2026-12-24.md`。所有脚本在 `$PQ_WORK` 目录内运行，中间数据（约 2 GB）不进仓库。

```bash
export PQ_REPO=/path/to/PQ PQ_WORK=/path/to/work
export PYTHONPATH=$PQ_REPO/research/2026-12-24 OMP_NUM_THREADS=1
```

顺序（都在 `$PQ_WORK` 下执行）：

1. `fetch_binance.sh`、`parse.py`、`agg.py`、`prep_tr.py`、`a0.py`：下载、解析，检查覆盖率和结算链
2. `lag.py`、`clock2.py`、`lead.py`、`late.py`：结算时点、时钟偏移、PF 对 Binance 的滞后、快照迟到
3. `fair.py <sym> <dur>`（sym 0/1/2 = BTC/ETH/BNB，dur 300/900）、`ds.py`：公允价模型与对齐数据集
4. `eff.py`、`disl.py`、`disl1.py`、`scan.py`、`pre2.py`、`f15.py`、`box2.py`：predict.fun 各项检验；`box_exec.py "<数据通配符>"`：盒式套利计入单腿风险的重放（只依赖标准库）
5. `twap_sig.py`、`pmf.py pm`、`tsd.py`、`pm3.py`、`pm4.py`：Polymarket 开盘前检验
6. `pmf.py pm2 12`、`pm5.py pm2`：P1 独立重复检验（规则见 `frozen.txt`）

依赖：numpy、pandas、scipy、scikit-learn。
