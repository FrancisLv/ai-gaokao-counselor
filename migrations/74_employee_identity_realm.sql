-- 管理后台独立员工身份域。旧 admin_account_role 仅保留迁移审计，不再产生管理权限。

CREATE TABLE employee_account (
    employee_id              UUID PRIMARY KEY,
    username                 TEXT NOT NULL CHECK (btrim(username) <> ''),
    username_normalized      TEXT NOT NULL UNIQUE CHECK (btrim(username_normalized) <> ''),
    display_name             TEXT NOT NULL CHECK (btrim(display_name) <> ''),
    password_hash            TEXT,
    status                   TEXT NOT NULL DEFAULT 'PENDING_SETUP'
                             CHECK (status IN ('PENDING_SETUP', 'ACTIVE', 'DISABLED')),
    totp_secret_ciphertext   BYTEA,
    setup_token_hash         CHAR(64) UNIQUE
                             CHECK (setup_token_hash IS NULL OR setup_token_hash ~ '^[0-9a-f]{64}$'),
    setup_expires_at         TIMESTAMPTZ,
    last_login_at            TIMESTAMPTZ,
    disabled_at              TIMESTAMPTZ,
    disabled_reason          TEXT NOT NULL DEFAULT '',
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (
        (status = 'PENDING_SETUP'
         AND password_hash IS NULL
         AND totp_secret_ciphertext IS NULL
         AND setup_token_hash IS NOT NULL
         AND setup_expires_at IS NOT NULL)
        OR
        (status IN ('ACTIVE', 'DISABLED')
         AND password_hash IS NOT NULL
         AND totp_secret_ciphertext IS NOT NULL
         AND setup_token_hash IS NULL
         AND setup_expires_at IS NULL)
    ),
    CHECK (
        (status = 'DISABLED' AND disabled_at IS NOT NULL)
        OR
        (status <> 'DISABLED' AND disabled_at IS NULL)
    )
);

CREATE INDEX idx_employee_account_status_last_login
    ON employee_account(status, last_login_at);

CREATE TABLE employee_role (
    employee_id UUID NOT NULL
                REFERENCES employee_account(employee_id) ON DELETE CASCADE,
    role        TEXT NOT NULL CHECK (role IN (
        'RULE_REVIEWER',
        'RULE_PUBLISHER',
        'DATA_GOVERNANCE'
    )),
    granted_by  TEXT NOT NULL CHECK (btrim(granted_by) <> ''),
    granted_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (employee_id, role)
);

CREATE INDEX idx_employee_role_role
    ON employee_role(role, granted_at);

CREATE TABLE employee_session (
    employee_session_id     UUID PRIMARY KEY,
    employee_id             UUID NOT NULL
                            REFERENCES employee_account(employee_id) ON DELETE CASCADE,
    token_hash              CHAR(64) NOT NULL UNIQUE
                            CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    idle_expires_at         TIMESTAMPTZ NOT NULL,
    absolute_expires_at     TIMESTAMPTZ NOT NULL,
    revoked_at              TIMESTAMPTZ,
    CHECK (absolute_expires_at > created_at),
    CHECK (idle_expires_at <= absolute_expires_at)
);

CREATE INDEX idx_employee_session_employee_active
    ON employee_session(employee_id, revoked_at, absolute_expires_at);

CREATE TABLE employee_recovery_code (
    employee_recovery_code_id UUID PRIMARY KEY,
    employee_id               UUID NOT NULL
                              REFERENCES employee_account(employee_id) ON DELETE CASCADE,
    code_hash                 CHAR(64) NOT NULL
                              CHECK (code_hash ~ '^[0-9a-f]{64}$'),
    consumed_at               TIMESTAMPTZ,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(employee_id, code_hash)
);

CREATE INDEX idx_employee_recovery_code_active
    ON employee_recovery_code(employee_id, consumed_at);

CREATE TABLE employee_security_event (
    event_id          UUID PRIMARY KEY,
    employee_id       UUID REFERENCES employee_account(employee_id),
    event_type        TEXT NOT NULL CHECK (btrim(event_type) <> ''),
    actor_label       TEXT NOT NULL CHECK (btrim(actor_label) <> ''),
    details           JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_employee_security_event_employee
    ON employee_security_event(employee_id, created_at DESC);

COMMENT ON TABLE employee_account IS
    '管理后台内部员工账号；与 user_account 分属不同身份域';
COMMENT ON TABLE employee_role IS
    '员工角色；只能附加在 employee_account，旧 admin_account_role 不再参与鉴权';
COMMENT ON TABLE employee_session IS
    '管理后台员工登录会话；与用户登录会话 Cookie 分离';
COMMENT ON TABLE employee_recovery_code IS
    '员工一次性备用登录码；只保存哈希';
COMMENT ON TABLE employee_security_event IS
    '员工开通、认证、角色和停用审计事件；不保存密码、动态口令或恢复码原文';
