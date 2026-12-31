import { defineComponent, nextTick, onBeforeUnmount, onMounted, ref, Teleport, watch } from 'vue';
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router';
import { ArrowLeft } from '@lucide/vue';
import { notifyError } from './tips';

interface EditorOptions {
    ready: () => boolean;
    active: () => boolean;
    busy: () => boolean;
    detail?: (id: string, parent: string, section: string) => boolean;
    open?: (id: string, parent: string, section: string) => boolean;
    close: () => void;
}

// Keep the list component mounted so filters, pagination and unsaved search text survive Back.
export function useEditorRoute(options: EditorOptions) {
    const route = useRoute();
    const router = useRouter();
    const recordRoute = route.matched.at(-1);
    let opened = '';
    const canLeave = () => !options.active() || !options.busy();
    onBeforeRouteLeave(canLeave);
    onBeforeRouteUpdate(canLeave);

    function leave() {
        const query = { ...route.query };
        delete query.form;
        delete query.record;
        delete query.parent;
        delete query.section;
        const list = { path: route.path, query, hash: route.hash };
        if (window.history.state?.back === router.resolve(list).fullPath) router.back();
        else void router.replace(list);
    }

    watch([() => route.fullPath, options.ready], ([url, ready]) => {
        if (route.matched.at(-1) !== recordRoute || opened === url) return;
        if (opened) {
            opened = '';
            options.close();
        }
        if (!route.query.form || !ready) return;
        const { form, record, parent, section } = route.query;
        const id = typeof record === 'string' ? record : '';
        const parentId = typeof parent === 'string' ? parent : '';
        const accepted = form === 'detail'
            ? id && options.detail?.(id, parentId, typeof section === 'string' ? section : '')
            : (form === 'new' && !record || form === 'edit' && id) &&
                options.open?.(id, parentId, typeof section === 'string' ? section : '');
        if (accepted) {
            opened = url;
        } else {
            notifyError('当前列表中找不到该记录，或没有操作权限');
            void router.replace({ path: route.path });
        }
    }, { immediate: true });

    watch(options.active, active => {
        if (!active && opened && route.fullPath === opened) {
            opened = '';
            leave();
        }
    });
    const edit = (record?: string | number, parent?: string, section?: string) => router.push({
        path: route.path, hash: route.hash,
        query: { ...route.query, form: record == null ? 'new' : 'edit', record: record?.toString(), parent, section },
    });
    const detailTo = (record: string | number, parent?: string, section?: string) => ({
        path: route.path, hash: route.hash, query: { ...route.query, form: 'detail', record: String(record), parent, section },
    });
    return Object.assign(edit, { detailTo, detail: (...args: Parameters<typeof detailTo>) => router.push(detailTo(...args)) });
}

export const EditorPage = defineComponent((props: {
    title: string; busy?: boolean; onClose: () => void;
}, { slots }) => {
    const route = useRoute();
    const heading = ref<HTMLElement>();
    const path = location.pathname;
    const scroll = window.scrollY;
    onMounted(() => {
        window.scrollTo(0, 0);
        heading.value?.focus({ preventScroll: true });
    });
    onBeforeUnmount(() => {
        void nextTick(() => {
            if (location.pathname === path && !document.querySelector('.editor-page')) window.scrollTo(0, scroll);
        });
    });
    return () => <Teleport to="#editor-root">
        <section class="editor-page ui-panel" data-form={route.query.form} aria-label={props.title} aria-busy={props.busy}>
            <header class="editor-heading">
                <button class="ui-button ui-button--secondary editor-back" type="button" aria-label="返回列表" title="返回列表" disabled={props.busy} onClick={props.onClose}>
                    <ArrowLeft size={16} aria-hidden="true" />
                </button>
                <h1 tabindex={-1} ref={heading}>{props.title}</h1>
            </header>
            <div class="editor-body">{slots.default?.()}</div>
            {route.query.form !== 'detail' && <footer class="editor-actions">
                <button type="button" class="ui-button ui-button--secondary" disabled={props.busy} onClick={props.onClose}>取消</button>
                {slots.footer?.()}
            </footer>}
        </section>
    </Teleport>;
}, { name: 'EditorPage', props: ['title', 'busy', 'onClose'] });
