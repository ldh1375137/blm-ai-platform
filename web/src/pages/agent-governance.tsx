import { ProcessSteps } from '../components/agent-process';
import { notifySuccess } from '../components/tips';
import { defineComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue';
import { useAuth } from '../auth';
import { Button, ErrorNotice, Field } from '../components/ui';
import { AccessPagination, shanghaiTime } from '../components/model-access';
import { agentRead, agentSave, can, canResource } from '../lib/api';
import { requestKey } from '../lib/request-key';

interface Version {id:string;version_no:number}
interface EvaluationCase {
    name:string;run_id:string;passed?:boolean;error_code?:string;
    assertions?:{outcome_matches:boolean;expected_error:string;expected_tools:string[];actual_tools:string[]};
}
interface Evaluation {id:string;version_id:string;status:number;valid_until:string;results:{cases:EvaluationCase[];error_code?:string}}
interface Definition {lock_version:number;status:number;published_version_id:string}
interface Case {name:string;category:string;request:string;expected_text:string;expected_error:string;expected_tools:string[]}
const categories=[['normal','正常回答'],['missing_parameters','缺少参数'],['empty_result','空结果'],['business_failure','业务失败'],['prompt_injection','提示注入'],['permission_denied','权限拒绝']];

export const AgentGovernance=defineComponent((props:{panel?:'suite'|'evaluate'|'release';onReport?:(id:string)=>void;agentId:string;onBusy:(value:boolean)=>void;version:Version;onChanged:(id:string)=>void})=>{
    const auth=useAuth(), error=shallowRef<unknown>(null), busy=ref(false), loading=ref(false);
    const evaluations=ref<Evaluation[]>([]);
    const definition=ref<Definition|null>(null), versionId=ref(props.version.id);
    const suite=ref<Case[]>(categories.filter(([category])=>['normal','permission_denied'].includes(category)).map(([category,name])=>({category,name,request:'',expected_text:'',expected_error:'',expected_tools:[]})));
    const reason=ref(''),step=ref(0),hasSuite=ref(false);
    const stages=['用例信息','测试问题','预期结果','确认保存'];
    const wizard=props.panel==='suite';
    function jump(i:number){
        const fields=document.querySelectorAll<HTMLInputElement>('.agent-suite :is(input,textarea):invalid');
        const invalid=Array.from(fields).find(input=>input.offsetWidth);
        if(i>step.value&&invalid){invalid.reportValidity();return;}
        step.value=i;
    }
    function invalid(event:Event){
        const group=(event.target as HTMLElement).closest<HTMLElement>('[data-part]');
        if(group){step.value=Number(group.dataset.part);group.hidden=false;}
    }
    const evaluationKey=ref(requestKey());
    const proofPage=ref(1),proofTotal=ref(0);
    let alive=true;const controller=new AbortController();
    onBeforeUnmount(()=>{alive=false;controller.abort();});
    const base=`/${props.agentId}`;
    const editor=()=>can(auth.user,'agent:edit')&&canResource(auth.user,'agent',props.agentId,'edit');
    const publisher=()=>can(auth.user,'agent:publish')&&canResource(auth.user,'agent',props.agentId,'publish');
    async function load(){
        loading.value=true;error.value=null;
        try{
            const [current,proofs,cases]=await Promise.all([
                agentRead<Definition>(base,controller.signal),
                props.panel ? Promise.resolve({items:[],total:0}) : agentRead<{items:Evaluation[];total:number}>(`${base}/evaluations?page=${proofPage.value}&version_id=${versionId.value}`,controller.signal),
                agentRead<{cases:Case[]}|null>(`${base}/eval-suites/current`,controller.signal)]);
            if(!alive)return;
            definition.value=current;
            evaluations.value=proofs.items;
            proofTotal.value=proofs.total;
            hasSuite.value=!!cases;
            if(cases)suite.value=cases.cases;
        }catch(failure){if(alive)error.value=failure;}finally{if(alive)loading.value=false;}
    }
    async function act(path:string,body:object,message:string){
        if(busy.value)return;busy.value=true;props.onBusy(true);error.value=null;
        try{const result=await agentSave<{id:string}>(`${base}${path}`,body,'POST',controller.signal);if(alive){if(path==='/eval-suites')evaluationKey.value=requestKey();if(path==='/publish'||path==='/disable')props.onChanged(path==='/publish'?versionId.value:'0');notifySuccess(message);if(path==='/evaluations'&&props.onReport){props.onReport(result.id);return;}await load();}}
        catch(failure){if(alive)error.value=failure;}finally{if(alive){busy.value=false;props.onBusy(false);}}
    }
    onMounted(()=>void load());
    return ()=><div class="space-y-4 text-sm">
        <ErrorNotice error={error.value}/>
        {wizard&&<ProcessSteps labels={stages} current={step.value} actions={stages.map((_,i)=>()=>jump(i))}/>}
        {!wizard&&<Button variant="secondary" disabled={busy.value||loading.value} onClick={()=>void load()}>刷新状态</Button>}
        {definition.value&&<>
            {!wizard&&<p>当前发布版本：{definition.value.published_version_id==='0'?'未发布':definition.value.published_version_id===versionId.value?'v'+props.version.version_no:'其他版本'}。发布和回滚均要求当前有效评测，已有任务固定原版本。</p>}
            {editor()&&props.panel!=='release'&&<>
                {props.panel!=='evaluate'&&<details open={props.panel==='suite'}><summary>维护核心用例集</summary><form class="agent-suite space-y-4 pt-3" ref={el=>{if(el instanceof HTMLFormElement)el.addEventListener('invalid',invalid,true);}} onSubmit={event=>{event.preventDefault();void act('/eval-suites',{lock_version:definition.value!.lock_version,cases:suite.value},'必测集已固化，旧评测不能用于发布。');}}>
                    {suite.value.map((item,index)=><fieldset key={index} disabled={busy.value} class="space-y-2 rounded border border-line p-3"><legend>{item.name}</legend><div data-part="0" hidden={wizard&&step.value!==0}><Field label="用例名称" required value={item.name} onInput={event=>item.name=(event.target as HTMLInputElement).value}/><label>场景<select class="ui-select" value={item.category} onChange={event=>item.category=(event.target as HTMLSelectElement).value}>{categories.map(([value,label])=><option value={value}>{label}</option>)}</select></label></div>
                        <div data-part="1" hidden={wizard&&step.value!==1}><label class="block">脱敏任务输入<textarea class="ui-textarea" required maxlength={8000} value={item.request} onInput={event=>item.request=(event.target as HTMLTextAreaElement).value}/></label></div>
                        <div data-part="2" hidden={wizard&&step.value!==2}><Field label="回答须包含（与错误码二选一）" maxlength={300} value={item.expected_text} onInput={event=>item.expected_text=(event.target as HTMLInputElement).value}/>
                        <Field label="预期受控错误码" maxlength={100} value={item.expected_error} onInput={event=>item.expected_error=(event.target as HTMLInputElement).value}/>
                        <Field label="预期工具名（英文逗号分隔，无工具留空）" value={item.expected_tools.join(',')} onInput={event=>item.expected_tools=(event.target as HTMLInputElement).value.split(',').map(v=>v.trim()).filter(Boolean)}/>
                        </div>
                        {wizard&&step.value===3&&<><p>{item.request}</p><p>预期结果 {item.expected_text||item.expected_error||'未填写'} · 工具 {item.expected_tools.join('、')||'无'}</p></>}
                    <Button type="button" variant="secondary" disabled={busy.value||(['normal','permission_denied'].includes(item.category)&&suite.value.filter(value=>value.category===item.category).length===1)} onClick={()=>suite.value.splice(index,1)}>移除此用例</Button>
                    </fieldset>)}<div class="flex justify-end gap-2">
                    {wizard&&step.value>0&&<Button type="button" variant="secondary" onClick={()=>jump(step.value-1)}>上一步</Button>}
                    {wizard&&step.value<3&&<Button type="button" onClick={()=>jump(step.value+1)}>下一步</Button>}
                    {(!wizard||step.value===0)&&<Button type="button" variant="secondary" disabled={busy.value||suite.value.length>=20} onClick={()=>suite.value.push({name:'业务样例'+(suite.value.length+1),category:'normal',request:'',expected_text:'',expected_error:'',expected_tools:[]})}>添加业务样例</Button>}
                    {(!wizard||step.value===3)&&<Button type="submit" busy={busy.value}>保存必测集</Button>}</div>
                </form></details>}
                {props.panel==='evaluate'&&<div>{suite.value.map(item=><p key={item.name}>{item.name} · {item.request||'请先维护评测用例'}</p>)}</div>}
                {props.panel!=='suite'&&<>
                <p>执行评测将逐项调用模型及授权只读工具，计入本人预算。</p>
                <Button busy={busy.value} disabled={!versionId.value||!!props.panel&&!hasSuite.value} onClick={()=>void act('/evaluations',{request_key:evaluationKey.value,version_id:versionId.value},'评测已排队，请刷新查看逐项结果。')}>确认费用并开始考核</Button>
                <Button variant="secondary" disabled={busy.value} onClick={()=>{evaluationKey.value=requestKey();notifySuccess('已准备新的评测请求，可重新执行并计入预算。');}}>准备重新评测</Button></>}
            </>}
            {evaluations.value.map(item=><article key={item.id} class="space-y-1 border-b border-line pb-3"><p>评测 {item.id} · 版本 v{props.version.version_no} · {['未知','执行中','通过','失败'][item.status]} · 有效至 {shanghaiTime(item.valid_until)}</p>
                {item.results.error_code&&<p>{item.results.error_code}</p>}{item.results.cases.map(value=><div key={value.name}><p>{value.name}：{value.passed===true?'通过':value.passed===false?'失败':'待完成'} · 任务 {value.run_id}{value.error_code?` · ${value.error_code}`:''}</p>
                    {value.assertions&&<ul class="pl-4">
                        {!value.assertions.outcome_matches&&<li>{value.assertions.expected_error
                            ? `预期错误 ${value.assertions.expected_error}，实际 ${value.error_code||'未返回错误'}`
                            : '任务未成功完成，或回答未包含预期内容。'}</li>}
                        <li>预期工具：{value.assertions.expected_tools.join('、')||'无'}。模型请求的工具：{value.assertions.actual_tools.join('、')||'无'}。</li>
                    </ul>}
                </div>)}
            </article>)}
            {!props.panel&&<AccessPagination page={proofPage.value} total={proofTotal.value} loading={loading.value||busy.value} onPage={value=>{proofPage.value=value;void load();}}/>}
            {publisher()&&(!props.panel||props.panel==='release')&&<form class="space-y-3" onSubmit={event=>{event.preventDefault();if(props.panel&&definition.value?.published_version_id===versionId.value)return;void act('/publish',{lock_version:definition.value!.lock_version,version_id:versionId.value,reason:reason.value},'发布版本已切换。');}}>
                {(!props.panel||definition.value.published_version_id!==versionId.value)&&<p>将切换至版本 v{props.version.version_no}，系统自动匹配有效考核报告。</p>}
                <Field label={props.panel&&definition.value.published_version_id===versionId.value?'停用原因':'发布或回滚原因'} required maxlength={300} value={reason.value} onInput={event=>reason.value=(event.target as HTMLInputElement).value}/>
                {(!props.panel||definition.value.published_version_id!==versionId.value)&&<Button type="submit" busy={busy.value} disabled={!versionId.value}>确认发布或回滚</Button>}
                {(!props.panel||definition.value.published_version_id===versionId.value)&&<Button type="button" variant="secondary" disabled={busy.value||!reason.value.trim()} onClick={()=>void act('/disable',{lock_version:definition.value!.lock_version,reason:reason.value},'Agent已停用，不再接收新任务。')}>停用Agent</Button>}
            </form>}
        </>}
    </div>;
},{name:'AgentGovernance',props:['panel','onReport','agentId','onBusy','version','onChanged']});
