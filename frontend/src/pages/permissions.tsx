import { computed, defineComponent, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { RouterLink, useRoute } from 'vue-router';
import { useAuth } from '../auth';
import { Button, DetailLink, ErrorNotice, Field, FilterActions, Modal, PasswordField, PageHeader, Panel } from '../components/ui';
import { FeishuQrLogin } from '../components/feishu-qr-login';
import { api, can, canResource, permissionRead, permissionSave, type ResourceScope } from '../lib/api';
import { requestKey } from '../lib/request-key';
import { shanghaiTime, endOfDay } from '../components/model-access';

interface Catalog {
    permissions: { code:string;name:string }[]; actions:Record<string,string[]>;
    resource_access:ResourceScope[]; sources:{ permission:string;source:string;id?:string;valid_until?:string }[];
    roles:{id:string;name:string}[];delegable_scopes:ResourceScope[];
}
interface RecordItem {
    id:string;kind:string;status:number;version:number;name?:string;resources?:ResourceScope[];payload?:object;details?:object;reason?:string;
    target_user_id?:string;valid_until?:string;decision_note?:string;action?:string;actor?:string;created_at?:string;
}
interface ResourceItem {resource_type:string;resource_id:string;name:string;environment:number;status:number}
const kinds:Record<string,string>={permission:'个人能力',resource:'资源动作',roles:'分配角色',role_definition:'角色能力变更',delegation:'管理员委派',log_scope:'日志范围',access_group:'访问组'};
const statuses:Record<number,string>={0:'已撤销',1:'待审批 / 有效',2:'已批准',3:'已驳回',4:'已撤回',5:'已到期'};
const ids=(text:FormDataEntryValue|null)=>String(text??'').split(/[,，\s]+/).filter(Boolean);

export const PermissionsPage=defineComponent(()=>{
    const auth=useAuth(),route=useRoute();
    const tab=ref('requests'),page=ref(1),total=ref(0),query=ref('');
    const catalog=ref<Catalog|null>(null),resources=ref<ResourceItem[]>([]),records=ref<RecordItem[]>([]);
    const loading=ref(false),busy=ref(false),error=shallowRef<unknown>(null),modalError=shallowRef<unknown>(null),notice=ref('');
    const modal=ref<'apply'|'decide'|'revoke'|'stepup'|'register'|'cancel'|'disable_group'|'detail'|null>(null),selected=ref<RecordItem|null>(null);
    const kind=ref('permission'),type=ref('connector'),resourceKey=ref(''),selectedResource=computed(()=>resources.value.find(v=>`${v.resource_type}:${v.resource_id}:${v.environment}`===resourceKey.value));
    let controller:AbortController|undefined;
    const command=ref(requestKey());
    function search(value: string) {
        if (query.value === value && page.value === 1) void load();
        else { query.value = value; page.value = 1; }
    }
    async function load(){
        controller?.abort();controller=new AbortController();const current=controller;
        loading.value=true;error.value=null;
        try {
            catalog.value=await permissionRead<Catalog>('catalog',current.signal);
            if(tab.value==='resources'){
                const data=await permissionRead<{items:ResourceItem[];total:number}>(`resources?page=${page.value}&query=${encodeURIComponent(query.value)}`,current.signal);
                if(!current.signal.aborted){resources.value=data.items;total.value=data.total;}
            }else{
                const path=tab.value==='groups'?`groups?page=${page.value}`:tab.value==='grants'?`grants?page=${page.value}&target_user_id=${encodeURIComponent(query.value||auth.user?.id||'')}`:tab.value==='logs'?`logs?page=${page.value}&action=${encodeURIComponent(query.value)}`:`requests?page=${page.value}&pending=${tab.value==='pending'}${query.value ? `&target_user_id=${encodeURIComponent(query.value)}` : ''}`;
                const data=await permissionRead<{items:RecordItem[];total?:number}>(path,current.signal);
                if(!current.signal.aborted){records.value=data.items;total.value=data.total??data.items.length;}
            }
        }catch(failure){if(!current.signal.aborted)error.value=failure;}
        finally{if(!current.signal.aborted)loading.value=false;}
    }
    watch([tab,page,query],()=>void load(),{immediate:true});onBeforeUnmount(()=>controller?.abort());
    function open(next:typeof modal.value,item?:RecordItem){modal.value=next;selected.value=item??null;modalError.value=null;command.value=requestKey();}
    async function action(work:()=>Promise<unknown>,message:string){
        busy.value=true;modalError.value=null;
        try{await work();notice.value=message;modal.value=null;auth.user=await api.me();await load();}
        catch(failure){if(modal.value)modalError.value=failure;else error.value=failure;}finally{busy.value=false;}
    }
    async function apply(event:SubmitEvent){
        event.preventDefault();const form=new FormData(event.currentTarget as HTMLFormElement);
        let payload:object;
        if(kind.value==='permission')payload={permission:String(form.get('permission'))};
        else if(kind.value==='resource'){
            const item=selectedResource.value;if(!item){modalError.value=new Error('请先查询并选择资源');return;}
            payload={resource_type:item.resource_type,resource_id:item.resource_id,environment:item.environment,action:String(form.get('action'))};
        }else if(kind.value==='roles')payload={role_ids:ids(form.get('roles'))};
        else if(kind.value==='role_definition')payload={role_id:String(form.get('role_id')),permissions:ids(form.get('permissions'))};
        else if(kind.value==='delegation')payload={subjects:ids(form.get('subjects')),departments:ids(form.get('departments')),roles:ids(form.get('roles')),permissions:ids(form.get('permissions')),resources:form.getAll('delegated_scopes').map(v=>catalog.value!.delegable_scopes[Number(v)]).map(({resource_type,resource_id,environment,action})=>({resource_type,resource_id,environment,action}))};
        else if(kind.value==='log_scope')payload={data_kind:String(form.get('data_kind')),users:ids(form.get('subjects')),departments:ids(form.get('departments'))};
        else payload={name:String(form.get('name')),resources:[...(catalog.value?.resource_access.filter(v=>ids(form.get('sources')).includes(v.source_id??'')).map(({resource_type,resource_id,environment,action})=>({resource_type,resource_id,environment,action}))??[]),...ids(form.get('model_ids')).map(id=>({resource_type:'model',resource_id:id,environment:auth.user!.environment,action:'invoke'}))]};
        await action(()=>permissionSave('requests',{kind:kind.value,target_user_id:String(form.get('target')),payload,
            valid_until:endOfDay(String(form.get('until'))),reason:String(form.get('reason')),request_key:command.value}),'申请已提交，审批后生效。');
    }
    async function searchResources(event:SubmitEvent){
        event.preventDefault();const form=new FormData(event.currentTarget as HTMLFormElement);busy.value=true;modalError.value=null;
        try{const data=await permissionRead<{items:ResourceItem[];total:number}>(`resources?page=${Number(form.get('resource_page')||1)}&query=${encodeURIComponent(String(form.get('name')||''))}`);resources.value=data.items;notice.value=`匹配资源共${data.total}条，每页20条`;}
        catch(failure){modalError.value=failure;}finally{busy.value=false;}
    }
    return ()=><>
        <PageHeader eyebrow="ACCESS" title="权限中心" action={<div class="flex flex-wrap gap-2"><Button onClick={()=>open('apply')}>申请授权</Button><Button variant="secondary" onClick={()=>open('stepup')}>敏感操作确认</Button>{can(auth.user,'mcp:edit')&&<Button variant="secondary" onClick={()=>open('register')}>补录权限</Button>}</div>}/>
        <ErrorNotice error={error.value}/>{notice.value&&<p role="status" class="mb-3 text-sm">{notice.value}</p>}
        <Panel><div class="flex flex-wrap items-center gap-2 border-b border-line p-3">
            {Object.entries({requests:'我的申请',...(can(auth.user,'admin:approval:decide')?{pending:'待我审批'}:{}),grants:'授权来源',resources:'资源目录',...(can(auth.user,'key:manage')?{groups:'访问组'}:{}),...(can(auth.user,'log:metadata:read')?{logs:'修改日志'}:{})}).map(([value,label])=><Button key={value} variant={tab.value===value?'primary':'secondary'} onClick={()=>{tab.value=value;page.value=1;query.value='';}}>{label}</Button>)}
            <Button variant="ghost" disabled={loading.value} onClick={()=>void load()}>刷新</Button>
        </div>
        {tab.value!=='groups'&&<form key={tab.value} class="system-filter-bar" onSubmit={event=>{
            event.preventDefault(); search(String(new FormData(event.currentTarget as HTMLFormElement).get('query')||'').trim());
        }} onReset={()=>search('')}>
            <label>{tab.value==='resources'?'资源名称前缀':tab.value==='logs'?'动作前缀':tab.value==='grants'?'用户 ID（留空为本人）':'目标用户 ID'}
                <input class="ui-input" name="query" maxlength={tab.value==='resources'?100:tab.value==='logs'?128:19}
                    pattern={['requests','pending','grants'].includes(tab.value)?'[1-9][0-9]{0,18}':undefined}/>
            </label>
            <FilterActions disabled={loading.value}/>
        </form>}
        <div class="table-scroll"><table class="ui-table min-w-[800px]"><thead><tr>{(tab.value==='resources'?['资源名称','类型 / ID','环境','状态']:['类型 / 动作','目标','内容摘要','状态','有效期 / 时间',...(tab.value==='logs'?[]:['操作'])]).map(v=><th key={v}>{v}</th>)}</tr></thead><tbody>
            {tab.value==='resources'?resources.value.map(v=><tr key={`${v.resource_type}:${v.resource_id}:${v.environment}`}><td>{v.name}</td><td>{v.resource_type} / {v.resource_id}</td><td>{v.environment}</td><td>{v.status?'启用':'停用'}</td></tr>):records.value.map(v=><tr key={v.id}><td><DetailLink onClick={()=>open('detail',v)}>{v.name||kinds[v.kind]||v.action||v.kind||v.id}</DetailLink></td><td>{v.target_user_id||v.actor||v.id}</td><td class="max-w-[420px]">{v.reason||v.decision_note||'—'}</td><td>{statuses[v.status]??'已记录'}</td><td>{v.valid_until?shanghaiTime(v.valid_until):v.created_at?shanghaiTime(v.created_at):'—'}</td>{tab.value!=='logs'&&<td class="table-action">{tab.value==='groups'&&v.status===1&&can(auth.user,'access:manage')&&<Button variant="ghost" onClick={()=>open('disable_group',v)}>停用</Button>}{tab.value==='requests'&&v.status===1&&<Button variant="ghost" onClick={()=>open('cancel',v)}>撤回</Button>}{tab.value==='pending'&&<Button variant="ghost" onClick={()=>open('decide',v)}>审批</Button>}{tab.value==='grants'&&v.status===1&&can(auth.user,'access:manage')&&<Button variant="ghost" onClick={()=>open('revoke',v)}>回收</Button>}</td>}</tr>)}
        </tbody></table></div><div class="table-pagination"><span>{loading.value?'读取中…':`共 ${total.value} 条 · 第 ${page.value} 页`}</span><div class="flex gap-2"><Button variant="secondary" disabled={loading.value||page.value===1} onClick={()=>page.value--}>上一页</Button><Button variant="secondary" disabled={loading.value||page.value*20>=total.value} onClick={()=>page.value++}>下一页</Button></div></div></Panel>
        {modal.value&&<Modal title={{apply:'申请授权',decide:'独立审批',revoke:'回收授权',stepup:'敏感操作确认',register:'补录 MCP 服务权限',cancel:'撤回申请',disable_group:'停用访问组',detail:'记录详情'}[modal.value]} busy={busy.value} error={modalError.value} onClose={()=>modal.value=null}>
            {modal.value==='detail'?<pre class="whitespace-pre-wrap break-all text-xs">{JSON.stringify(selected.value?.payload??selected.value?.details??selected.value?.resources??{},null,2)}</pre>:modal.value==='cancel'?<><p class="mb-4">撤回后需重新提交申请。</p><Button busy={busy.value} onClick={()=>void action(()=>permissionSave(`requests/${selected.value!.id}/cancel`,{version:selected.value!.version}),'申请已撤回。')}>确认撤回</Button></>:modal.value==='disable_group'?<><p class="mb-4">停用后关联Key的后续模型调用将被拒绝。</p><Button busy={busy.value} onClick={()=>void action(()=>permissionSave(`groups/${selected.value!.id}/disable`,{version:selected.value!.version,status:0}),'访问组已停用。')}>确认停用</Button></>:modal.value==='stepup'?<><p class="mb-3 text-sm">本人飞书扫码确认后五分钟内允许敏感审批；不替代独立审批和可授予范围校验。</p><FeishuQrLogin returnTo="/permissions" purpose="key_reveal" onVerified={proof=>void action(()=>permissionSave('step-up',{proof}),'本人身份已确认，有效五分钟。')}/>{auth.user?.environment===1&&<form class="mt-4 space-y-3 border-t border-line pt-4" onSubmit={event=>{event.preventDefault();const form=event.currentTarget as HTMLFormElement;const password=String(new FormData(form).get('password')??'');form.reset();void action(()=>permissionSave('step-up/local-password',{password}),'本地身份已确认，有效五分钟。');}}><PasswordField label="本地账号密码再次确认" name="password" required autocomplete="current-password" hint="仅本地环境支持；不替代独立审批。"/><Button type="submit" busy={busy.value}>确认本人身份</Button></form>}</>:modal.value==='apply'?<div class="space-y-4">
                <label class="block"><span class="ui-field-label">申请类型</span><select class="ui-select" value={kind.value} onChange={event=>kind.value=(event.target as HTMLSelectElement).value}>{Object.entries(kinds).map(([k,v])=><option value={k}>{v}</option>)}</select></label>
                {kind.value==='resource'&&<form onSubmit={event=>void searchResources(event)} class="flex flex-wrap items-end gap-2"><Field label="资源名称前缀" name="name"/><Field label="页码" name="resource_page" type="number" min="1" defaultValue="1"/><Button type="submit" disabled={busy.value}>查询资源</Button></form>}
                <form onSubmit={event=>void apply(event)} class="space-y-4"><fieldset class="space-y-4" disabled={busy.value}>
                    <Field label="目标用户ID" name="target" defaultValue={String(route.query.target||auth.user?.id||'')} required/>
                    {kind.value==='permission'&&<label class="block"><span class="ui-field-label">能力</span><select name="permission" class="ui-select">{catalog.value?.permissions.map(v=><option value={v.code}>{v.name}（{v.code}）</option>)}</select></label>}
                    {kind.value==='resource'&&<><label class="block"><span class="ui-field-label">资源</span><select class="ui-select" value={resourceKey.value} onChange={event=>{resourceKey.value=(event.target as HTMLSelectElement).value;type.value=selectedResource.value?.resource_type||'connector';}}><option value="">请选择</option>{resources.value.map(v=><option value={`${v.resource_type}:${v.resource_id}:${v.environment}`}>{v.name} · {v.resource_type} · 环境{v.environment}</option>)}</select></label><label class="block"><span class="ui-field-label">动作</span><select class="ui-select" name="action">{catalog.value?.actions[type.value]?.map(v=><option value={v}>{v}</option>)}</select></label></>}
                    {kind.value==='roles'&&<Field label="角色ID" name="roles" required hint={catalog.value?.roles.map(v=>`${v.name}=${v.id}`).join('；')+'；本次仅授予所选角色，不替换其他角色。'}/>}
                    {kind.value==='role_definition'&&<><label class="block"><span class="ui-field-label">角色</span><select name="role_id" class="ui-select">{catalog.value?.roles.map(v=><option value={v.id}>{v.name}</option>)}</select></label><Field label="完整能力列表" name="permissions" hint="逗号分隔；批准后替换该角色能力。根管理员独立审批，审批人不得持有目标角色。"/></>}
                    {(kind.value==='delegation'||kind.value==='log_scope')&&<><Field label="用户ID范围" name="subjects" hint="逗号分隔，不能使用*"/><Field label="部门ID范围" name="departments" hint="仅明确部门，不隐含下级部门"/></>}
                    {kind.value==='delegation'&&<><Field label="可分配角色ID" name="roles"/><Field label="可授予能力码" name="permissions" hint="逗号分隔；仅允许在当前管理边界内授予。"/><fieldset class="space-y-2"><legend class="ui-field-label">可转授的资源动作</legend>{catalog.value?.delegable_scopes.map((v,i)=><label class="flex gap-2 text-sm"><input type="checkbox" name="delegated_scopes" value={i}/>{v.resource_type} / {v.resource_id} / 环境{v.environment} / {v.action}</label>)}</fieldset></>}
                    {kind.value==='log_scope'&&<label class="block"><span class="ui-field-label">数据类型</span><select name="data_kind" class="ui-select">{['metadata','content','cost','export'].map(v=><option value={v}>{v}</option>)}</select></label>}
                    {kind.value==='access_group'&&<><Field label="组名称" name="name" required/><Field label="允许模型ID" name="model_ids" hint="逻辑模型ID，逗号分隔；空列表不允许模型调用，仍需本人模型订阅。"/><Field label="本人资源授权来源ID" name="sources" hint="可选，逗号分隔；资源动作不替代持有人的实际授权。"/></>}
                    <Field label="有效期至" name="until" type="date" required/><Field label="申请原因" name="reason" required maxlength={300}/><Button type="submit" busy={busy.value}>提交申请</Button>
                </fieldset></form></div>:modal.value==='decide'?<form class="space-y-4" onSubmit={event=>{event.preventDefault();const form=new FormData(event.currentTarget as HTMLFormElement);void action(()=>permissionSave(`requests/${selected.value!.id}/decide`,{version:selected.value!.version,approve:form.get('decision')==='approve',reason:String(form.get('reason'))}),'审批已记录。');}}><pre class="whitespace-pre-wrap break-all text-xs">{JSON.stringify(selected.value?.payload,null,2)}</pre><select class="ui-select" name="decision"><option value="approve">批准</option><option value="reject">驳回</option></select><Field label="审批意见" name="reason" required maxlength={300}/><Button type="submit" busy={busy.value}>提交决定</Button></form>:modal.value==='revoke'?<><p class="mb-4">回收后阻断后续授权检查，保留原授权和日志。</p><Button busy={busy.value} onClick={()=>void action(()=>permissionSave(`revoke/${selected.value!.kind}/${selected.value!.id}`,{}),'授权已回收。')}>确认回收</Button></>:<form class="space-y-4" onSubmit={event=>{event.preventDefault();const form=new FormData(event.currentTarget as HTMLFormElement);void action(()=>permissionSave('resources/mcp-server',{server_id:String(form.get('server_id'))}),'权限配置已补录。');}}><Field label="已保存的MCP服务ID" name="server_id" required/><Button type="submit" busy={busy.value}>核对并保存</Button></form>}
        </Modal>}
    </>;
},{name:'PermissionsPage'});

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
    async function save(event:SubmitEvent){event.preventDefault();const form=new FormData(event.currentTarget as HTMLFormElement);busy.value=true;modalError.value=null;
        try {
            const item=selected.value;
            if(!item)await permissionSave(path(),{name:String(form.get('name')),code:String(form.get('code')),purpose:String(form.get('purpose')||'')});
            else if(editingProfile.value)await permissionSave(`applications/${item.id}/profile`,{
                version:item.version,name:String(form.get('name')),purpose:String(form.get('purpose')||'')});
            else await permissionSave(`${path()}/${item.id}/status`,{version:item.version,status:item.status?0:1});
            dialog.value=false;auth.user=await api.me();await load();
        }
        catch(failure){modalError.value=failure;}finally{busy.value=false;}}
    return ()=><><PageHeader eyebrow="ACCESS" title={props.connections?'业务连接':'应用接入'} action={!props.connections&&can(auth.user,'app:create')?<Button onClick={()=>{selected.value=null;editingProfile.value=false;modalError.value=null;dialog.value=true;}}>新增</Button>:undefined}/><ErrorNotice error={error.value}/><Panel><form class="system-filter-bar" onSubmit={event=>{event.preventDefault();query.value=String(new FormData(event.currentTarget as HTMLFormElement).get('query')||'').trim();page.value=1;}} onReset={()=>{query.value='';page.value=1;}}><label>名称前缀<input class="ui-input" name="query" maxlength={100}/></label><FilterActions disabled={loading.value}/></form><div class="table-scroll"><table class="ui-table"><thead><tr>{['序号','名称','编码 / 系统','状态','操作'].map(v=><th key={v}>{v}</th>)}</tr></thead><tbody>{items.value.map((v,i)=><tr key={v.id}><td>{(page.value-1)*20+i+1}</td><td>{v.name}{v.purpose&&<div class="text-muted">{v.purpose}</div>}</td><td>{v.code||v.system} <span class="text-muted">{v.id}</span></td><td>{v.status?'启用':'停用'}</td><td class="table-action">{!props.connections&&can(auth.user,'key:manage')&&canResource(auth.user,'app',v.id,'key_manage')&&<RouterLink to={`/client-applications/${v.id}/keys`} class="text-brand">Key管理</RouterLink>}<Button variant="ghost" disabled={!can(auth.user,props.connections?'connector:edit':'app:edit')||!canResource(auth.user,props.connections?'connector':'app',v.id,props.connections?'edit_connection':'edit')} onClick={()=>{selected.value=v;editingProfile.value=false;modalError.value=null;dialog.value=true;}}>{v.status?'停用':'启用'}</Button>{!props.connections&&can(auth.user,'app:edit')&&canResource(auth.user,'app',v.id,'edit')&&<Button variant="ghost" onClick={()=>{selected.value=v;editingProfile.value=true;modalError.value=null;dialog.value=true;}}>编辑</Button>}</td></tr>)}</tbody></table></div>{!items.value.length&&<p class="p-4 text-muted">{loading.value?'读取中…':'暂无有权查看的资源'}</p>}<div class="table-pagination"><span>共{total.value}条 · 第{page.value}页</span><div class="flex gap-2"><Button variant="secondary" disabled={loading.value||page.value===1} onClick={()=>page.value--}>上一页</Button><Button variant="secondary" disabled={loading.value||page.value*20>=total.value} onClick={()=>page.value++}>下一页</Button></div></div></Panel>{dialog.value&&<Modal title={editingProfile.value?'编辑应用':selected.value?'确认状态变更':'新增'} busy={busy.value} error={modalError.value} onClose={()=>dialog.value=false}><form onSubmit={event=>void save(event)} class="space-y-4">{selected.value&&!editingProfile.value?<p>{selected.value.status?'停用':'启用'}“{selected.value.name}”？后续调用会重新检查状态。</p>:<>
        <Field label="应用名称" name="name" required maxlength={100} defaultValue={selected.value?.name}/>
        {!selected.value&&<Field label="应用编码" name="code" required pattern="[a-z][a-z0-9_-]*"/>}
        <Field label="调用用途" name="purpose" maxlength={300} defaultValue={selected.value?.purpose}/>
    </>}<Button type="submit" busy={busy.value}>确认</Button></form></Modal>}</>;
},{name:'GovernedResourcesPage',props:['connections']});
