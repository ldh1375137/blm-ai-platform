import { defineComponent } from 'vue';

export const Brand = defineComponent(() => {

    return () => {
        return <span class="app-brand">
        <img src="/blm-logo.svg" alt="BLM" width="32" height="32" />
        <span>BLM-AI</span>
    </span>;
    };
}, { name: 'Brand', inheritAttrs: false });
