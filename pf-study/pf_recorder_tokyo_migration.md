# PF 记录器迁东京 — 准备就绪，待 lizi 一句话

准备时间：2026-12-19 21:45 SGT。背景：今晚新开 BTC/ETH 15m + BNB 5m
冻结前向测试（pf_15m_bnb_forward_spec.md），但记录器覆盖率只有约 20%，
按此速度 BNB 攒满 600 笔约 67 天、15m 约 200+ 天；T+180 测试也卡在
814/900 笔、约 0.4 笔/小时。

## 死亡原因（新证据）

2026-12-19 13:41 UTC 查 VM uptime 只有 12 分钟，正好是今晚对话开始的
时刻。记录器不是被单独杀掉的——是这台 VM 空闲时被回收/替换，进程随之
消失；watchdog cron 每 10 分钟把 VM 唤醒、重启记录器，cron 轮次结束
约 1–2 分钟后 VM 又被回收。所以任何本机修复（setsid、systemd、换语言）
都无效，覆盖率上限就是 cron 唤醒的零头。

## 方案：记录器搬到东京服务器

- 东京是稳定主机（Binance feed 一直在跑），到 api.predict.fun 延迟
  44–56ms（2026-12-05 实测），比本 VM 还快。
- PF API key 文件 ~/.pf_api_key 已经在东京（lizi 2026-12-05 亲自放置，
  执行器已停，无速率竞争）。key 不移动、不经过聊天。
- 本 VM 的 vault key 不出 VM，这条不变——东京用的是它自己那把。

## 已准备并验证（2026-12-19 晚）

- Rust 记录器加了 PF_API_KEY_FILE 模式：启动时读 key 文件、请求带
  x-api-key，不走 vault surrogate；key 永不写日志/数据文件。
  源码 ~/workspace/pf-recorder-rust/src/main.rs，改动前备份在
  ~/workspace/proactivity/pf-tokyo-recorder/main.rs.bak-20261219。
  运行中的记录器二进制未动，现有记录不受影响。
- 新二进制已编译：~/workspace/pf-recorder-rust/target/release/pf-recorder
  只依赖 libc/libgcc，VM 与东京同为 Ubuntu 24.04 x86_64，可直接拷贝运行。
- 本地模拟 PF 服务器验证（12 秒）：x-api-key 头正确发送，5 个市场
  （btc/eth 5m、bnb 5m、btc/eth 15m）cat/book 行齐全，格式与现有一致，
  SIGTERM 留 signal 行。现货行在后台环境被 egress 拦、优雅报错；
  东京到 Binance 约 6ms，无此问题。

## 部署步骤（lizi 同意后在主会话执行，约 15 分钟）

1. 先查东京 df 和流量余量（11-21 磁盘曾满、11-29 流量曾耗尽，
   12-05 磁盘 72%）。记录器约 10 次盘口请求/秒，流量要盯第一天。
2. scp 二进制到东京 ~/pf-recorder/，PF_API_KEY_FILE=~/.pf_api_key、
   PF_RECORDER_DATA=~/pf-recorder/data 启动；用 crontab 每分钟保活
   （与执行器同法；linger 关着，重启后靠 crontab 拉起）。
3. 验证 10 分钟：5 市场行在写、覆盖率连续、无 pf_error。
4. 与本 VM 记录器重叠跑 1 小时对比覆盖率，然后停本 VM 记录器，
   watchdog cron 改为每 6 小时从东京拉数据：按字节偏移只追加新行到
   本 VM 同名 pfbook-YYYY-MM-DD.jsonl（评估器路径和规则零改动，
   重叠小时的重复窗在拉取时按 slug+_recv 去重）。
5. T+180 判定任务（12-20 12:35）照常；覆盖恢复后约 1 天补满 900 笔，
   BNB 约 7 天、15m 约 17 天攒满 600 笔。

## 风险与不变项

- 冻结规格不变：规则、判定线、样本起始时刻都不动；变的只是数据
  采集主机和覆盖率。缺口本来就是随机的，补满覆盖不引入选择偏差。
- 东京流量配额是主要未知项；若流量吃紧，可降新市场轮询频率，
  但那会改快照时点，需 lizi 另行决定，不擅自改。
- 回滚：停东京进程、重启本 VM 记录器即可，数据文件格式相同。
