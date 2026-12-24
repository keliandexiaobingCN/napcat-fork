import io, sys, tarfile, hashlib, subprocess, os, tempfile

pkg = sys.argv[1]
tf = tarfile.open(pkg, 'r:gz')
m = tf.getmember('package/files/napcat/napcat.mjs')
data = tf.extractfile(m).read()
print('napcat.mjs in pkg:', len(data), 'bytes')
print('sha256:', hashlib.sha256(data).hexdigest())

src = data.decode('utf-8')
lines = src.split('\n')

checks = [
    ('table1 new key', '3.2.35-54395-arm64'),
    ('table1 send', '4AF347C'),
    ('table1 recv', '184D568'),
    ('table2 send', '842D18C'),
    ('table2 recv', '8430BCC'),
    ('version Vu', '&& "4.18.42" ||'),
    ('conn backoff marker', '_ncRetry'),
    ('kick backoff marker', 'let s = !1, a, k = 0, m = 0;'),
]
for name, needle in checks:
    print('  %-22s %-40s count=%d' % (name, needle, src.count(needle)))

# 打印新增的两条表项行号
for i, l in enumerate(lines):
    if '3.2.35-54395-arm64' in l:
        print('  LINE %d: %s' % (i + 1, l.strip()))
    if 'let s = !1, a, k = 0, m = 0;' in l:
        print('  LINE %d: %s' % (i + 1, l.strip()))
    if 'Math.min(i * Math.pow(2, k - 1), 6e5)' in l:
        print('  LINE %d: %s' % (i + 1, l.strip()))

# 语法检查
tmp = os.path.join(tempfile.gettempdir(), 'pkgcheck.mjs')
io.open(tmp, 'w', encoding='utf-8', newline='').write(src)
r = subprocess.run(['D:/工具/node/node', '--check', tmp], capture_output=True, text=True)
print('node --check:', 'OK' if r.returncode == 0 else 'FAIL\n' + r.stderr[:800])
os.unlink(tmp)

mm = tf.getmember('package/manifest.json')
print('manifest:', tf.extractfile(mm).read().decode('utf-8').strip())
