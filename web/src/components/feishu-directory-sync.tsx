import { notifySuccess } from './tips';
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
    let clearSuccess: (() => void) | undefined;
    async function synchronize() {
        clearSuccess?.();
        pending.value = true; error.value = null; result.value = null;
        try {
            result.value = await api.syncDirectory();
            clearSuccess = notifySuccess('通讯录同步完成');
            open.value = false;
            await props.onSynced();
        } catch (failure) { error.value = failure; } finally { pending.value = false; }
    }
    return () => allowed.value && <>
        <Button type="button" variant="secondary" busy={pending.value} onClick={() => { error.value = null; result.value = null; open.value = true; }}>
            <RefreshCw size={15} aria-hidden="true" />同步飞书组织
        </Button>
        {open.value && <Modal title="同步飞书组织" busy={pending.value} error={error.value} onClose={() => open.value = false}>
            <p class="mb-4 text-sm leading-7">同步员工、部门及在职状态。新员工默认普通员工，未激活账号不可登录；离职或冻结账号将停用，调岗及状态变化会使旧会话失效。本地账号、角色和未返回的记录保留。</p>
            <Button type="button" busy={pending.value} onClick={() => void synchronize()}>确认同步</Button>
        </Modal>}
        {result.value && !open.value && <Modal title="同步结果" busy={pending.value} error={error.value} onClose={() => result.value = null}><div role="status" class="space-y-2 text-sm">
            <p>同步完成：读取 {result.value.departments} 个部门、{result.value.users} 名员工；新增 {result.value.created_users} 人，更新 {result.value.updated_users} 人，停用 {result.value.disabled_users} 人，跳过 {result.value.skipped_users} 人。</p>
            {(result.value.missing_users > 0 || result.value.missing_departments > 0) && <p class="text-warning">本次未返回已有员工 {result.value.missing_users} 人、部门 {result.value.missing_departments} 个，已保留原记录，请核对飞书可见范围及人员状态。</p>}
            {result.value.outside_parent_departments > 0 && <p class="text-warning">有 {result.value.outside_parent_departments} 个部门的上级不在本次可见范围内，按可见子树展示。</p>}
        </div></Modal>}
    </>;
}, { name: 'FeishuDirectorySync', props: ['onSynced'], inheritAttrs: false });
