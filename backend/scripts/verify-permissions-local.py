"""通过本地真实HTTP服务验收权限，不调用模型厂商，临时身份在结束时停用"""

import asyncio
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import secrets
import time
from uuid import uuid4

import httpx
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from blm_ai_platform.auth_service.models import insert_local_account, platform_user, local_credential, auth_role
from blm_ai_platform.auth_service.passwords import hash_password
from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.settings import MigrationSettings


BASE = 'http://192.168.2.58:5137'
PREFIX = '/api/v1/permissions'
RUN = datetime.now().strftime('%Y%m%d%H%M%S')
RESULTS = []
USERS = {}
CLIENTS = {}
CREDS = {}
APP_IDS = []
KEY_IDS = []
REQUEST_IDS = []
UNTIL = (datetime.now(UTC) + timedelta(hours=2)).replace(microsecond=0).isoformat()
ROLE_ID = 2**60 + secrets.randbelow(2**60)


def check(name, passed, **evidence):
    RESULTS.append(dict(name=name, passed=bool(passed), **evidence))
    print(('PASS ' if passed else 'FAIL ') + name, flush=True)


def call(who, method, path, expected=200, code=None, name=None, **kwargs):
    response = CLIENTS[who].request(method, path, **kwargs)
    try:
        data = response.json()
    except ValueError:
        data = {}
    error = data.get('error', {}).get('code') if isinstance(data, dict) else None
    check(name or f'{who} {method} {path}', response.status_code == expected and (not code or error == code),
          status=response.status_code, expected=expected, error_code=error, request_id=response.headers.get('x-request-id'))
    return data


def apply(who, kind, payload, target=None, name=None, **changes):
    body = dict(kind=kind, payload=payload, target_user_id=int(target or USERS[who]), valid_until=UNTIL,
                reason='本地权限验收 ' + RUN, request_key=uuid4().hex)
    body.update(changes)
    result = call(who, 'POST', PREFIX + '/requests', json=body, name=name)
    if 'id' in result:
        REQUEST_IDS.append(result['id'])
    return result, body


def approve(request_id, name=None, who='admin', expected=200, code=None):
    return call(who, 'POST', PREFIX + f'/requests/{request_id}/decide', expected, code,
                name=name, json=dict(version=0, approve=True, reason='本地权限验收确认 ' + RUN))


def grant(who, permission):
    result, _ = apply(who, 'permission', {'permission': permission}, name='申请能力 ' + permission)
    if 'id' not in result:
        raise RuntimeError('Permission request failed')
    approve(result['id'], name='独立审批能力 ' + permission)


def scope(who, action, resource_type='connector', ident='2', environment=1):
    result, _ = apply(who, 'resource', dict(resource_type=resource_type, resource_id=str(ident),
                      environment=environment, action=action), name='申请对象动作 ' + action)
    approve(result['id'], name='独立审批对象动作 ' + action)
    return result['id']


def grant_rows(who):
    items=[]
    page=1
    while True:
        response=CLIENTS[who].get(PREFIX+'/grants',params={'page':page})
        if response.status_code!=200:
            raise RuntimeError('Cannot read grant sources')
        data=response.json();items.extend(data['items'])
        if len(items)>=data['total']:return items
        page+=1


def find_source(who, request_id):
    return next(r for r in grant_rows(who) if r['details'].get('approval_id')==str(request_id))


async def setup(engine):
    async with AsyncSession(engine) as db, db.begin():
        await db.execute(auth_role.insert().values(id=ROLE_ID,name='权限验收角色 '+RUN,code='verify-'+RUN,status=1,create_user_name='local-permission-verification'))
        for label in ('member','peer','operator','inactive','disabled'):
            password=secrets.token_urlsafe(28)
            username='verify_'+label+'_'+RUN
            ident=await insert_local_account(db,username,'权限验收 '+label,hash_password(password),actor_name='local-permission-verification')
            USERS[label]=str(ident)
            if label in ('inactive','disabled'):
                await db.execute(platform_user.update().where(platform_user.c.id==ident).values(status=2 if label=='inactive' else 0))
            else:
                CREDS[label]=dict(username=username,password=password)
    print('Created 5 isolated local verification identities',flush=True)


async def cleanup(engine):
    # 仅停用本次新增身份及其测试资源，保留申请与修改日志
    ids=[int(USERS[label]) for label in ('member','peer','operator','inactive','disabled') if label in USERS]
    async with engine.begin() as db:
        await db.execute(auth_role.update().where(auth_role.c.id==ROLE_ID,auth_role.c.code=='verify-'+RUN).values(status=0,is_deleted=1))
        for table in (platform_user,local_credential):
            column=table.c.id if table is platform_user else table.c.user_id
            values=dict(status=0,is_deleted=1,modify_user_name='local-permission-verification')
            if table is platform_user:values['session_version']=platform_user.c.session_version+1
            await db.execute(table.update().where(column.in_(ids)).values(**values))
        for name,field in [('fd_user_permission','user_id'),('fd_resource_access','subject_id'),('fd_admin_delegation','admin_user_id'),
                           ('fd_log_access_scope','subject_id'),('fd_access_group','user_id'),('fd_virtual_key','user_id')]:
            table=sa.table(name,sa.column(field),sa.column('status'),sa.column('is_deleted'))
            await db.execute(table.update().where(table.c[field].in_(ids)).values(status=0,is_deleted=1))
        await db.execute(sa.text('UPDATE sys_user_role SET is_deleted=1 WHERE user_id IN ('+','.join(':u'+str(i) for i in range(len(ids)))+')'),dict(('u'+str(i),v) for i,v in enumerate(ids)))
        for app_id in APP_IDS:
            await db.execute(sa.text('UPDATE fd_client_application SET status=0,is_deleted=1 WHERE id=:i'),dict(i=int(app_id)))
            await db.execute(sa.text("UPDATE fd_permission_resource SET status=0,is_deleted=1 WHERE resource_type='app' AND resource_id=:i"),dict(i=int(app_id)))
            await db.execute(sa.text("UPDATE fd_resource_access SET status=0,is_deleted=1 WHERE resource_type='app' AND resource_id=:i"),dict(i=int(app_id)))
            await db.execute(sa.text('UPDATE fn_model_subject_budget SET status=0 WHERE scope=5 AND subject_id=:i'),dict(i=int(app_id)))
        boundaries=(await db.execute(sa.text('SELECT id,resources FROM fd_admin_delegation WHERE status=1 AND is_deleted=0'))).mappings().all()
        for boundary in boundaries:
            resources=boundary['resources']
            if isinstance(resources,str): resources=json.loads(resources)
            retained=[v for v in resources or [] if not (v['resource_type']=='app' and str(v['resource_id']) in APP_IDS)]
            if retained!=(resources or []):
                await db.execute(sa.text('UPDATE fd_admin_delegation SET resources=:resources WHERE id=:i'),dict(resources=json.dumps(retained),i=boundary['id']))
        await db.execute(sa.text('UPDATE fn_key_budget SET status=0 WHERE key_id IN (SELECT id FROM fd_virtual_key WHERE user_id IN ('+','.join(':u'+str(i) for i in range(len(ids)))+'))'),dict(('u'+str(i),v) for i,v in enumerate(ids)))
        for table in ('fn_model_subject_budget',):
            await db.execute(sa.text('UPDATE '+table+' SET status=0 WHERE subject_id IN ('+','.join(':u'+str(i) for i in range(len(ids)))+')'),dict(('u'+str(i),v) for i,v in enumerate(ids)))
        for request_id in REQUEST_IDS:
            await db.execute(sa.text('UPDATE od_access_approval SET status=4 WHERE id=:i AND status=1'),dict(i=int(request_id)))
    print('Verification identities, keys and grants disabled; audit records retained',flush=True)


async def database_checks(engine):
    async with engine.connect() as db:
        ids=[int(USERS[label]) for label in ('member','peer','operator','inactive','disabled')]
        parameters=dict(('u'+str(i),v) for i,v in enumerate(ids))
        placeholders=','.join(':'+v for v in parameters)
        attempts=await db.scalar(sa.text('SELECT COUNT(*) FROM fn_model_usage_attempt WHERE user_id IN ('+placeholders+')'),parameters)
        check('验收账号没有厂商调用流水',attempts==0)
        rows=(await db.execute(sa.text('SELECT id,status,secret_ciphertext,budget_subject_id FROM fd_virtual_key WHERE user_id IN ('+placeholders+')'),parameters)).mappings().all()
        check('测试Key全部停用且不保存密文',len(rows)>=5 and all(v['status']!=1 and v['secret_ciphertext'] is None for v in rows))
        lineage={str(v['id']):v['budget_subject_id'] for v in rows}
        if len(KEY_IDS)>=3:
            check('Key轮换继承原预算主体',lineage.get(KEY_IDS[0])==lineage.get(KEY_IDS[2])==int(KEY_IDS[0]))
        active_users=await db.scalar(sa.select(sa.func.count()).select_from(platform_user).where(platform_user.c.id.in_(ids),platform_user.c.status==1))
        check('数据库回读验收账号全部停用',active_users==0)
    call('member','GET','/api/v1/me',401,'login_required',name='停用账号后原浏览器会话失效')


def run_checks():
    for label,credential in CREDS.items():
        CLIENTS[label]=httpx.Client(base_url=BASE,headers={'X-Requested-With':'XMLHttpRequest','Origin':BASE},timeout=35)
        login=call(label,'POST','/api/v1/auth/local/login',json=credential,name=label+' 真实密码登录')
        if 'error' in login:
            raise RuntimeError('Verification login failed; stop dependent checks')
        me=call(label,'GET','/api/v1/me',name=label+' 当前身份复核')
        USERS[label]=me['id']
    CLIENTS['anonymous']=httpx.Client(base_url=BASE,timeout=35)
    for port in (9000,9001,9002):
        r=httpx.get(f'http://127.0.0.1:{port}/readyz')
        check(f'后端 {port} 就绪',r.status_code==200 and r.json()['status']=='ready')
    call('anonymous','GET','/api/v1/permissions/catalog',401,code='login_required',name='未登录不能读取权限目录')
    call('anonymous','GET','/api/v1/me',401,name='伪造身份头不能替代会话',headers={'X-User-Id':USERS['admin'],'X-Admin':'true'})
    call('admin','POST',PREFIX+'/applications',403,code='invalid_request_origin',name='跨站写请求被阻止',headers={'Origin':'https://untrusted.example'},json={'name':'不可创建','code':'forbidden-origin'})
    navigation=call('admin','GET','/api/v1/system/navigation',name='管理员读取真实菜单')
    by_id={str(v['id']):v for v in navigation}
    group={v['name']:v for v in navigation if v['kind']==1}
    for group_name,paths in [('系统管理',['/accounts','/organization','/dictionaries','/identity-audits','/services']),
                             ('权限管理',['/roles','/menus','/permissions']),('集成管理',['/connections','/client-applications'])]:
        check(group_name+' 菜单归属',all(any(v['path']==p and str(v['parent_id'])==str(group[group_name]['id']) for v in navigation) for p in paths))
    ordinary=call('member','GET','/api/v1/system/navigation',name='普通账号读取实际导航')
    check('普通账号无管理员菜单',[v['path'] for v in ordinary if v['path'] in ['/roles','/menus','/client-applications','/connections']]==[])
    users=call('member','GET','/api/v1/users',name='普通账号人员数据范围')
    check('普通账号仅能读取本人',len(users['items'])==1 and users['items'][0]['id']==USERS['member'])
    actual_users=call('admin','GET','/api/v1/users',name='管理员读取用户管理当前页')
    binding_path='/api/v1/mcp/business/bindings'
    actual_bindings=call('admin','GET',binding_path,params=[('user_ids',v['id']) for v in actual_users['items']],name='真实用户页包含未激活人员仍可读取绑定')
    check('当前页每名用户均返回绑定摘要',{v['user_id'] for v in actual_bindings['items']}=={v['id'] for v in actual_users['items']})
    fixture_ids=[USERS[label] for label in ('member','peer','operator','inactive','disabled')]
    mixed=call('admin','GET',binding_path,params=[('user_ids',v) for v in fixture_ids],name='启用未激活停用人员混合批量读取绑定')
    check('混合状态人员均返回绑定摘要',{v['user_id'] for v in mixed['items']}==set(fixture_ids))
    call('member','GET',binding_path,403,params={'user_ids':USERS['peer']},name='无绑定管理能力不能读取他人绑定')
    call('admin','GET',binding_path,403,'binding_user_scope_denied',params={'user_ids':str(2**63-1)},name='不存在人员不能读取绑定')
    call('admin','GET',binding_path,422,'business_user_id_invalid',params={'user_ids':str(2**63)},name='超出ID范围在绑定读取前拒绝')
    for path in ['/api/v1/system/menus',PREFIX+'/applications',PREFIX+'/connections',PREFIX+'/requests?pending=true',PREFIX+'/logs','/api/v1/skills','/api/v1/admin/model-usage','/api/v1/admin/model-products']:
        call('member','GET',path,403,name='普通账号直连接口拒绝 '+path)
    call('member','GET',PREFIX+'/grants?target_user_id='+USERS['peer'],403,name='不能查看其他员工授权')
    available=call('member','GET','/api/v1/skills/available',name='无Skill资格读取可用列表')
    check('无Skill资格返回空列表',available.get('total')==0)
    denied=call('member','POST','/api/v1/mcp/business/mcp',403,name='无工具权限不能执行业务MCP',json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'list_warehouses','arguments':{}}})
    catalog=call('member','GET',PREFIX+'/catalog',name='读取实际角色目录')
    check('角色目录用字符串保留大整数ID',any(v['id']==str(ROLE_ID) for v in catalog['roles']))
    role_request,_=apply('member','roles',{'role_ids':['3']},name='申请附加角色')
    approve(role_request['id'],expected=403,code='step_up_required',name='角色授权必须先敏感操作确认')
    call('admin','POST',PREFIX+'/step-up/local-password',json={'password':CREDS['admin']['password']},name='敏感操作真实密码再次确认')
    approve(role_request['id'],name='独立审批附加角色')
    current=call('member','GET','/api/v1/me',name='角色授权后复核当前身份')
    check('新角色不覆盖原有角色',set(current['role_ids'])=={1,3})
    role_source=find_source('member',role_request['id'])
    call('admin','POST',PREFIX+'/revoke/roles/'+role_source['id'],name='回收附加角色授权来源')
    current=call('member','GET','/api/v1/me',name='角色撤回后复核当前身份')
    check('角色回收保留原普通员工角色',current['role_ids']==[1])
    role_definition,_=apply('peer','role_definition',{'role_id':str(ROLE_ID),'permissions':[]},name='通过字符串ID申请自定义角色能力变更')
    request_rows=call('peer','GET',PREFIX+'/requests',name='读取角色申请详情')
    check('审批详情保留完整角色ID',next(v for v in request_rows['items'] if v['id']==role_definition['id'])['payload']['role_id']==str(ROLE_ID))
    approve(role_definition['id'],name='独立批准自定义角色定义')
    custom,_=apply('member','roles',{'role_ids':[str(ROLE_ID)]},name='申请19位ID角色')
    approve(custom['id'],name='独立批准19位ID角色分配')
    check('后端实际授权到精确角色ID',ROLE_ID in CLIENTS['member'].get('/api/v1/me').json()['role_ids'])
    custom_source=find_source('member',custom['id'])
    check('角色授权来源保留完整ID',custom_source['details']['role_id']==str(ROLE_ID))
    call('admin','POST',PREFIX+'/revoke/roles/'+custom_source['id'],name='回收验收自定义角色')
    expires=(datetime.now(UTC)+timedelta(seconds=3)).replace(microsecond=0)
    expiring,_=apply('peer','permission',{'permission':'model:read'},valid_until=expires.isoformat(),name='申请短期模型查看能力')
    approve(expiring['id'],name='批准短期权限')
    check('未到期权限在原会话生效','model:read' in CLIENTS['peer'].get('/api/v1/me').json()['permissions'])
    pending,_=apply('peer','permission',{'permission':'trace:config'},valid_until=expires.isoformat(),name='提交即将到期的待审申请')
    time.sleep(max(0,(expires-datetime.now(UTC)).total_seconds())+0.2)
    check('权限到期后原会话不再拥有能力','model:read' not in CLIENTS['peer'].get('/api/v1/me').json()['permissions'])
    approve(pending['id'],expected=409,code='approval_expired',name='到期申请不能再批准')
    req,body=apply('member','permission',{'permission':'app:read'},name='提交应用查看申请')
    call('member','POST',PREFIX+'/requests',json=body,name='同内容幂等重放')
    conflict={**body,'reason':'不同内容'}
    call('member','POST',PREFIX+'/requests',409,'request_key_conflict',name='同幂等键不同内容拒绝',json=conflict)
    call('member','GET',PREFIX+'/applications',403,name='申请未审批前不生效')
    approve(req['id'],name='管理员独立批准应用查看')
    call('member','GET',PREFIX+'/applications',name='审批后原会话获得能力')
    approve(req['id'],name='重复审批被拒绝',expected=409,code='approval_changed')
    source=find_source('member',req['id'])
    call('admin','POST',PREFIX+'/revoke/permission/'+source['id'],name='回收测试权限')
    call('member','GET',PREFIX+'/applications',403,name='撤权后原会话立即拒绝')
    cancel,_=apply('member','permission',{'permission':'app:read'},name='创建可撤回申请')
    call('peer','POST',PREFIX+f"/requests/{cancel['id']}/cancel",409,name='他人不能撤回申请',json={'version':0})
    call('member','POST',PREFIX+f"/requests/{cancel['id']}/cancel",json={'version':0},name='本人撤回申请')
    approve(cancel['id'],name='撤回后不能审批',expected=409)
    bad=dict(kind='resource',target_user_id=int(USERS['member']),payload={'resource_type':'connector','resource_id':'2','environment':99,'action':'view_metadata'},valid_until=UNTIL,reason='验收',request_key=uuid4().hex)
    call('member','POST',PREFIX+'/requests',422,'invalid_environment',name='无效资源环境拒绝',json=bad)
    bad['payload']['environment']=2;bad['request_key']=uuid4().hex
    call('member','POST',PREFIX+'/requests',404,'resource_unavailable',name='不能申请其他环境不存在的资源',json=bad)
    grant('member','connector:read')
    connections=call('member','GET',PREFIX+'/connections',name='仅能力没有对象授权')
    check('连接能力不能替代连接对象授权',connections['total']==0)
    resource_request=scope('member','view_metadata')
    connections=call('member','GET',PREFIX+'/connections',name='对象动作批准后读取连接')
    check('连接只能看到授权对象',len(connections['items'])==1 and connections['items'][0]['id']=='2')
    call('member','POST',PREFIX+'/connections/2/status',403,name='查看不能执行连接启停',json={'version':0,'status':0})
    resource_source=find_source('member',resource_request)
    call('admin','POST',PREFIX+'/revoke/resource/'+resource_source['id'],name='回收连接对象授权')
    result=call('member','GET',PREFIX+'/connections',name='对象撤权后实时过滤')
    check('已撤销连接不再返回',result['total']==0)
    for capability in ['app:create','app:read','app:edit','key:manage','skill:read']:
        grant('member',capability)
    result=call('member','GET','/api/v1/skills',name='Skill只读能力生效')
    call('member','POST','/api/v1/skills',403,name='Skill查看不能创建草稿',json=dict(code='verify-'+RUN,name='不可创建',description='验收',instructions='验收',tools=[]))
    application=call('member','POST',PREFIX+'/applications',json={'name':'权限验收 '+RUN,'code':'verify-'+RUN},name='创建隔离验收应用')
    app_id=application['id'];APP_IDS.append(app_id)
    app_list=call('member','GET',PREFIX+'/applications',name='创建者获得应用查看')
    check('创建应用未自动授予Key管理',not any(v['resource_type']=='app' and v['resource_id']==app_id and v['action']=='key_manage' for v in CLIENTS['member'].get('/api/v1/me').json()['resource_access']))
    call('member','GET','/api/v1/application-keys?app_id='+app_id,403,name='创建者无Key管理动作时拒绝')
    scope('member','key_manage','app',app_id)
    call('member','GET','/api/v1/application-keys?app_id='+app_id,name='Key管理必须通过对象动作授权')
    call('peer','GET','/api/v1/application-keys?app_id='+app_id,403,name='其他员工不能读取应用Key')
    call('member','POST',PREFIX+f'/applications/{app_id}/status',json={'version':0,'status':0},name='应用停用')
    call('member','POST',PREFIX+f'/applications/{app_id}/status',409,'app_changed',name='旧版本不能覆盖应用状态',json={'version':0,'status':1})
    call('member','POST',PREFIX+f'/applications/{app_id}/status',json={'version':1,'status':1},name='应用重新启用')
    call('member','POST','/api/v1/virtual-key/reveal',410,'key_reveal_retired',name='Key回看接口永久关闭',json={'proof':'a'*32})
    call('member','POST','/api/v1/application-keys',403,'key_budget_exceeded',name='Key额度不能超过持有人预算',json={'app_id':int(app_id),'version':0,'action':'issue','request_key':str(uuid4()),'valid_until':UNTIL,'monthly_limit':'1.00'})
    currency=call('admin','GET','/api/v1/budget-currency',name='读取当前预算币种')['currency']
    call('admin','PUT','/api/v1/admin/invocation-budgets',name='配置专用验收账号预算',json={'version':0,'scope':3,'subject_id':int(USERS['member']),'currency':currency,'monthly_limit':'1.00','status':1,'reason':'本地权限验收 '+RUN})
    key_body={'app_id':int(app_id),'version':0,'action':'issue','request_key':str(uuid4()),'valid_until':UNTIL,'monthly_limit':'0.01','allowed_models':['verification-denied-model']}
    issued=call('member','POST','/api/v1/application-keys',name='签发验收应用Key',json=key_body)
    first_secret=issued.get('secret');first_id=issued.get('key_id');KEY_IDS.append(first_id)
    check('签发仅一次返回明文',isinstance(first_secret,str) and first_secret.startswith('vk_blm_'))
    replay=call('member','POST','/api/v1/application-keys',name='签发幂等重放不再返回明文',json=key_body)
    check('幂等重放没有Key明文',replay.get('secret') is None and replay.get('replayed') is True)
    metadata=call('member','GET','/api/v1/application-keys?app_id='+app_id,name='读取Key公开元数据')
    check('列表不泄露Key明文与摘要',all('secret' not in v and 'secret_digest' not in v and v.get('retrievable') is False for v in metadata['items']))
    model=call('admin','GET','/api/v1/model-catalog',name='读取真实模型目录用于拒绝验证')['items'][0]['code']
    # 此Key明确不允许该模型，所有调用必须在发送厂商前被拒绝
    payload={'model':model,'messages':[{'role':'user','content':'权限拒绝验证，不应发送厂商'}],'max_tokens':1}
    bearer={'Authorization':'Bearer '+first_secret}
    call('member','POST','/v1/chat/completions',403,'key_model_denied',name='应用Key不能调用范围外模型',headers=bearer,json=payload)
    second_body={**key_body,'request_key':str(uuid4())}
    second=call('member','POST','/api/v1/application-keys',name='同应用可签发第二个独立Key',json=second_body)
    KEY_IDS.append(second.get('key_id'))
    check('多个应用Key互不覆盖',second.get('key_id')!=first_id)
    rotated=call('member','POST','/api/v1/application-keys',name='显式轮换指定应用Key',json={**key_body,'key_id':int(first_id),'action':'rotate','request_key':str(uuid4())})
    KEY_IDS.append(rotated.get('key_id'))
    call('member','GET','/v1/models',401,'invalid_virtual_key',name='轮换后旧Key立即失效',headers=bearer)
    call('member','POST','/v1/chat/completions',403,'key_model_denied',name='轮换不扩大允许模型',headers={'Authorization':'Bearer '+rotated['secret']},json=payload)
    call('member','POST','/api/v1/application-keys/'+second['key_id']+'/revoke',name='撤销独立应用Key',json={'version':0,'reason':'本地验收'})
    call('member','GET','/v1/models',401,'invalid_virtual_key',name='撤销后Key不能再使用',headers={'Authorization':'Bearer '+second['secret']})
    group_request,_=apply('member','access_group',{'name':'空访问组 '+RUN,'resources':[]},name='申请空模型访问组')
    approve(group_request['id'],name='独立审批访问组')
    groups=call('member','GET',PREFIX+'/groups',name='读取本人访问组')
    group_id=next(v['id'] for v in groups['items'] if v['name']=='空访问组 '+RUN)
    group_until=(datetime.fromisoformat(UNTIL)-timedelta(minutes=1)).isoformat()
    grouped=call('member','POST','/api/v1/application-keys',name='签发绑定访问组的应用Key',json={**key_body,'access_group_id':int(group_id),'valid_until':group_until,'allowed_models':[],'request_key':str(uuid4())})
    KEY_IDS.append(grouped.get('key_id'))
    call('member','POST','/v1/chat/completions',403,'access_group_denied',name='空访问组不能扩大模型范围',headers={'Authorization':'Bearer '+grouped['secret']},json=payload)
    call('admin','POST',PREFIX+'/groups/'+group_id+'/disable',name='停用测试访问组',json={'version':0,'status':0})
    call('member','POST','/v1/chat/completions',403,'access_group_denied',name='访问组停用后原Key被拒绝',headers={'Authorization':'Bearer '+grouped['secret']},json=payload)
    # 移除模型白名单后，应用停用及对象撤权仍应在模型订阅校验前拒绝
    plain=call('member','POST','/api/v1/application-keys',name='签发用于应用状态校验的Key',json={**key_body,'allowed_models':[],'request_key':str(uuid4())})
    KEY_IDS.append(plain.get('key_id'))
    call('member','POST',PREFIX+f'/applications/{app_id}/status',name='停用有Key的应用',json={'version':2,'status':0})
    call('member','POST','/v1/chat/completions',403,'resource_access_denied',name='应用停用后原Key不能继续调用',headers={'Authorization':'Bearer '+plain['secret']},json=payload)
    call('member','POST',PREFIX+f'/applications/{app_id}/status',name='恢复验收应用状态',json={'version':3,'status':1})
    app_scope=next(v for v in grant_rows('member') if v['kind']=='resource' and v['details'].get('resource_id')==app_id and v['details'].get('action')=='key_manage' and v['status']==1)
    call('admin','POST',PREFIX+'/revoke/resource/'+app_scope['id'],name='回收应用Key管理对象动作')
    call('member','POST','/v1/chat/completions',403,'resource_access_denied',name='对象撤权后既有Key不能继续调用',headers={'Authorization':'Bearer '+plain['secret']},json=payload)
    # MCP资格分层：工具动作、凭据能力、连接动作、本人业务身份
    rpc={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'list_warehouses','arguments':{}}}
    grant('member','tool:list_warehouses:call')
    call('member','POST','/api/v1/mcp/business/mcp',403,'permission_denied',name='仅工具资格不能替代凭据资格',json=rpc)
    grant('member','credential:use')
    call('member','POST','/api/v1/mcp/business/mcp',403,'resource_access_denied',name='凭据能力不能替代连接使用授权',json=rpc)
    scope('member','use_credential','connector','1')
    rpc_result=call('member','POST','/api/v1/mcp/business/mcp',name='平台授权完整仍需本人业务身份',json=rpc)
    check('未绑定业务账号不返回业务事实',rpc_result.get('result',{}).get('isError') is True)
    # 两位管理员相互独立，受控委派只包含member，不触及现有业务账号
    grant('operator','business:identity:manage')
    call('operator','GET',binding_path,params={'user_ids':USERS['operator']},name='有绑定管理能力可读取范围内本人摘要')
    call('operator','GET',binding_path,403,'binding_user_scope_denied',params={'user_ids':USERS['peer']},name='有管理能力仍不能读取范围外员工绑定')
    for capability in ['admin:approval:decide','permission:grant','access:manage']:
        grant('operator',capability)
    self_request,_=apply('operator','permission',{'permission':'app:read'},name='管理员提交本人权限申请')
    approve(self_request['id'],who='operator',expected=403,code='self_approval',name='有审批能力仍不能自批')
    approve(self_request['id'],name='本人申请由独立管理员批准')
    delegation_request,_=apply('operator','delegation',dict(subjects=[USERS['member']],departments=[],roles=[],permissions=['app:read'],resources=[]),name='申请限定人员与能力的委派')
    approve(delegation_request['id'],name='根管理员独立批准委派')
    delegated,_=apply('member','permission',{'permission':'app:read'},name='提交委派范围内申请')
    approve(delegated['id'],who='operator',name='受委派管理员批准范围内申请')
    delegated_source=find_source('member',delegated['id'])
    outside,_=apply('peer','permission',{'permission':'app:read'},name='提交范围外申请')
    approve(outside['id'],who='operator',expected=403,code='delegation_limit',name='委派不能越过人员范围')
    beyond,_=apply('member','permission',{'permission':'app:edit'},name='提交范围外能力申请')
    approve(beyond['id'],who='operator',expected=403,code='delegation_limit',name='委派不能扩大可授予能力')
    delegation_source=next(v for v in grant_rows('operator') if v['kind']=='delegation' and v['status']==1)
    call('admin','POST',PREFIX+'/revoke/delegation/'+delegation_source['id'],name='根管理员回收委派')
    call('member','GET',PREFIX+'/applications',name='委派回收保留独立审批来源')
    current=call('member','GET','/api/v1/me',name='委派回收后复核当前来源')
    check('已回收委派的派生来源失效',not any(v.get('id')==delegated_source['id'] for v in current['permission_sources']))
    approve(outside['id'],who='operator',expected=403,code='delegation_limit',name='旧会话不能继续使用已回收委派')
    logs=call('admin','GET',PREFIX+'/logs',name='读取真实权限修改日志')
    actions={v['action'] for v in logs['items']}
    check('修改日志包含申请审批回收',{'permission:request','permission:approve','permission:revoke'}<=actions)


async def main():
    settings=MigrationSettings()
    if settings.mysql.host!='127.0.0.1' or settings.mysql.database!='blm_ai_platform':
        raise RuntimeError('Only local platform database allowed')
    engine=create_mysql_engine(settings.mysql)
    CREDS['admin']=json.loads(os.environ['BLM_VERIFY_ADMIN'])
    directory=Path(os.environ['LOCALAPPDATA'])/'blm-ai-platform'/'runs'/('permission-verification-'+RUN)
    directory.mkdir(parents=True)
    try:
        await setup(engine)
        run_checks()
    except Exception as error:
        check('验收流程完整执行',False,error_type=type(error).__name__)
        print('Verification interrupted: '+type(error).__name__,flush=True)
    finally:
        try:
            await cleanup(engine)
            await database_checks(engine)
            check('测试身份与授权已停用',True)
        except Exception as error:
            check('测试身份与授权已停用',False,error_type=type(error).__name__)
        for client in CLIENTS.values():
            try: client.post('/api/v1/auth/logout')
            except httpx.HTTPError: pass
            client.close()
        await engine.dispose()
        summary=dict(run=RUN,passed=sum(r['passed'] for r in RESULTS),failed=sum(not r['passed'] for r in RESULTS),
                     paid_model_calls=0,results=RESULTS)
        output=directory/'results.json';output.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(dict(passed=summary['passed'],failed=summary['failed'],artifact=str(output)),ensure_ascii=False),flush=True)
    return 1 if any(not r['passed'] for r in RESULTS) else 0


if __name__=='__main__':
    raise SystemExit(asyncio.run(main()))
