import { computed, defineComponent, ref, watch } from 'vue';
import { AccessPagination, PAGE_SIZE } from '../components/model-access';
import { Button } from '../components/ui';

interface Choice { id: string; label: string; detail: string }
const limit = 20;

export const AgentResourcePicker = defineComponent((props: {
    readonly?: boolean; title: string; hint: string; placeholder: string; choices: Choice[];
    selected: string[]; onSelect: (ids: string[]) => void;
}) => {
    const query = ref('');
    const selectedOnly = ref(false);
    const page = ref(1);
    const byId = computed(() => new Map(props.choices.map(item => [item.id, item])));
    const chosen = computed(() => new Set(props.selected));
    const missing = computed(() => props.selected.filter(id => !byId.value.has(id))
        .map(id => ({ id, label: props.readonly ? '不可用或无权限' : '不可用，请取消', detail: props.readonly ? '' : id })));
    const matches = computed(() => {
        const term = query.value.trim().toLowerCase();
        const items = props.readonly || selectedOnly.value
            ? props.selected.flatMap(id => byId.value.get(id) ?? []) : props.choices;
        return [...missing.value, ...items].filter(item =>
            !term || (item.label + ' ' + item.detail).toLowerCase().includes(term));
    });
    watch([query, selectedOnly], () => { page.value = 1; });
    watch(() => matches.value.length, count => {
        page.value = Math.min(page.value, Math.max(1, Math.ceil(count / PAGE_SIZE)));
    });

    return () => {
        const start = (page.value - 1) * PAGE_SIZE;
        const full = chosen.value.size >= limit;
        return <fieldset class="agent-picker" aria-label={props.title}>
            <div class="flex flex-wrap items-center justify-between gap-2">
                <h3 class="font-semibold">{props.title}</h3>
                <span class="text-sm text-brand">已选 {chosen.value.size}{!props.readonly && ' / ' + limit}</span>
            </div>
            {!props.readonly && <p class="text-xs text-muted">{props.hint} · 共 {props.choices.length} 项</p>}
            <div class="flex items-center gap-2">
                <input type="search" class="ui-input min-w-0 flex-1" aria-label={'搜索' + props.title}
                    placeholder={props.readonly ? '搜索已选名称' : props.placeholder} value={query.value}
                    onInput={event => { event.stopPropagation(); query.value = (event.currentTarget as HTMLInputElement).value; }}
                    onKeydown={event => { if (event.key === 'Enter') event.preventDefault(); }}/>
                {!props.readonly && <Button type="button" variant={selectedOnly.value ? 'primary' : 'secondary'}
                    aria-pressed={selectedOnly.value} onClick={() => selectedOnly.value = !selectedOnly.value}>只看已选</Button>}
            </div>
            {!props.readonly && full && <p class="text-xs text-warning">已达上限，请先取消部分选择</p>}
            <div class="agent-picker-list">
                {matches.value.slice(start, start + PAGE_SIZE).map(item => {
                    const checked = chosen.value.has(item.id);
                    return <label key={item.id} class={['agent-choice', { 'is-checked': checked }]}>
                        {!props.readonly && <input type="checkbox" checked={checked} disabled={full && !checked}
                            onChange={() => props.onSelect(checked
                                ? props.selected.filter(id => id !== item.id) : [...props.selected, item.id])}/>}
                        <span class="min-w-0">
                            <span class={byId.value.has(item.id) ? '' : 'text-warning'}>{item.label}</span>
                            <small class="block text-muted">{item.detail}</small>
                        </span>
                    </label>;
                })}
            </div>
            {!matches.value.length && <p class="py-4 text-center text-sm text-muted">
                {query.value.trim() ? '没有匹配项' : props.readonly || selectedOnly.value ? '尚未选择' : '暂无可用选项'}
            </p>}
            {matches.value.length > PAGE_SIZE && <AccessPagination page={page.value} total={matches.value.length}
                loading={false} onPage={value => page.value = value}/>}
        </fieldset>;
    };
}, { name: 'AgentResourcePicker', props: ['readonly', 'title', 'hint', 'placeholder', 'choices', 'selected', 'onSelect'] });
