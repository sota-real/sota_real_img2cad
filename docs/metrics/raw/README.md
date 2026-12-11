# 跨方案汇总指标

这里只放**跨方案**的机器可读汇总，由 `sota-real-img2cad report` 生成：

```
docs/metrics/raw/summary.json
```

## summary.json 结构

```json
{
  "<method>": {
    "all":     {"n": 12, "n_ok": 12, "body_f1": 0.0, "ann_f1": 0.0, "inference_s": 0.0, "...": "..."},
    "by_style": {"white": {"body_f1": 0.974, "ann_f1": 0.887}, "...": {}},
    "by_id":    {"<id>": {"body_f1": 0.0, "ann_f1": 0.0}}
  }
}
```

## 规则

- 方案专属逐条指标归档在 `docs/methods/<method>/results/metrics.json`；
- 每个方案必须跑全 12 条（2 套 × 6 变体）才能进榜；
- 历史证据不要覆盖；重跑后在根 README §变更记录写一行；
- 某一层失败的样本不参与该层均值，但 `body_n` / `ann_n` / `errors` 必须保留；
- 未实测的方案不写数字，只写「未实测」。
