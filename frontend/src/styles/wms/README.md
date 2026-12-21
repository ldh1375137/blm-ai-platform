# WMS 样式副本

来源：`C:/IdeaProject/wms-web` 当前本地工作区，Arco Design Vue **2.56.2**。

- `arco.css`：逐字节复制其 `node_modules/@arco-design/web-vue/dist/arco.css`，包含主题变量、字体栈、按钮、表单、菜单、表格、弹窗等样式；保留原文件及其许可注释。
- `global.less`：逐字节复制 WMS 的 `src/assets/style/global.less`；`global.css` 是其 Less 编译结果。
- `menu.less`：提取 WMS `src/components/menu/index.vue` 的 scoped 样式；`menu.css` 仅转换 Vue 深度选择器及 中台对应类名，限定在中台侧栏内。
- `components.css`：从上述 Arco CSS 提取当前控件涉及的规则，仅转换选择器，声明值沿用源文件。无需在页面逐个维护复制值。
- `sources.json`：记录源文件位置、Arco版本及SHA-256，便于确认原始副本一致性。

Vue 3 组件继续使用 `ui-*` 和 `app-*` 类名；原生输入/下拉框、HTML表格及dialog与Vue组件DOM的差异集中在 `../wms-bridge.css`。菜单字号与 WMS 一致为14px；分组悬停仅映射到标题，避免整个展开容器的背景透过子项间距形成灰条。保留原生表单提交、校验、键盘操作、弹窗焦点与移动端布局。

支持 `appearance: base-select` 的浏览器会同时使用复制的选项与弹出层样式；其他浏览器保留原生选项弹层，选择框本身仍使用WMS样式。中台使用独立安装的Vue 3运行时，不复制WMS品牌、用户数据和业务逻辑；样式同步本身不安装依赖。

同步方式（需要本机WMS已安装其现有依赖）：在frontend运行 `npm run styles:sync:wms -- C:/IdeaProject/wms-web`。脚本使用参考工程已有Less/PostCSS编译，日常中台启动和构建只使用已提交的CSS副本，不依赖WMS路径。

Arco Design由ArcoDesign Team发布，包声明MIT许可，原许可入口：https://github.com/arco-design/arco-design-vue/blob/main/LICENSE 。复制的Arco样式同时包含normalize.css的原始MIT许可标注。WMS公共业务样式来自用户指定的本地参考工程。
