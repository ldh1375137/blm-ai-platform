import { createApp } from 'vue';
import { notifyError, notifySuccess } from './components/tips';
import { App } from './app';
import { AuthProvider } from './auth';
import { initialChecked, initialValue } from './lib/forms';
import { router } from './router';
import './styles.css';

const app = createApp(() => <AuthProvider><App /></AuthProvider>);
app.directive('initialValue', initialValue);
app.directive('initialChecked', initialChecked);
app.use(router);
// One submit can emit an invalid event for every required field.
let reportingInvalid = false;
document.addEventListener('invalid', event => {
    const field = event.target;
    if (!(field instanceof HTMLInputElement || field instanceof HTMLSelectElement || field instanceof HTMLTextAreaElement)) return;
    event.preventDefault();
    if (reportingInvalid) return;
    reportingInvalid = true;
    field.focus();
    notifyError(field.validationMessage || '请检查表单内容');
    window.setTimeout(() => { reportingInvalid = false; }, 0);
}, true);
app.mount('#root');
try {
    if (sessionStorage.getItem('blm:feishu-login')) {
        sessionStorage.removeItem('blm:feishu-login');
        notifySuccess('登录成功');
    }
} catch { /* Storage may be disabled by the browser. */ }
