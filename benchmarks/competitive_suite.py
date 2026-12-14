#!/usr/bin/env python3
import json, pathlib, sys
framework=sys.argv[1]
assert framework in ('laravel','symfony')
probes=[]
for identity in ('alpha',None,'beta',None,'gamma',None,'delta',None):
    fields=dict(identity=identity,header=identity,cookie=identity)
    headers={}
    if identity:headers={'X-Fixture-Identity':identity,'Cookie':'fixture='+identity}
    if framework=='laravel':fields['scope']=identity
    fields.update(query=identity,body=identity,auth=('Bearer synthetic-'+identity) if identity else None)
    case=dict(path='/probe',headers=headers,expected_json=fields,absent_auth_equivalence=True)
    if identity:
        case.update(path='/probe?canary='+identity,method='POST',body=json.dumps({'payload':identity}))
        headers.update({'Authorization':'Bearer synthetic-'+identity,'Content-Type':'application/json'})
    probes.append(case)
if framework=='laravel':
    workload='{"identity":null,"scope":null,"cookie":null,"header":null,"boot":null,"autoload":null}'
    key='SAKER_FIXTURE_LOCAL_APP'
    env=dict(APP_ENV='testing',APP_DEBUG='false',APP_KEY='base64:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=',SESSION_DRIVER='array',CACHE_STORE='array',LOG_CHANNEL='stderr')
else:
    workload='{"identity":null,"header":null,"cookie":null,"boot":null,"autoload":null}'
    key='SAKER_SYMFONY_LOCAL'
    env=dict(APP_ENV='prod',APP_DEBUG='0')
suite=dict(callback=True,probes=probes,workloads=[dict(name='routing-state',path='/probe?bench=1',expected=workload)],json_markers=dict(boot='boot',autoload='autoload'),environment=env,local_env={key:'1'},warm_env={key:'0'})
if '--sandbox' in sys.argv[3:]:
    assert framework=='laravel' and '--official-octane' in sys.argv[3:]
    suite['sandbox']=True
    suite['callback_modes']=['local','warm','sandbox']
if '--official-octane' in sys.argv[3:]:
    assert framework=='laravel'
    suite['official_octane']=True
if '--symfony-sandbox' in sys.argv[3:]:
    assert framework=='symfony' and '--official-symfony' in sys.argv[3:]
    suite['symfony_sandbox']=True
    suite['callback_modes']=['local','warm','sandbox']
    extra=[]
    for i in range(32):
        token='sandbox-'+str(i) if i%2==0 else None
        value='route-'+str(i)
        extra.append(dict(path='/__sandbox/'+value,headers={'X-Fixture-Identity':token} if token else {},
            expected_json=dict(previous=None,identity=token,route=value,kernel_binding=True)))
    suite['sandbox_probes']=extra
if '--official-symfony' in sys.argv[3:]:
    assert framework=='symfony'
    suite['official_symfony']=True
pathlib.Path(sys.argv[2]).write_text(json.dumps(suite,indent=2))
