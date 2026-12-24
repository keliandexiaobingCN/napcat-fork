import io, json, sys

ok = True
for p in ['deploy/napcat.json', 'deploy/webui.json']:
    try:
        d = json.load(io.open(p, encoding='utf-8'))
        print('%-22s OK  keys=%d' % (p, len(d)))
    except Exception as e:
        ok = False
        print('%-22s FAIL %s' % (p, e))

# 与 schema 对齐检查
n = json.load(io.open('deploy/napcat.json', encoding='utf-8'))
schema_jA = {'fileLog','consoleLog','fileLogLevel','consoleLogLevel','packetBackend',
             'packetServer','o3HookMode','autoTimeSync','bypass'}
actual = {k for k in n if not k.startswith('_')}
print('\nnapcat.json  缺失:', schema_jA - actual or '无')
print('napcat.json  多余:', actual - schema_jA or '无')
print('bypass       字段:', sorted(n['bypass']))
bypass_schema = {'hook','window','module','process','container','js'}
print('bypass       缺失:', bypass_schema - set(n['bypass']) or '无')
print('bypass       多余:', set(n['bypass']) - bypass_schema or '无')

w = json.load(io.open('deploy/webui.json', encoding='utf-8'))
schema_K4 = {'host','port','token','loginRate','autoLoginAccount','theme','disableWebUI',
             'accessControlMode','ipWhitelist','ipBlacklist','enableXForwardedFor',
             'enable2FA','totpSecret'}
wactual = {k for k in w if not k.startswith('_')}
print('\nwebui.json   缺失(非必填):', schema_K4 - wactual)
print('webui.json   多余:', wactual - schema_K4 or '无')

print('\nRESULT:', 'PASS' if ok else 'FAIL')
sys.exit(0 if ok else 1)
