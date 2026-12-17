-- ADR-0098：省份投影质量抽检改为可选审计，不再阻断省份启用。

UPDATE rule_template_plan_binding binding
SET sample_status = 'NOT_REQUIRED'
WHERE binding.quality_status = 'CLEAN'
  AND binding.sample_status = 'PENDING'
  AND NOT EXISTS (
      SELECT 1
      FROM rule_binding_sample sample
      WHERE sample.binding_id = binding.binding_id
        AND sample.projection_sha256 = binding.projection_sha256
  );

COMMENT ON TABLE rule_binding_sample IS
    '普通 CLEAN 省份投影的可选质量抽检；未抽检不阻断启用，抽检失败会暂停对应省份';
