import { useEditorRoute } from '../components/editor-page';
import { notifySuccess } from '../components/tips';
import { AccessPagination, PAGE_SIZE } from '../components/model-access';
import { defineComponent, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { RouterLink } from 'vue-router';
import { useAuth } from '../auth';
import { Badge, DetailLink, SelectValue, Button, ErrorNotice, Field, FilterActions, Modal, PageHeader, Panel } from '../components/ui';
import { api, can, canResource, permissionRead, permissionSave, systemRead, systemSave, deleteOperation } from '../lib/api';

interface Operation {
    id:string; code:string; name:string; menu_id:string; menu_name:string|null; remark:string;
    status:number; version:number; builtin:number; protected:boolean;
}
interface ResourcePage {
    items:Operation[]; total:number; menus:{id:string;name:string}[];
}

export const ResourcesPage = defineComponent(() => {
    const auth = useAuth();
    const data = ref<ResourcePage>();
    const error = shallowRef<unknown>();
    const modalError = shallowRef<unknown>();
    const dialog = ref<'新增'|'编辑'|'详情'|'启用'|'停用'|'删除'>();
    const selected = ref<Operation>();
    const busy = ref(false);
    const loading = ref(false);
    const keyword = ref('');
    const menu = ref('');
    const status = ref('');
    const filters = ref('');
    const page = ref(1);
    const refresh = ref(0);
    const scroll = ref<HTMLDivElement>();
    watch([page, filters, refresh], async (_, __, cleanup) => {
        const controller = new AbortController();
        cleanup(() => controller.abort());
        loading.value = true;
        error.value = null;
        scroll.value?.scrollTo(0,0);
        try {
            const result = await systemRead<ResourcePage>(`resources?page=${page.value}&${filters.value}`, controller.signal);
            if (controller.signal.aborted) return;
            data.value = result;
            if (page.value > 1 && !result.items.length) page.value = Math.max(1,Math.ceil(result.total/PAGE_SIZE));
        } catch (reason) {
            if (!controller.signal.aborted) error.value = reason;
        } finally {
            if (!controller.signal.aborted) loading.value = false;
        }
    }, {immediate:true});
    function search(reset=false) {
        if (reset) keyword.value = menu.value = status.value = '';
        const params = new URLSearchParams({keyword:keyword.value.trim()});
        if (menu.value) params.set('menu_id',menu.value);
        if (status.value) params.set('status',status.value);
        filters.value = params.toString();
        page.value = 1;
        refresh.value++;
    }
    const resourcePage = useEditorRoute({
        ready: () => !loading.value, active: () => dialog.value === '详情', busy: () => false,
        close() { dialog.value = undefined; },
        detail(id) {
            const row = data.value?.items.find(item => String(item.id) === id);
            if (!row) return false;
            open('详情',row);
            return true;
        },
    });
    function open(mode:typeof dialog.value, row?:Operation) {
        selected.value = row;
        dialog.value = mode;
        modalError.value = null;
    }
    async function save(event:SubmitEvent) {
        event.preventDefault();
        if (busy.value || dialog.value==='详情') return;
        const form = new FormData(event.currentTarget as HTMLFormElement);
        const row = selected.value;
        busy.value = true;
        modalError.value = null;
        try {
            if (dialog.value==='删除' && row) await deleteOperation(row.id,row.version);
            else if (row && (dialog.value==='启用' || dialog.value==='停用')) {
                const {name,code,menu_id,remark,version} = row;
                await systemSave('resources',{name,code,menu_id,remark,version,status:row.status ? 0 : 1},row.id);
            } else {
                await systemSave('resources',{name:form.get('name'),code:row?.code ?? form.get('code'),
                    menu_id:form.get('menu_id'),remark:form.get('remark'),status:row?.status ?? 1,
                    version:row?.version ?? 0},row?.id);
            }
            notifySuccess(dialog.value + '成功');
            dialog.value = undefined;
            if (!row) search(true);
            else refresh.value++;
        } catch (reason) { modalError.value = reason; }
        finally { busy.value = false; }
    }
    return () => <>
        <PageHeader title="资源管理" eyebrow="SYSTEM" action={auth.user?.admin &&
            <Button disabled={!data.value || loading.value} onClick={()=>open('新增')}>新增</Button>}/>
        <ErrorNotice error={error.value}/>
        <Panel class="system-management">
            <form class="system-filter-bar" onSubmit={e=>{e.preventDefault();search();}}
                onReset={e=>{e.preventDefault();search(true);}}>
                <label>关键词<input class="ui-input" placeholder="资源名称或权限标识" maxlength={100} value={keyword.value}
                    onInput={e=>keyword.value=(e.target as HTMLInputElement).value}/></label>
                <label>所属菜单<select class="ui-select" value={menu.value} onChange={e=>menu.value=(e.target as HTMLSelectElement).value}>
                    <SelectValue/><option value="">全部</option><option value="0">未分组</option>
                    {data.value?.menus.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}
                </select></label>
                <label>状态<select class="ui-select" value={status.value} onChange={e=>status.value=(e.target as HTMLSelectElement).value}>
                    <SelectValue/><option value="">全部</option><option value="1">启用</option><option value="0">停用</option>
                </select></label>
                <FilterActions disabled={loading.value}/>
            </form>
            <Panel>
                <div class="table-scroll" ref={scroll} style={{padding:'0',marginTop:'16px'}}>
                    <table class="ui-table">
                        <thead><tr><th class="table-index">序号</th><th>资源名称</th><th>权限标识</th><th>所属菜单</th>
                            <th>类型</th><th>状态</th><th class="table-action">操作</th></tr></thead>
                        <tbody>{!loading.value && !error.value && data.value?.items.map((item,index)=>
                            <tr key={item.id}><td class="table-index">{(page.value-1)*PAGE_SIZE+index+1}</td>
                                <td><DetailLink to={resourcePage.detailTo(item.id)}>{item.name}</DetailLink></td>
                                <td>{item.code}</td><td>{item.menu_name || '未分组'}</td><td>{item.builtin?'内置':'自定义'}</td>
                                <td><Badge tone={item.status?'success':'warning'}>{item.status?'启用':'停用'}</Badge></td>
                                <td class="table-action">{auth.user?.admin ? <>
                                    <Button variant="ghost" onClick={()=>open('编辑',item)}>编辑</Button>
                                    <Button variant="ghost" disabled={item.protected} onClick={()=>open(item.status?'停用':'启用',item)}>{item.status?'停用':'启用'}</Button>
                                    {!item.builtin && <Button variant="ghost" onClick={()=>open('删除',item)}>删除</Button>}
                                </> : <Button variant="ghost" onClick={()=>resourcePage.detail(item.id)}>详情</Button>}</td>
                            </tr>)}</tbody>
                    </table>
                    {(loading.value || !data.value?.items.length) && !error.value && <p role="status" class="system-list-empty">
                        {loading.value?'正在加载…':'暂无匹配的资源'}</p>}
                </div>
                <AccessPagination page={page.value} total={data.value?.total ?? 0} loading={loading.value} onPage={v=>page.value=v}/>
            </Panel>
        </Panel>
        {dialog.value && <Modal page={dialog.value==='详情'} title={dialog.value==='详情'?'资源详情':dialog.value+'资源'} busy={busy.value}
            error={modalError.value} onClose={()=>dialog.value=undefined}>
            <form class="space-y-4" onSubmit={save}>
                {['启用','停用','删除'].includes(dialog.value) ? <p>确认{dialog.value}资源“{selected.value?.name}”？
                    {dialog.value==='停用'?'关联角色将失去该操作权限，重新启用后恢复。':dialog.value==='删除'?'删除后权限标识不可复用。':''}</p> :
                    <fieldset class="space-y-4" disabled={dialog.value==='详情' || busy.value}>
                        <Field label="资源名称" name="name" required maxlength={100} defaultValue={selected.value?.name}/>
                        <Field label="权限标识" name="code" required maxlength={100} readonly={!!selected.value}
                            placeholder="例如 stock:report:read" defaultValue={selected.value?.code}
                            hint="使用小写字母、数字及下划线，以冒号分隔。创建后不可修改。"/>
                        <label class="block"><span class="ui-field-label">所属菜单</span>
                            <select class="ui-select" name="menu_id" required v-initialValue={selected.value?.menu_id ?? ''}>
                                <SelectValue/><option value="" disabled>请选择菜单</option>
                                {selected.value?.menu_id==='0' && <option value="0">未分组</option>}
                                {data.value?.menus.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}
                            </select>
                        </label>
                        <Field label="说明" name="remark" maxlength={500} defaultValue={selected.value?.remark}/>
                        <p>状态　{selected.value?.status===0?'停用':'启用'}</p>
                    </fieldset>}
                {dialog.value!=='详情' && <Button type="submit" busy={busy.value}>
                    {['新增','编辑'].includes(dialog.value)?'保存':'确认'+dialog.value}</Button>}
            </form>
        </Modal>}
    </>;
});

interface ManagedResource {id:string;name:string;code?:string;system?:string;environment?:number;status:number;version:number;purpose?:string}
export const GovernedResourcesPage=defineComponent((props:{connections?:boolean})=>{
    const page=ref(1),total=ref(0),query=ref('');
    const auth=useAuth(),items=ref<ManagedResource[]>([]),error=shallowRef<unknown>(null),busy=ref(false),loading=ref(false);
    const dialog=ref(false),editingProfile=ref(false),selected=ref<ManagedResource|null>(null),modalError=shallowRef<unknown>(null);
    let controller:AbortController|undefined;
    const path=()=>props.connections?'connections':'applications';
    async function load(){controller?.abort();controller=new AbortController();const current=controller;loading.value=true;error.value=null;
        try{const data=await permissionRead<{items:ManagedResource[];total:number}>(`${path()}?page=${page.value}&query=${encodeURIComponent(query.value)}`,current.signal);if(!current.signal.aborted){items.value=data.items;total.value=data.total;}}
        catch(failure){if(!current.signal.aborted)error.value=failure;}finally{if(!current.signal.aborted)loading.value=false;}}
    watch([()=>props.connections,page,query],()=>void load(),{immediate:true});onBeforeUnmount(()=>controller?.abort());
    const viewing = ref(false);
    const resourceEditor = useEditorRoute({
        ready: () => !loading.value, active: () => viewing.value && dialog.value, busy: () => busy.value,
        close() { viewing.value=false; dialog.value=false; selected.value=null; },
        detail(id) {
            const row=items.value.find(item=>item.id===id);
            if(!row)return false;
            selected.value=row;
            modalError.value=null;
            viewing.value=true;
            dialog.value=true;
            return true;
        }
    });
    async function save(event:SubmitEvent){event.preventDefault();if(viewing.value||busy.value)return;const form=new FormData(event.currentTarget as HTMLFormElement);busy.value=true;modalError.value=null;
        try {
            const item=selected.value;
            if(!item)await permissionSave(path(),{name:String(form.get('name')),code:String(form.get('code')),purpose:String(form.get('purpose')||'')});
            else if(editingProfile.value)await permissionSave(`applications/${item.id}/profile`,{
                version:item.version,name:String(form.get('name')),purpose:String(form.get('purpose')||'')});
            else await permissionSave(`${path()}/${item.id}/status`,{version:item.version,status:item.status?0:1});
            notifySuccess('操作成功');dialog.value=false;auth.user=await api.me();await load();
        }
        catch(failure){modalError.value=failure;}finally{busy.value=false;}}
    return ()=><><PageHeader eyebrow="ACCESS" title={props.connections?'业务连接':'应用接入'} action={!props.connections&&can(auth.user,'app:create')?<Button onClick={()=>{selected.value=null;editingProfile.value=false;modalError.value=null;dialog.value=true;}}>新增</Button>:undefined}/><ErrorNotice error={error.value}/><Panel><form class="system-filter-bar" onSubmit={event=>{event.preventDefault();query.value=String(new FormData(event.currentTarget as HTMLFormElement).get('query')||'').trim();page.value=1;}} onReset={()=>{query.value='';page.value=1;}}><label>名称前缀<input class="ui-input" name="query" maxlength={100}/></label><FilterActions disabled={loading.value}/></form><div class="table-scroll"><table class="ui-table"><thead><tr>{['序号','名称','编码 / 系统','状态','操作'].map(v=><th key={v}>{v}</th>)}</tr></thead><tbody>{items.value.map((v,i)=><tr key={v.id}><td>{(page.value-1)*PAGE_SIZE+i+1}</td><td><DetailLink to={resourceEditor.detailTo(v.id)}>{v.name}</DetailLink>{v.purpose&&<div class="text-muted">{v.purpose}</div>}</td><td>{v.code||v.system}</td><td>{v.status?'启用':'停用'}</td><td class="table-action">{!props.connections&&can(auth.user,'key:manage')&&canResource(auth.user,'app',v.id,'key_manage')&&<RouterLink to={`/client-applications/${v.id}/keys`} class="text-brand">Key管理</RouterLink>}<Button variant="ghost" disabled={!can(auth.user,props.connections?'connector:edit':'app:edit')||!canResource(auth.user,props.connections?'connector':'app',v.id,props.connections?'edit_connection':'edit')} onClick={()=>{selected.value=v;editingProfile.value=false;modalError.value=null;dialog.value=true;}}>{v.status?'停用':'启用'}</Button>{!props.connections&&can(auth.user,'app:edit')&&canResource(auth.user,'app',v.id,'edit')&&<Button variant="ghost" onClick={()=>{selected.value=v;editingProfile.value=true;modalError.value=null;dialog.value=true;}}>编辑</Button>}</td></tr>)}</tbody></table></div>{!items.value.length&&<p class="p-4 text-muted">{loading.value?'读取中…':'暂无有权查看的资源'}</p>}<AccessPagination page={page.value} total={total.value} loading={loading.value} onPage={v=>page.value=v}/></Panel>{dialog.value&&<Modal page={viewing.value} title={viewing.value?(props.connections?'业务连接详情':'应用详情'):editingProfile.value?'编辑应用':selected.value?'确认状态变更':'新增'} busy={busy.value} error={modalError.value} onClose={()=>{viewing.value=false;dialog.value=false;selected.value=null;}}><form onSubmit={event=>void save(event)} class="space-y-4">{selected.value&&!viewing.value&&!editingProfile.value?<p>{selected.value.status?'停用':'启用'}“{selected.value.name}”？后续调用会重新检查状态。</p>:<>
        <fieldset disabled={viewing.value || busy.value} class="space-y-4">
        <Field label={props.connections?'连接名称':'应用名称'} name="name" required maxlength={100} defaultValue={selected.value?.name}/>
        {viewing.value ? <Field label={props.connections?'业务系统':'应用编码'} defaultValue={selected.value?.code || selected.value?.system}/> : !selected.value&&<Field label="应用编码" name="code" required pattern="[a-z][a-z0-9_-]*"/>}
        <Field label="调用用途" name="purpose" maxlength={300} defaultValue={selected.value?.purpose}/>
        {viewing.value && <Field label="状态" defaultValue={selected.value?.status?'启用':'停用'}/>}
        </fieldset>
    </>}{!viewing.value && <Button type="submit" busy={busy.value}>确认</Button>}</form></Modal>}</>;
},{name:'GovernedResourcesPage',props:['connections']});
