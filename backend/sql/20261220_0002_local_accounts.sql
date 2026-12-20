-- 本地账号登录表结构评审快照，对应 Alembic 20261220_0002
-- 本文件未执行，正式建表使用 Alembic，不能重复执行本快照与迁移
-- 目标库：blm_ai_platform；执行前核对默认引擎为 InnoDB，默认字符集为 utf8mb4
-- 两表均为平台共享身份基础数据，由 auth-service 维护，tenant_id 当前固定为 0，不按业务 owner 隔离
-- 员工主账号与本地凭据为一对零或一关系，后续第三方身份绑定复用同一员工 ID
-- 管理员通过独立初始化入口创建，密码只存 Argon2id PHC 摘要，不在 DDL 中写入账号数据或明文密码
-- 本地短密码例外仅限显式本地初始化，普通员工创建与改密仍遵循 12～128 字符策略

CREATE TABLE platform_user (
    id BIGINT NOT NULL DEFAULT 0 COMMENT '稳定员工ID',
    username VARCHAR(300) NOT NULL DEFAULT '' COMMENT '本地账号，小写ASCII，最多64字符',
    display_name VARCHAR(300) NOT NULL DEFAULT '' COMMENT '员工显示名称',
    status INT NOT NULL DEFAULT 0 COMMENT '账号状态：0=停用/1=启用',
    admin INT NOT NULL DEFAULT 0 COMMENT '本地账号管理员：0=否/1=是，后续迁移至角色',

    tenant_id BIGINT NOT NULL DEFAULT 0 COMMENT '租户ID，当前单公司',
    create_user_id BIGINT NOT NULL DEFAULT 0 COMMENT '创建人ID',
    create_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间UTC',
    create_user_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
    modify_user_id BIGINT NOT NULL DEFAULT 0 COMMENT '修改人ID',
    modify_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '修改时间UTC',
    modify_user_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '修改人',
    delete_user_id BIGINT NOT NULL DEFAULT 0 COMMENT '删除人ID',
    delete_date DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间UTC',
    delete_user_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '删除人',
    is_deleted INT NOT NULL DEFAULT 0 COMMENT '是否删除：0=否/1=是',
    lock_version BIGINT NOT NULL DEFAULT 0 COMMENT '版本号',
    modify_time_stamp DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '内部更新时间UTC',

    PRIMARY KEY (id),
    UNIQUE KEY uq_platform_user_username (username(64))
) COMMENT='平台员工共享身份，由认证服务维护，不按业务owner隔离';

CREATE TABLE local_credential (
    id BIGINT NOT NULL DEFAULT 0 COMMENT '本地凭据ID',
    user_id BIGINT NOT NULL DEFAULT 0 COMMENT '稳定员工ID',
    password_hash VARCHAR(300) NOT NULL DEFAULT '' COMMENT 'Argon2id PHC摘要，禁止返回客户端',
    status INT NOT NULL DEFAULT 0 COMMENT '本地凭据状态：0=停用/1=启用',
    session_version BIGINT NOT NULL DEFAULT 1 COMMENT '改密或重置后递增使旧会话失效',
    password_changed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '密码修改时间UTC',

    tenant_id BIGINT NOT NULL DEFAULT 0 COMMENT '租户ID，当前单公司',
    create_user_id BIGINT NOT NULL DEFAULT 0 COMMENT '创建人ID',
    create_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间UTC',
    create_user_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '创建人',
    modify_user_id BIGINT NOT NULL DEFAULT 0 COMMENT '修改人ID',
    modify_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '修改时间UTC',
    modify_user_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '修改人',
    delete_user_id BIGINT NOT NULL DEFAULT 0 COMMENT '删除人ID',
    delete_date DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间UTC',
    delete_user_name VARCHAR(64) NOT NULL DEFAULT '' COMMENT '删除人',
    is_deleted INT NOT NULL DEFAULT 0 COMMENT '是否删除：0=否/1=是',
    lock_version BIGINT NOT NULL DEFAULT 0 COMMENT '版本号',
    modify_time_stamp DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
        ON UPDATE CURRENT_TIMESTAMP(6) COMMENT '内部更新时间UTC',

    PRIMARY KEY (id),
    UNIQUE KEY uq_local_credential_user (user_id),
    CONSTRAINT fk_local_credential_user FOREIGN KEY (user_id) REFERENCES platform_user (id)
) COMMENT='本地登录凭据，由认证服务维护，与第三方身份绑定分离';
