-- 内部规则审核后台的独立员工角色；普通用户账号默认无任何管理权限。

CREATE TABLE admin_account_role (
    account_id UUID NOT NULL
               REFERENCES user_account(account_id) ON DELETE CASCADE,
    role       TEXT NOT NULL CHECK (role IN (
        'RULE_REVIEWER',
        'RULE_PUBLISHER'
    )),
    granted_by TEXT NOT NULL CHECK (btrim(granted_by) <> ''),
    granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (account_id, role)
);

CREATE INDEX idx_admin_account_role_role
    ON admin_account_role(role, granted_at);

COMMENT ON TABLE admin_account_role IS
    '内部规则审核角色；不通过注册邀请码自助获得，由运维 CLI 显式授予';
