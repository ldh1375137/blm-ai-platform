import { defineComponent, ref, toRefs } from 'vue';

import { useAuth } from '../auth';
import { UsageTrends } from '../components/usage-trends';
import { PageHeader, Panel } from '../components/ui';
import { type ModelCurrency } from '../lib/api';

export const CostTrendsPage = defineComponent(() => {
    const { user } = toRefs(useAuth());
    const days = ref<7 | 30>(7);
    const currency = ref<ModelCurrency>('CNY');
    return () => user.value?.admin ? <>
        <PageHeader eyebrow="USAGE & COST" title="成本趋势" description="查看全公司的每日成本与区间累计成本，按币种分别统计。" />
        <UsageTrends scope="company" mode="cost" days={days.value} currency={currency.value} revision={0} onChange={(value, unit) => { days.value = value; currency.value = unit; }} />
    </> : <Panel>仅管理员可查看公司成本趋势。</Panel>;
});
