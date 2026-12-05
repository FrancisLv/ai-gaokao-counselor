-- 数据治理确认本省计划不招生后，投影仍保留审计，但不参与执行和抽样。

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
            'STALE'
        )
    );
