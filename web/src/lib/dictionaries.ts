import { shallowReactive } from 'vue';
import { systemRead } from './api';

// 固定字典值、接口原值、缺省标签。业务原值不随显示顺序或名称改变。
const definitions = {
    common_status: [
        [1, '1', '启用'],
        [2, '0', '停用'],
    ],
    model_connection: [
        [1, 'connected', '已验证'],
        [2, 'unverified', '凭据待验证'],
        [3, 'not_configured', '未配置'],
        [4, 'auth_failed', '鉴权失败'],
        [5, 'unavailable', '请求异常'],
        [6, 'disabled', '已停用'],
    ],
    model_release: [
        [1, 'published', '已发布'],
        [2, 'disabled', '已停用'],
        [3, 'unavailable', '部署不可用'],
    ],
    model_application: [
        [1, 'pending', '待审批'],
        [2, 'approved', '审批通过'],
        [3, 'rejected', '已驳回'],
        [4, 'cancelled', '已撤回'],
    ],
    model_grant: [
        [1, 'active', '授权有效'],
        [2, 'revoked', '已撤销'],
        [3, 'expired', '已过期'],
        [4, 'suspended', '已暂停'],
    ],
    employee_key_status: [
        [1, 'active', '有效'],
        [2, 'revoked', '已撤销'],
        [3, 'expired', '已过期'],
    ],
    mcp_call_status: [
        [1, '1', '执行中'],
        [2, '2', '成功'],
        [3, '3', '空结果'],
        [4, '4', '拒绝'],
        [5, '5', '超时'],
        [6, '6', '上游失败'],
        [7, '7', '契约异常'],
        [8, '8', '中断，状态未知'],
    ],
    mcp_call_source: [
        [1, 'manual', '外部手动调用'],
        [2, 'chat', 'Chat'],
        [3, 'agent', 'Agent'],
        [4, 'direct', '业务接口'],
        [5, 'history', '历史业务调用'],
    ],
    skill_status: [
        [1, '1', '已发布'],
        [2, '2', '已停用'],
        [3, '0', '草稿'],
        [4, 'pending', '待发布'],
    ],
    skill_action: [
        [1, 'skill:create', '创建'],
        [2, 'skill:edit', '编辑草稿'],
        [3, 'skill:publish', '发布'],
        [4, 'skill:disable', '停用'],
        [5, 'skill:delete', '删除'],
        [6, 'skill:roles', '角色授权'],
    ],
    agent_status: [
        [1, '1', '已发布'],
        [2, '2', '已停用'],
        [3, '0', '草稿'],
    ],
    agent_action_status: [
        [1, '1', '待审批'],
        [2, '2', '已批准待执行'],
        [3, '3', '已拒绝'],
        [4, '4', '已失效'],
        [5, '5', '已核验成功'],
        [6, '6', '结果核验中'],
    ],
    chat_run_status: [
        [1, 'created', '准备中'],
        [2, 'running', '生成中'],
        [3, 'succeeded', '已完成'],
        [4, 'failed', '失败'],
        [5, 'cancelled', '已停止'],
        [6, 'interrupted', '已中断'],
    ],
} as const;

type Code = keyof typeof definitions;
type Option = { value: string; label: string };
type Row = { value: number; label: string };
const cache = shallowReactive(new Map<Code, Option[]>());

export function clearDictionaries() {
    cache.clear();
}

export function dictionaryOptions(code: Code): Option[] {
    const cached = cache.get(code);
    if (cached) return cached;
    const entries: readonly (readonly [number, string, string])[] = definitions[code];
    const defaults = entries.map(([, value, label]) => ({ value, label }));
    cache.set(code, defaults);
    void systemRead<Row[]>('dictionaries/' + code).then(rows => {
        if (cache.get(code) !== defaults) return;
        const options: Option[] = [];
        for (const row of rows) {
            const entry = entries.find(([id]) => id === row.value);
            if (entry) options.push({ value: entry[1], label: row.label });
        }
        // 停用或缺失的显示配置仍须能识别和筛选已有业务状态。
        cache.set(code, options.concat(defaults.filter(item => !options.some(option => option.value === item.value))));
    }).catch(() => { /* 字典读取失败时保留缺省标签 */ });
    return defaults;
}

export function dictionaryLabel(code: Code, value: string | number) {
    return dictionaryOptions(code).find(item => item.value === String(value))?.label ?? String(value);
}
