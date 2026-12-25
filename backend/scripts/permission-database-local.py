"""本地权限迁移配套的备份、最小授权与元数据回读，不调用应用或业务接口。"""

import asyncio
import json
import os
from datetime import datetime
from pathlib import Path
import subprocess
import sys

import sqlalchemy as sa

from blm_ai_platform.shared.db.connection import create_mysql_engine
from blm_ai_platform.shared.settings import MigrationSettings


async def main():
    operation=sys.argv[1]
    settings=MigrationSettings()
    if settings.mysql.host!='127.0.0.1' or settings.mysql.database!='blm_ai_platform':
        raise RuntimeError('只允许本地中台数据库')
    if operation=='backup':
        directory=Path(os.environ['LOCALAPPDATA'])/'blm-ai-platform'/'backups'/('permission-0025-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
        directory.mkdir(parents=True,exist_ok=False)
        output=directory/'blm_ai_platform.sql'
        environment={**os.environ,'MYSQL_PWD':settings.mysql.password.get_secret_value()}
        result=subprocess.run([r'C:\DevTools\mysql-8.4\bin\mysqldump.exe','--host=127.0.0.1','--port=3306',
            '--user='+settings.mysql.username,'--single-transaction','--no-tablespaces','--set-gtid-purged=OFF',
            '--result-file='+str(output),'blm_ai_platform'],env=environment,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        if result.returncode or not output.exists() or not output.stat().st_size:
            raise RuntimeError('备份失败；未执行迁移，厂商输出不回显以免泄露配置')
        print(json.dumps(dict(backup=str(output),bytes=output.stat().st_size),ensure_ascii=False))
        return
    engine=create_mysql_engine(settings.mysql)
    try:
        async with engine.begin() as db:
            if operation=='grants':
                directory=Path(__file__).resolve().parents[1]/'sql'
                sql='\n'.join((directory/name).read_text(encoding='utf-8') for name in ('20261225_0025_permission_grants.sql','20261225_0026_permission_grants.sql'))
                for line in sql.splitlines():
                    if line.startswith('GRANT '):await db.execute(sa.text(line.rstrip(';')))
                print('已执行0025、0026服务最小授权')
            elif operation=='readback':
                revision=await db.scalar(sa.text('SELECT version_num FROM alembic_version'))
                counts={}
                for table in ('fd_user_permission','fd_permission_resource','fd_resource_access','fd_admin_delegation',
                        'od_access_approval','sys_permission_log','fd_access_group','fd_client_application','fn_key_budget','fd_connector','fd_log_access_scope'):
                    counts[table]=await db.scalar(sa.text('SELECT COUNT(*) FROM '+table))
                ciphertext=await db.scalar(sa.text('SELECT COUNT(*) FROM fd_virtual_key WHERE secret_ciphertext IS NOT NULL'))
                missing_subjects=await db.scalar(sa.text('SELECT COUNT(*) FROM fd_virtual_key WHERE budget_subject_id=0'))
                print(json.dumps(dict(revision=revision,counts=counts,retrievable_keys=ciphertext,missing_key_budget_subjects=missing_subjects),ensure_ascii=False))
            else:raise RuntimeError('操作无效')
    finally:await engine.dispose()


asyncio.run(main())
