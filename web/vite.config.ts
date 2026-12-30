import tailwindcss from '@tailwindcss/vite';
import vueJsx from '@vitejs/plugin-vue-jsx';
import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
    const env = loadEnv(mode, process.cwd(), 'BLM_');
    const targets = {
        auth: env.BLM_AUTH_TARGET || 'http://127.0.0.1:9001',
        platform: env.BLM_PLATFORM_TARGET || 'http://127.0.0.1:9000',
        mcp: env.BLM_MCP_TARGET || 'http://127.0.0.1:9002',
        business: env.BLM_BUSINESS_TARGET || 'http://127.0.0.1:9004',
    };

    return {
        plugins: [vueJsx(), tailwindcss()],
        server: {
            host: '192.168.2.235',
            port: 5137,
            strictPort: true,
            proxy: {
                '^/api/v1/mcp(?:[/?]|$)': { target: targets.platform, changeOrigin: false },
                '^/api/v1/chat(?:[/?]|$)': { target: targets.platform, changeOrigin: false },
                '^/api/v1/skills(?:[/?]|$)': { target: targets.platform, changeOrigin: false },
                '^/api/v1/agents(?:[/?]|$)': { target: targets.platform, changeOrigin: false },
                '^/v1(?:[/?]|$)': { target: targets.platform, changeOrigin: false },
                '^/api/v1/(?:virtual-key|application-keys|model-usage|department/model-usage|budget-currency)(?:[/?]|$)': { target: targets.platform, changeOrigin: false },
                '^/api/v1/admin/(?:virtual-keys|invocation-budgets|invocation-prices|model-usage)(?:[/?]|$)': { target: targets.platform, changeOrigin: false },
                '^/api/v1/(?:model-catalog|model-applications|model-grants)(?:[/?]|$)': { target: targets.platform, changeOrigin: false },
                '^/api/v1/admin/(?:model-products|model-deployments|company-model-budgets|model-applications|model-grants)(?:[/?]|$)': { target: targets.platform, changeOrigin: false },
                '^/api/v1/admin/deepseek(?:/|$)': { target: targets.platform, changeOrigin: false },
                '^/api/v1/admin/qwen(?:/|$)': { target: targets.platform, changeOrigin: false },
                // 保留浏览器 Host，使后端同源 Origin 校验与 Cookie 均沿用前端来源
                '^/api/v1(?:/|$)': { target: targets.auth, changeOrigin: false },
                ...Object.fromEntries(Object.entries(targets).map(([name, target]) => [
                    `^/services/${name}/(?:healthz|readyz)$`,
                    { target, changeOrigin: false, rewrite: (path: string) => path.replace(`/services/${name}`, '') },
                ])),
            },
        },
    };
});
