-- 模型配置四张表DDL，真实建表由Alembic 20261220_0004执行；不包含真实凭据或初始化数据

CREATE TABLE ex_model_config_audit (
    id BIGINT NOT NULL COMMENT '模型配置审计ID' DEFAULT '0',
    provider_id BIGINT NOT NULL COMMENT '厂商ID' DEFAULT '0',
    resource_id BIGINT NOT NULL COMMENT '资源ID，0=厂商级操作' DEFAULT '0',
    action VARCHAR(300) NOT NULL COMMENT '配置操作码，不包含凭据' DEFAULT '',
    request_id VARCHAR(300) NOT NULL COMMENT '请求追踪ID' DEFAULT '',
    details JSON COMMENT '配置变更元数据，不记录明文密钥、密文或生成正文',
    tenant_id BIGINT NOT NULL COMMENT '租户ID，当前单公司' DEFAULT '0',
    create_user_id BIGINT NOT NULL COMMENT '创建人ID' DEFAULT '0',
    create_date DATETIME NOT NULL COMMENT '创建时间UTC' DEFAULT CURRENT_TIMESTAMP,
    create_user_name VARCHAR(64) NOT NULL COMMENT '创建人' DEFAULT '',
    modify_user_id BIGINT NOT NULL COMMENT '修改人ID' DEFAULT '0',
    modify_date DATETIME NOT NULL COMMENT '修改时间UTC' DEFAULT CURRENT_TIMESTAMP,
    modify_user_name VARCHAR(64) NOT NULL COMMENT '修改人' DEFAULT '',
    delete_user_id BIGINT NOT NULL COMMENT '删除人ID' DEFAULT '0',
    delete_date DATETIME NOT NULL COMMENT '删除时间UTC' DEFAULT '1970-01-01 00:00:00',
    delete_user_name VARCHAR(64) NOT NULL COMMENT '删除人' DEFAULT '',
    is_deleted INTEGER NOT NULL COMMENT '是否删除：0=否/1=是' DEFAULT '0',
    lock_version BIGINT NOT NULL COMMENT '配置乐观锁版本' DEFAULT '0',
    modify_time_stamp DATETIME(6) NOT NULL COMMENT '内部更新时间UTC' DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id)
)COMMENT='平台公司共享模型配置审计，运行账号仅追加和查询';

CREATE INDEX idx_ex_model_config_audit_provider ON ex_model_config_audit (tenant_id, provider_id, create_date);

CREATE TABLE fd_model_provider (
    id BIGINT NOT NULL COMMENT '厂商ID' DEFAULT '0',
    code VARCHAR(300) NOT NULL COMMENT '受支持厂商标识：deepseek/qwen' DEFAULT '',
    name VARCHAR(300) NOT NULL COMMENT '厂商显示名称' DEFAULT '',
    base_url VARCHAR(300) NOT NULL COMMENT '官方白名单HTTPS基础地址' DEFAULT '',
    status INTEGER NOT NULL COMMENT '状态：0=停用/1=启用' DEFAULT '0',
    timeout_seconds INTEGER NOT NULL COMMENT '生成超时秒数，范围5至120' DEFAULT '60',
    credential_status INTEGER NOT NULL COMMENT '最近检查：0=待验证/1=成功/2=鉴权失败/3=请求异常' DEFAULT '0',
    checked_at DATETIME NOT NULL COMMENT '最近检查时间UTC' DEFAULT '1970-01-01 00:00:00',
    tenant_id BIGINT NOT NULL COMMENT '租户ID，当前单公司' DEFAULT '0',
    create_user_id BIGINT NOT NULL COMMENT '创建人ID' DEFAULT '0',
    create_date DATETIME NOT NULL COMMENT '创建时间UTC' DEFAULT CURRENT_TIMESTAMP,
    create_user_name VARCHAR(64) NOT NULL COMMENT '创建人' DEFAULT '',
    modify_user_id BIGINT NOT NULL COMMENT '修改人ID' DEFAULT '0',
    modify_date DATETIME NOT NULL COMMENT '修改时间UTC' DEFAULT CURRENT_TIMESTAMP,
    modify_user_name VARCHAR(64) NOT NULL COMMENT '修改人' DEFAULT '',
    delete_user_id BIGINT NOT NULL COMMENT '删除人ID' DEFAULT '0',
    delete_date DATETIME NOT NULL COMMENT '删除时间UTC' DEFAULT '1970-01-01 00:00:00',
    delete_user_name VARCHAR(64) NOT NULL COMMENT '删除人' DEFAULT '',
    is_deleted INTEGER NOT NULL COMMENT '是否删除：0=否/1=是' DEFAULT '0',
    lock_version BIGINT NOT NULL COMMENT '配置乐观锁版本' DEFAULT '0',
    modify_time_stamp DATETIME(6) NOT NULL COMMENT '内部更新时间UTC' DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id)
)COMMENT='平台服务拥有的公司共享模型厂商配置';

CREATE UNIQUE INDEX uq_fd_model_provider_code ON fd_model_provider (tenant_id, code(32));

CREATE TABLE fd_model_credential (
    id BIGINT NOT NULL COMMENT '厂商凭据ID' DEFAULT '0',
    provider_id BIGINT NOT NULL COMMENT '厂商ID，每厂商一份当前凭据' DEFAULT '0',
    ciphertext TEXT COMMENT 'Fernet认证加密密文，不返回客户端；主密钥在数据库之外',
    encryption_version INTEGER NOT NULL COMMENT '当前加密格式版本1' DEFAULT '1',
    status INTEGER NOT NULL COMMENT '状态：0=停用/1=启用' DEFAULT '1',
    tenant_id BIGINT NOT NULL COMMENT '租户ID，当前单公司' DEFAULT '0',
    create_user_id BIGINT NOT NULL COMMENT '创建人ID' DEFAULT '0',
    create_date DATETIME NOT NULL COMMENT '创建时间UTC' DEFAULT CURRENT_TIMESTAMP,
    create_user_name VARCHAR(64) NOT NULL COMMENT '创建人' DEFAULT '',
    modify_user_id BIGINT NOT NULL COMMENT '修改人ID' DEFAULT '0',
    modify_date DATETIME NOT NULL COMMENT '修改时间UTC' DEFAULT CURRENT_TIMESTAMP,
    modify_user_name VARCHAR(64) NOT NULL COMMENT '修改人' DEFAULT '',
    delete_user_id BIGINT NOT NULL COMMENT '删除人ID' DEFAULT '0',
    delete_date DATETIME NOT NULL COMMENT '删除时间UTC' DEFAULT '1970-01-01 00:00:00',
    delete_user_name VARCHAR(64) NOT NULL COMMENT '删除人' DEFAULT '',
    is_deleted INTEGER NOT NULL COMMENT '是否删除：0=否/1=是' DEFAULT '0',
    lock_version BIGINT NOT NULL COMMENT '配置乐观锁版本' DEFAULT '0',
    modify_time_stamp DATETIME(6) NOT NULL COMMENT '内部更新时间UTC' DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id),
    CONSTRAINT uq_fd_model_credential_provider UNIQUE (tenant_id, provider_id),
    CONSTRAINT fk_fd_model_credential_provider FOREIGN KEY(provider_id) REFERENCES fd_model_provider (id)
)COMMENT='平台服务拥有的公司共享厂商凭据，只有服务端解密';

CREATE TABLE fd_model_resource (
    id BIGINT NOT NULL COMMENT '厂商模型资源ID' DEFAULT '0',
    provider_id BIGINT NOT NULL COMMENT '厂商ID' DEFAULT '0',
    model_code VARCHAR(300) NOT NULL COMMENT '厂商模型代号，最多128字符' DEFAULT '',
    name VARCHAR(300) NOT NULL COMMENT '模型显示名称' DEFAULT '',
    status INTEGER NOT NULL COMMENT '调试状态：0=停用/1=启用，不代表员工已授权' DEFAULT '0',
    debug_max_tokens INTEGER NOT NULL COMMENT '管理员单轮输出限制，32至2048' DEFAULT '2048',
    context_window INTEGER NOT NULL COMMENT '厂商上下文窗口，0=未登记' DEFAULT '0',
    thinking_mode INTEGER NOT NULL COMMENT '当前适配模式：2=关闭思考；不支持任意思考配置' DEFAULT '2',
    catalog_source INTEGER NOT NULL COMMENT '型号来源：0=未设置/1=官方目录/2=官方文档参考' DEFAULT '0',
    tenant_id BIGINT NOT NULL COMMENT '租户ID，当前单公司' DEFAULT '0',
    create_user_id BIGINT NOT NULL COMMENT '创建人ID' DEFAULT '0',
    create_date DATETIME NOT NULL COMMENT '创建时间UTC' DEFAULT CURRENT_TIMESTAMP,
    create_user_name VARCHAR(64) NOT NULL COMMENT '创建人' DEFAULT '',
    modify_user_id BIGINT NOT NULL COMMENT '修改人ID' DEFAULT '0',
    modify_date DATETIME NOT NULL COMMENT '修改时间UTC' DEFAULT CURRENT_TIMESTAMP,
    modify_user_name VARCHAR(64) NOT NULL COMMENT '修改人' DEFAULT '',
    delete_user_id BIGINT NOT NULL COMMENT '删除人ID' DEFAULT '0',
    delete_date DATETIME NOT NULL COMMENT '删除时间UTC' DEFAULT '1970-01-01 00:00:00',
    delete_user_name VARCHAR(64) NOT NULL COMMENT '删除人' DEFAULT '',
    is_deleted INTEGER NOT NULL COMMENT '是否删除：0=否/1=是' DEFAULT '0',
    lock_version BIGINT NOT NULL COMMENT '配置乐观锁版本' DEFAULT '0',
    modify_time_stamp DATETIME(6) NOT NULL COMMENT '内部更新时间UTC' DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
    PRIMARY KEY (id),
    CONSTRAINT fk_fd_model_resource_provider FOREIGN KEY(provider_id) REFERENCES fd_model_provider (id)
)COMMENT='平台共享厂商模型资源，不等同已发布逻辑模型或员工使用授权';

CREATE UNIQUE INDEX uq_fd_model_resource_code ON fd_model_resource (tenant_id, provider_id, model_code(128));
