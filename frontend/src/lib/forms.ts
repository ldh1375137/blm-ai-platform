import type { ObjectDirective } from 'vue';

// 未受控表单只在挂载时设置初值，后续页面刷新不覆盖用户输入，form.reset() 恢复初值
export const initialValue: ObjectDirective<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement, unknown> = {
    mounted(element, { value }) {
        if (value === undefined) return;
        const text = String(value ?? '');
        if (element instanceof HTMLSelectElement) {
            for (const option of element.options) option.defaultSelected = option.value === text;
        } else {
            element.defaultValue = text;
        }
        element.value = text;
    },
};

export const initialChecked: ObjectDirective<HTMLInputElement, boolean | undefined> = {
    mounted(element, { value }) {
        element.defaultChecked = Boolean(value);
        element.checked = Boolean(value);
    },
};
