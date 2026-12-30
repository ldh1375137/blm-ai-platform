import { dictionaryLabel } from '../lib/dictionaries';
import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { useAuth } from '../auth';
import { Button, ErrorNotice, Field } from '../components/ui';
import { PAGE_SIZE, AccessPagination, shanghaiTime } from '../components/model-access';
import { agentRead, agentSave, can, canResource } from '../lib/api';
import { requestKey } from '../lib/request-key';

interface Action {id:string;run_id:string;proposal_hash:string;parameters:{label:string;outcome:string};status:number;expires_at:string;reason:string}
interface Version {id:string;version_no:number}
interface EvaluationCase {
    name:string;run_id:string;passed?:boolean;error_code?:string;
    assertions?:{outcome_matches:boolean;expected_error:string;expected_tools:string[];actual_tools:string[]};
}
interface Evaluation {id:string;version_id:string;status:number;valid_until:string;results:{cases:EvaluationCase[];error_code?:string}}
interface Definition {lock_version:number;status:number;published_version_id:string}
interface Case {name:string;category:string;request:string;expected_text:string;expected_error:string;expected_tools:string[]}
const categories=[['normal','正常回答'],['missing_parameters','缺少参数'],['empty_result','空结果'],['business_failure','业务失败'],['prompt_injection','提示注入'],['permission_denied','权限拒绝']];

export const AgentGovernance=defineComponent((props:{agentId:string;onBusy:(value:boolean)=>void;section:'release'|'approval'})=>{
    const auth=useAuth(), error=shallowRef<unknown>(null), notice=ref(''), busy=ref(false), loading=ref(false);
    const actions=ref<Action[]>([]), versions=ref<Version[]>([]), evaluations=ref<Evaluation[]>([]);
    const versionPage=ref(1), versionTotal=ref(0);
    const definition=ref<Definition|null>(null), versionId=ref('');
    const suite=ref<Case[]>(categories.filter(([category])=>['normal','permission_denied'].includes(category)).map(([category,name])=>({category,name,request:'',expected_text:'',expected_error:'',expected_tools:[]})));
    const reason=ref(''), decision=ref<{action:Action;key:string;approve:boolean}|null>(null);
    const proposal=ref({run_id:'',label:'',outcome:'success'});
    const evaluationKey=ref(requestKey());
    const proofPage=ref(1),proofTotal=ref(0);
    let alive=true;const controller=new AbortController();
    onBeforeUnmount(()=>{alive=false;controller.abort();});
    const base=`/${props.agentId}`;
    const editor=()=>can(auth.user,'agent:edit')&&canResource(auth.user,'agent',props.agentId,'edit');
    const publisher=()=>can(auth.user,'agent:publish')&&canResource(auth.user,'agent',props.agentId,'publish');
    const reviewer=()=>can(auth.user,'agent:approve')&&canResource(auth.user,'agent',props.agentId,'approve');
    async function load(){
        loading.value=true;error.value=null;
        try{
            const [current,proposals]=await Promise.all([agentRead<Definition>(base,controller.signal),props.section==='approval'?agentRead<{items:Action[]}>(`${base}/actions`,controller.signal):Promise.resolve({items:[] as Action[]})]);
            if(!alive)return;definition.value=current;actions.value=proposals.items;
            if(props.section==='release'&&(editor()||publisher())){
                const [history,proofs,cases]=await Promise.all([agentRead<{items:Version[];total:number}>(`${base}/versions?page=${versionPage.value}`,controller.signal),
                    agentRead<{items:Evaluation[];total:number}>(`${base}/evaluations?page=${proofPage.value}`,controller.signal),agentRead<{cases:Case[]}|null>(`${base}/eval-suites/current`,controller.signal)]);
                if(!alive)return;versions.value=history.items;versionTotal.value=history.total;evaluations.value=proofs.items;proofTotal.value=proofs.total;if(cases)suite.value=cases.cases;
                if(!versionId.value)versionId.value=history.items[0]?.id||'';
            }
        }catch(failure){if(alive)error.value=failure;}finally{if(alive)loading.value=false;}
    }
    async function act(path:string,body:object,message:string){
        if(busy.value)return;busy.value=true;props.onBusy(true);error.value=null;notice.value='';
        try{await agentSave(`${base}${path}`,body,'POST',controller.signal);if(alive){if(path==='/eval-suites')evaluationKey.value=requestKey();decision.value=null;notice.value=message;await load();}}
        catch(failure){if(alive)error.value=failure;}finally{if(alive){busy.value=false;props.onBusy(false);}}
    }
    onMounted(()=>void load());
    return ()=><div class="space-y-4 text-sm">
        <ErrorNotice error={error.value}/>{notice.value&&<p role="status">{notice.value}</p>}
        <Button variant="secondary" disabled={busy.value||loading.value} onClick={()=>void load()}>刷新状态</Button>
        {props.section==='approval'?<>
            <p>仅演练沙箱动作；发起人与审批人分离，批准后重新核对权限。回执丢失时先核验。</p>
            {canResource(auth.user,'agent',props.agentId,'run')&&<form class="space-y-3" onSubmit={event=>{event.preventDefault();void act('/actions',proposal.value,'沙箱提案已保存，等待独立审批。');}}>
                <Field label="已完成沙箱任务ID" required pattern="[1-9][0-9]{0,18}" onInput={event=>proposal.value.run_id=(event.target as HTMLInputElement).value}/>
                <Field label="演练动作说明" required maxlength={100} onInput={event=>proposal.value.label=(event.target as HTMLInputElement).value}/>
                <label>回执场景<select class="ui-select" value={proposal.value.outcome} onChange={event=>proposal.value.outcome=(event.target as HTMLSelectElement).value}><option value="success">正常回执</option><option value="receipt_lost">回执丢失后核验</option></select></label>
                <Button type="submit" busy={busy.value}>提交沙箱审批</Button>
            </form>}
            {actions.value.map(item=><article key={item.id} class="space-y-2 border-b border-line pb-3">
                <p>{item.parameters.label} · {dictionaryLabel('agent_action_status', item.status)}</p><p>任务 {item.run_id} · 提案 {item.id} · 到期 {shanghaiTime(item.expires_at)}</p>
                {item.reason&&<p>审批意见：{item.reason}</p>}
                {item.status===1&&reviewer()&&<><Button variant="secondary" onClick={()=>{reason.value='';decision.value={action:item,key:requestKey(),approve:true};}}>批准</Button><Button variant="secondary" onClick={()=>{reason.value='';decision.value={action:item,key:requestKey(),approve:false};}}>拒绝</Button></>}
            </article>)}
            {decision.value&&<form class="space-y-3" onSubmit={event=>{event.preventDefault();const value=decision.value!;void act(`/actions/${value.action.id}/decision`,{proposal_hash:value.action.proposal_hash,decision:value.approve?'approve':'reject',request_key:value.key,reason:reason.value},'审批决定已保存。');}}>
                <p>确认{decision.value.approve?'批准':'拒绝'}“{decision.value.action.parameters.label}”？</p>
                <Field label="审批意见" required maxlength={300} value={reason.value} onInput={event=>reason.value=(event.target as HTMLInputElement).value}/>
                <Button type="submit" busy={busy.value}>确认决定</Button><Button variant="secondary" disabled={busy.value} onClick={()=>decision.value=null}>返回</Button>
            </form>}
        </>:<>
            <p>当前发布版本：{definition.value?.published_version_id==='0'?'未发布':definition.value?.published_version_id}。发布和回滚均要求当前有效评测，已有任务固定原版本。</p>
            {(editor()||publisher())&&<label class="block">版本<select class="ui-select" value={versionId.value} onChange={event=>{versionId.value=(event.target as HTMLSelectElement).value;evaluationKey.value=requestKey();}}>{versions.value.map(item=><option key={item.id} value={item.id}>v{item.version_no}</option>)}</select></label>}
            {(editor()||publisher())&&versionTotal.value>PAGE_SIZE&&<AccessPagination page={versionPage.value} total={versionTotal.value}
                loading={loading.value||busy.value} onPage={v=>{versionPage.value=v;versionId.value='';evaluationKey.value=requestKey();void load();}}/>}
            {editor()&&<>
                <details><summary>维护核心用例集</summary><form class="space-y-4 pt-3" onSubmit={event=>{event.preventDefault();void act('/eval-suites',{lock_version:definition.value!.lock_version,cases:suite.value},'必测集已固化，旧评测不能用于发布。');}}>
                    {suite.value.map((item,index)=><fieldset key={index} disabled={busy.value} class="space-y-2 rounded border border-line p-3"><legend>{item.name}</legend><Field label="用例名称" required value={item.name} onInput={event=>item.name=(event.target as HTMLInputElement).value}/><label>场景<select class="ui-select" value={item.category} onChange={event=>item.category=(event.target as HTMLSelectElement).value}>{categories.map(([value,label])=><option value={value}>{label}</option>)}</select></label>
                        <label class="block">脱敏任务输入<textarea class="ui-textarea" required maxlength={8000} value={item.request} onInput={event=>item.request=(event.target as HTMLTextAreaElement).value}/></label>
                        <Field label="回答须包含（与错误码二选一）" maxlength={300} value={item.expected_text} onInput={event=>item.expected_text=(event.target as HTMLInputElement).value}/>
                        <Field label="预期受控错误码" maxlength={100} value={item.expected_error} onInput={event=>item.expected_error=(event.target as HTMLInputElement).value}/>
                        <Field label="预期工具名（英文逗号分隔，无工具留空）" value={item.expected_tools.join(',')} onInput={event=>item.expected_tools=(event.target as HTMLInputElement).value.split(',').map(v=>v.trim()).filter(Boolean)}/>
                    <Button type="button" variant="secondary" disabled={busy.value||(['normal','permission_denied'].includes(item.category)&&suite.value.filter(value=>value.category===item.category).length===1)} onClick={()=>suite.value.splice(index,1)}>移除此用例</Button>
                    </fieldset>)}<Button type="button" variant="secondary" disabled={busy.value||suite.value.length>=20} onClick={()=>suite.value.push({name:'业务样例'+(suite.value.length+1),category:'normal',request:'',expected_text:'',expected_error:'',expected_tools:[]})}>添加业务样例</Button><Button type="submit" busy={busy.value}>保存必测集</Button>
                </form></details>
                <p>执行评测将逐项调用模型及授权只读工具，计入本人预算。</p>
                <Button busy={busy.value} disabled={!versionId.value} onClick={()=>void act('/evaluations',{request_key:evaluationKey.value,version_id:versionId.value},'评测已排队，请刷新查看逐项结果。')}>确认费用并开始考核</Button>
                <Button variant="secondary" disabled={busy.value} onClick={()=>{evaluationKey.value=requestKey();notice.value='已准备新的评测请求，可重新执行并计入预算。';}}>准备重新评测</Button>
            </>}
            {evaluations.value.map(item=><article key={item.id} class="space-y-1 border-b border-line pb-3"><p>评测 {item.id} · 版本 {item.version_id} · {['未知','执行中','通过','失败'][item.status]} · 有效至 {shanghaiTime(item.valid_until)}</p>
                {item.results.error_code&&<p>{item.results.error_code}</p>}{item.results.cases.map(value=><div key={value.name}><p>{value.name}：{value.passed===true?'通过':value.passed===false?'失败':'待完成'} · 任务 {value.run_id}{value.error_code?` · ${value.error_code}`:''}</p>
                    {value.assertions&&<ul class="pl-4">
                        {!value.assertions.outcome_matches&&<li>{value.assertions.expected_error
                            ? `预期错误 ${value.assertions.expected_error}，实际 ${value.error_code||'未返回错误'}`
                            : '任务未成功完成，或回答未包含预期内容。'}</li>}
                        <li>预期工具：{value.assertions.expected_tools.join('、')||'无'}。模型请求的工具：{value.assertions.actual_tools.join('、')||'无'}。</li>
                    </ul>}
                </div>)}
            </article>)}
            <AccessPagination page={proofPage.value} total={proofTotal.value} loading={loading.value||busy.value} onPage={value=>{proofPage.value=value;void load();}}/>
            {publisher()&&<form class="space-y-3" onSubmit={event=>{event.preventDefault();void act('/publish',{lock_version:definition.value!.lock_version,version_id:versionId.value,reason:reason.value},'发布版本已切换。');}}>
                <p>将切换至版本 {versionId.value||'未选择'}，系统自动匹配有效考核报告。</p><Field label="发布或回滚原因" required maxlength={300} value={reason.value} onInput={event=>reason.value=(event.target as HTMLInputElement).value}/>
                <Button type="submit" busy={busy.value} disabled={!versionId.value}>确认发布或回滚</Button>
                <Button type="button" variant="secondary" disabled={busy.value||!reason.value.trim()} onClick={()=>void act('/disable',{lock_version:definition.value!.lock_version,reason:reason.value},'Agent已停用，不再接收新任务。')}>停用Agent</Button>
            </form>}
        </>}
    </div>;
},{name:'AgentGovernance',props:['agentId','onBusy','section']});
