import { defineComponent, watch } from 'vue';
import { useRouter } from 'vue-router';

export const Redirect = defineComponent((props: { to: string }) => {
    const router = useRouter();
    watch(() => props.to, to => { void router.replace(to); }, { immediate: true });
    return () => null;
}, { name: 'Redirect', props: ['to'] });
