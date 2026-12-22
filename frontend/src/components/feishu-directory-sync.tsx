import { computed, defineComponent, ref, toRefs } from 'vue';
import { RefreshCw } from '@lucide/vue';

import { useAuth } from '../auth';
import { api } from '../lib/api';
import type { DirectorySyncResult } from '../lib/api';
import { Button, Modal } from './ui';

export const FeishuDirectorySync = defineComponent((props: { onSynced: () => Promise<void> }) => {
    const { user } = toRefs(useAuth());
    const allowed = computed(() => user.value?.role_ids.includes(4) && user.value.permissions.includes('role:assign'));
    const pending = ref(false);
    const open = ref(false);
    const error = ref<unknown>(null);
    const result = ref<DirectorySyncResult | null>(null);
    async function synchronize() {
        pending.value = true; error.value = null; result.value = null;
        try {
            result.value = await api.syncDirectory();
            open.value = false;
            await props.onSynced();
        } catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    return () => allowed.value && <div class="mb-4 space-y-3 rounded border border-line bg-surface p-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
            <p class="text-xs leading-6 text-muted">从飞书同步应用可见范围内的员工与部门层级。角色与管理范围仍由中台分配。</p>
            <Button variant="secondary" busy={pending.value} onClick={() => { error.value = null; open.value = true; }}>
                <RefreshCw size={15} aria-hidden="true" />同步飞书组织
            </Button>
        </div>
        {open.value && <Modal title="同步飞书组织" busy={pending.value} error={error.value} onClose={() => open.value = false}>
            <p class="mb-4 text-sm leading-7">将同步应用可见范围内的员工及部门层级。新员工默认普通员工；未激活员工也同步资料并显示“未激活”，禁止登录和模型调用，激活后再次同步才启用；明确冻结、离职或退出的已有账号将停用，调岗或状态变化会使旧会话失效。未返回的历史记录保留并提示核对，原有本地账号与中台角色不变。</p>
            <Button busy={pending.value} onClick={() => void synchronize()}>确认同步</Button>
        </Modal>}
        {result.value && <div role="status" class="space-y-2 text-sm">
            <p>同步完成：读取 {result.value.departments} 个部门、{result.value.users} 名员工；新增 {result.value.created_users} 人，更新 {result.value.updated_users} 人，停用 {result.value.disabled_users} 人，跳过 {result.value.skipped_users} 人。</p>
            {(result.value.missing_users > 0 || result.value.missing_departments > 0) && <p class="text-warning">本次未返回已有员工 {result.value.missing_users} 人、部门 {result.value.missing_departments} 个，已保留原记录，请核对飞书可见范围及人员状态。</p>}
            {result.value.outside_parent_departments > 0 && <p class="text-warning">有 {result.value.outside_parent_departments} 个部门的上级不在本次可见范围内，按可见子树展示。</p>}
        </div>}
    </div>;
}, { name: 'FeishuDirectorySync', props: ['onSynced'], inheritAttrs: false });
