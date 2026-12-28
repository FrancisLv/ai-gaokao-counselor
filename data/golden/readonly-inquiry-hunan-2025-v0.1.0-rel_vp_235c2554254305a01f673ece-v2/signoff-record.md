# 受控只读查询评测集目标 STAGING release 绑定记录

| 项目 | 记录 |
| --- | --- |
| 来源已签核版本 | `readonly-inquiry-hunan-2025-v0.1.0` |
| 绑定版本 | `readonly-inquiry-hunan-2025-v0.1.0-rel_vp_235c2554254305a01f673ece-v2` |
| 目标 STAGING release | `rel_vp_235c2554254305a01f673ece` |
| 绑定确认人 | Francis |
| 绑定确认时间 | `2026-12-28T22:03:11+08:00` |
| 来源数据签核时间 | `2026-12-28T21:20:34+08:00` |
| 审阅文件 | `review-questions-zh.md` |

## 绑定范围

- 继承来源版本的 45 条问题、预期回答和质量边界；
- 仅替换目标 release 身份，并把 FOUND 政策样本的证据身份重映射为目标政策快照中的真实检索结果；
- 目标快照政策证据未匹配样本数：0；未匹配样本保留原验收预期，真实评测会将其暴露为失败信号；
- 不改变已签核的问题、预期状态、必需回答或禁止回答；
- 本记录不代表真实模型评测或发布激活通过。

## 内容哈希

- `dataset_sha256`：`ff0523ea069143054f3e97f61384bd67960971b0d8b6d053e56ac326e3533235`
- `review_sha256`：`f80610e4fd6b74055ab70df85554e3bfb705e1125a3716cdc3cfb8fc7870678f`
- `parent_report_sha256`：`b7c97e7395f6e93b25de47aa8eedcc8c077dc2e7c70da8240e077bf7e363a940`
- `eligibility_artifact_sha256`：`688ffb7124053d137c2e9ca59587fad37307afa790f47f131d7f110f46887f25`
- `policy_evidence_sha256`：`f66910b39f763df463003e47c89ebbe05cbd936682504c75f114fb7b5b791866`

## 状态说明

目标 release 仍未激活；真实模型执行、费用授权、真实回答人工逐条审阅和发布签核仍需独立完成。
