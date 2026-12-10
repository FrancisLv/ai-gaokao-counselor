-- 专项计划只命中时保留审计绑定，但不进入执行规则集。

ALTER TABLE rule_template_plan_binding
    DROP CONSTRAINT IF EXISTS rule_template_binding_quality_check;
ALTER TABLE rule_template_plan_binding
    ADD CONSTRAINT rule_template_binding_quality_check
    CHECK (
        quality_status IN (
            'PENDING',
            'CLEAN',
            'HIGH_RISK',
            'EXCEPTION',
            'NOT_APPLICABLE',
            'UNSUPPORTED_SPECIAL_PLAN',
            'STALE'
        )
    );

COMMENT ON COLUMN rule_template_plan_binding.quality_status IS
    '确定性投影质量：PENDING / CLEAN / HIGH_RISK / EXCEPTION / NOT_APPLICABLE / UNSUPPORTED_SPECIAL_PLAN / STALE';

UPDATE rule_template_plan_binding binding
SET quality_status = 'STALE'
WHERE binding.quality_status <> 'STALE'
  AND EXISTS (
      SELECT 1
      FROM jsonb_array_elements(binding.matched_offers) offer
      JOIN enrollment_plan plan
        ON plan.province = binding.province
       AND plan.category = binding.category
       AND plan.batch = binding.batch
       AND plan.major_group = offer.value->>'major_group'
       AND plan.major_code = offer.value->>'major_code'
      JOIN rule_template template
        ON template.template_id = binding.template_id
       AND plan.university_id = template.university_id
       AND plan.year = template.application_year
      WHERE plan.plan_program_type NOT IN ('NORMAL', 'OTHER')
  );

UPDATE charter_rule_set rule_set
SET status = 'STALE',
    updated_at = clock_timestamp()
WHERE rule_set.status NOT IN ('STALE')
  AND EXISTS (
      SELECT 1
      FROM charter_rule_set_candidate member
      JOIN rule_template_plan_binding binding
        ON binding.template_id = (
            SELECT candidate.rule_template_id
            FROM rule_extraction_candidate candidate
            WHERE candidate.candidate_id = member.candidate_id
        )
      WHERE member.rule_set_id = rule_set.rule_set_id
        AND binding.quality_status = 'STALE'
  );
