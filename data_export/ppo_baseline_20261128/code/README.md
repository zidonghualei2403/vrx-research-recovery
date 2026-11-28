# 独立纯 PPO 基线：六船中央交汇与港池

## 2026-11-26 运行状态

第一版 PPO 的六船与港池训练各完成约 300 万步，技术性 VRX 试运行各 1 组通过，Risk-Star/Conditional CSD 六船复验 30/30 组完成。PPO 正式批次已在 128/315 组后**暂停审计**，不应将状态表中的 `VALID` 误读为到达成功。六船 PPO 15 组中 0 组达到六船全到；港池已测 113 组中 0 组达到四船全到。训练后代理环境验证的所有候选权重也都是 0 安全成功，旧选权重脚本在全并列时选到了最早的权重。旧数据和模型均保留在独立结果目录，作为探索性记录；正式比较需要先改进训练并另开带 `PPO_BATCH_TAG` 的批次。

当前已修正选权重门槛、策略哈希续跑检查及流水线完成标志逻辑。`pipeline_logs/HALTED_FOR_REVIEW` 是当前状态；不要把旧流水线在停止请求后写出的 `COMPLETE` 行当作全批完成。

此工作区位于电脑内部硬盘，保留原 V7、V6/C119/H53 工作区和移动硬盘不变。两套 PPO 均直接从六条船的原始位置、航向、速度和目标等状态输出目标航向与航速；港池策略只控制四条合作船，另外两条按原场景巡航。推理时不启动图节点，控制日志的 `graph_mode=pure_ppo`、`graph_fresh=0`，不使用 GNN-GRU、SAC 或原方法的安全屏蔽器。两套策略分开训练，目标航向和航速仍通过原 VRX 的公共执行器接口下发。

## 步骤

2026-11-25 已启动 `run_offline_pipeline.sh` 后台流程；它依次执行下面列出的命令，断网不影响本地训练。当前阶段可查看 `pipeline_logs/current_stage.txt`，详细输出见 `pipeline_logs/`；若任何阶段失败，流程停止并保留日志，不会跳过验证直接运行正式批次。若以后需要重新启动，先确认旧进程已结束，再运行 `nohup setsid bash run_offline_pipeline.sh > pipeline_logs/launcher.log 2>&1 < /dev/null &`。需要在阶段间停止时创建 `pipeline_logs/STOP_REQUESTED`。

```bash
cd /home/hzh/Documents/Codex/2026-11-14/new-chat/ppo_baseline_20261125
PY=/home/hzh/Documents/Codex/2026-08-13/hao/central_six_recovery_env/bin/python

# 模型训练在本机 CPU 并行环境进行；中断后重跑同一命令可续训。
"$PY" train_ppo.py --scenario central --steps 3000000 --envs 4
"$PY" train_ppo.py --scenario harbor --steps 3000000 --envs 4

# 用独立代理环境种子选权重；正式 VRX 测试种子未参与模型选择。
"$PY" select_ppo.py --scenario central
"$PY" select_ppo.py --scenario harbor

# 先各做一组独立试运行并审计；再跑完整测试。
bash run_ppo_vrx.sh pilot
bash run_ppo_vrx.sh full

# 六船 Risk-Star 与 Conditional CSD 独立复验，保留原有结果。
bash rerun_six_risk_csd.sh
```

训练脚本默认需要 CPU 版 Stable-Baselines3 环境。`nvidia-smi` 检测到本机 RTX 4070 Laptop GPU，但当前 `central_six_recovery_env` 中的 PyTorch 是 CPU 版。纯 MLP PPO 的主要成本是环境采样，4 个 CPU 进程已足够；换 GPU 前应先实测吞吐率。当前 `models/central` 和 `models/harbor` 中可能有短程接口测试用的不足 1 百万步权重，正式批处理会拒绝它们。

正式纯 PPO 规模为：六船 3 种海况 × 5 个种子 × 1 次 = **15 组**；港池 3 种海况 × 5 个种子 × 20 次 = **300 组**。港池平静、普通中等海况按旧基线世界，强海况按旧 H53 深墙世界，非合作船保持原批次的稳定巡航设置。六船复验为 Risk-Star、Conditional CSD × 3 种海况 × 5 个种子 = **30 组**。各脚本有独立结果目录、锁、状态表和 `STOP_REQUESTED` 标记，完成项可续跑；失败会停止并保留日志。

## 时间估算（单机顺序运行）

| 阶段 | 数量 | 估算墙上时间 | 依据 |
| --- | ---: | ---: | --- |
| 纯 PPO 训练 | 两套各 300 万步 | 约 1–2 小时 | 本机 17,408 步短测：六船 9.54 秒、港池 10.51 秒；长程训练与选权重留有余量 |
| PPO 试运行、审计与可能的调参 | 至少 2 组 | 约 0.5–3 小时 | 取决于代理环境到 VRX 的迁移情况 |
| 六船 PPO 正式测试 | 15 组 | 约 0.7–1 小时 | 旧六船 75 组相邻启动间隔中位 143 秒；新启动等待稍长 |
| 港池 PPO 正式测试 | 300 组 | 约 17–20 小时 | 旧平静/中等/强基线每组平均约 188/196/231 秒；新启动等待约多 16 秒 |
| Risk-Star、Conditional CSD 六船复验 | 30 组 | 约 1.4–2 小时 | 旧同类运行每组约 2–5 分钟，平静海况失败组常到 300 秒上限 |

**整体约 21–28 小时**，若需额外训练或遇到 Gazebo 失败重试，建议预留 **1–2 天**。短测速度只用于估算，不能保证训练后到达率。训练环境采用已校准的近似动力学；正式性能必须以 VRX 运行和原始轨迹审计为准。风险/CSD 的旧数据不得覆盖，重跑结果应与旧批次并列报告。不要按测试结果挑选 PPO 训练权重或删掉失败种子。
