import { defineComponent, onBeforeUnmount, ref, shallowRef, watch } from 'vue';
import { RouterLink, useRoute } from 'vue-router';
import { useAuth } from '../auth';
import { Button, ErrorNotice, Field, Modal, PageHeader, Panel } from '../components/ui';
import { endOfDay, shanghaiTime } from '../components/model-access';
import { applicationKeyRead, applicationKeySave } from '../lib/api';
import { requestKey } from '../lib/request-key';

interface AppKey {
    id:string; public_id:string; user_id:string; version:number;
    status:'active'|'expired'|'revoked'; valid_until:string; allowed_models:string[]; access_group_id:string;
}

export const ApplicationKeysPage = defineComponent(() => {
    const route=useRoute(),auth=useAuth(),page=ref(1),total=ref(0),items=ref<AppKey[]>([]);
    const loading=ref(false),busy=ref(false),error=shallowRef<unknown>(null),modalError=shallowRef<unknown>(null);
    const modal=ref<'issue'|'revoke'|null>(null),selected=ref<AppKey|null>(null),secret=ref<string|null>(null),notice=ref('');
    const command=shallowRef<object|null>(null);
    let controller:AbortController|undefined;
    async function load() {
        controller?.abort();controller=new AbortController();const current=controller;
        loading.value=true;error.value=null;
        try {
            const data=await applicationKeyRead<{items:AppKey[];total:number}>(`?app_id=${encodeURIComponent(String(route.params.appId))}&page=${page.value}`,current.signal);
            if(!current.signal.aborted){items.value=data.items;total.value=data.total;}
        }catch(failure){if(!current.signal.aborted)error.value=failure;}
        finally{if(!current.signal.aborted)loading.value=false;}
    }
    watch([()=>route.params.appId,page],()=>{secret.value=null;modal.value=null;void load();},{immediate:true});
    onBeforeUnmount(()=>{controller?.abort();secret.value=null;});
    function open(operation:'issue'|'revoke',item:AppKey|null=null) {
        selected.value=item;modal.value=operation;command.value=null;modalError.value=null;secret.value=null;
    }
    async function save(event:SubmitEvent) {
        event.preventDefault();const form=new FormData(event.currentTarget as HTMLFormElement);
        command.value ??= modal.value==='revoke'
            ? {version:selected.value!.version,reason:String(form.get('reason'))}
            : {app_id:String(route.params.appId),key_id:selected.value?.id??'0',version:selected.value?.version??0,
                action:selected.value?'rotate':'issue',request_key:requestKey(),valid_until:endOfDay(String(form.get('until'))),
                allowed_models:String(form.get('models')??'').split(/[,，\s]+/).filter(Boolean),
                access_group_id:String(form.get('group')||'0'),monthly_limit:String(form.get('limit'))};
        busy.value=true;modalError.value=null;
        try {
            const result=await applicationKeySave<{secret?:string|null;replayed?:boolean}>(
                modal.value==='revoke'?`/${selected.value!.id}/revoke`:'',command.value);
            modal.value=null;command.value=null;
            notice.value=result.replayed?'操作已完成；明文不重复返回，遗失请轮换。':'操作已保存。';
            await load();secret.value=result.secret??null;
        }catch(failure){modalError.value=failure;}finally{busy.value=false;}
    }
    return ()=><>
        <PageHeader eyebrow="ACCESS" title="应用Key" description="每个应用可签发多个Key；仍实时检查持有人的模型授权、应用状态与预算。"
            action={<div class="flex gap-2"><RouterLink to="/client-applications" class="ui-button ui-button--secondary">返回应用</RouterLink><Button onClick={()=>open('issue')}>签发Key</Button></div>}/>
        <ErrorNotice error={error.value}/>{notice.value&&<p role="status" class="mb-3 text-sm">{notice.value}</p>}
        <Panel><div class="table-scroll"><table class="ui-table min-w-[800px]"><thead><tr>{['序号','公开标识','持有人','允许模型 / 访问组','有效期','状态','操作'].map(v=><th key={v}>{v}</th>)}</tr></thead><tbody>
            {items.value.map((v,i)=><tr key={v.id}><td>{(page.value-1)*20+i+1}</td><td class="font-mono">{v.public_id}</td><td>{v.user_id}</td><td>{v.allowed_models.join('、')||'继承持有人模型范围'}<br/>访问组：{v.access_group_id==='0'?'未绑定':v.access_group_id}</td><td>{shanghaiTime(v.valid_until)}</td><td>{{active:'有效',expired:'已过期',revoked:'已撤销'}[v.status]}</td><td class="table-action">{v.user_id===auth.user?.id&&<Button variant="ghost" onClick={()=>open('issue',v)}>轮换</Button>}{v.status==='active'&&<Button variant="ghost" onClick={()=>open('revoke',v)}>撤销</Button>}</td></tr>)}
        </tbody></table></div>{!items.value.length&&<p class="p-4 text-muted">{loading.value?'读取中…':'暂无可查看的应用Key'}</p>}
            <div class="table-pagination"><span>共{total.value}条 · 第{page.value}页</span><div class="flex gap-2"><Button variant="secondary" disabled={loading.value||page.value===1} onClick={()=>page.value--}>上一页</Button><Button variant="secondary" disabled={loading.value||page.value*20>=total.value} onClick={()=>page.value++}>下一页</Button></div></div>
        </Panel>
        {modal.value&&<Modal title={modal.value==='revoke'?'撤销应用Key':selected.value?'轮换应用Key':'签发应用Key'} error={modalError.value} busy={busy.value} onClose={()=>{modal.value=null;command.value=null;}}>
            <form onSubmit={event=>void save(event)} class="space-y-4"><fieldset disabled={busy.value} class="space-y-4">
                {modal.value==='revoke'?<><p>撤销后当前Key立即失效。</p><Field name="reason" label="撤销原因" required maxlength={300}/></>:<>
                    <Field name="until" label="有效期至" type="date" required hint="最长366天；轮换后旧Key失效。"/>
                    <Field name="models" label="允许模型编码" defaultValue={selected.value?.allowed_models.join(',')??''} hint="逗号分隔；留空继承持有人范围。"/>
                    <Field name="group" label="访问组ID（可选）" defaultValue={selected.value?.access_group_id==='0'?'':selected.value?.access_group_id} hint="只支持本人的有效访问组，进一步收窄允许模型。"/>
                    <Field name="limit" label="Key月度额度" type="number" min="0.01" step="0.01" required hint="同时受应用、持有人、模型及公司预算约束。"/>
                    <label class="flex gap-2 text-sm"><input type="checkbox" required/>明文仅本次展示；丢失后须轮换。</label>
                </>}
                <Button type="submit" busy={busy.value}>{modal.value==='revoke'?'确认撤销':'确认签发'}</Button>
            </fieldset></form>
        </Modal>}
        {secret.value&&<Modal title="应用Key（仅显示一次）" onClose={()=>secret.value=null}><label for="application-key-secret" class="ui-field-label">请立即保存</label><textarea id="application-key-secret" class="ui-textarea font-mono" rows={3} readonly value={secret.value} spellcheck={false}/><Button onClick={()=>secret.value=null}>我已保存</Button></Modal>}
    </>;
},{name:'ApplicationKeysPage'});
