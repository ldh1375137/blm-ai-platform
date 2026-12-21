import { createApp } from 'vue';
import { App } from './app';
import { AuthProvider } from './auth';
import { initialChecked, initialValue } from './lib/forms';
import { router } from './router';
import './styles.css';

const app = createApp(() => <AuthProvider><App /></AuthProvider>);
app.directive('initialValue', initialValue);
app.directive('initialChecked', initialChecked);
app.use(router);
app.mount('#root');
