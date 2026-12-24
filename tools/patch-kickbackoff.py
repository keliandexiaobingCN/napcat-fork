import io, sys, re

src_path = sys.argv[1]
out_path = sys.argv[2]

src = io.open(src_path, encoding='utf-8').read()

# ---- 1) 声明处加两个计数器：k=连踢次数, m=上次被踢时间
old1 = """  selfOfflineDelayMs: o = 6e4
}) {
  let s = !1, a;"""
new1 = """  selfOfflineDelayMs: o = 6e4
}) {
  let s = !1, a, k = 0, m = 0;"""

n1 = src.count(old1)
print('anchor1 count =', n1)
if n1 != 1:
    sys.exit('anchor1 not unique/found')

src = src.replace(old1, new1)

# ---- 2) 退避：连踢指数退避 + 抖动 + 1 小时静默自动归零
old2 = "    }, u ? o : i);"
new2 = ("    }, u ? (Date.now() - m > 36e5 && (k = 0), m = Date.now(), o)\n"
        "        : (Date.now() - m > 36e5 && (k = 0), m = Date.now(), k++, "
        "Math.min(i * Math.pow(2, k - 1), 6e5) * (1 - 0.2 + Math.random() * 0.4)));")

n2 = src.count(old2)
print('anchor2 count =', n2)
if n2 != 1:
    sys.exit('anchor2 not unique/found')

src = src.replace(old2, new2)

io.open(out_path, 'w', encoding='utf-8', newline='').write(src)
print('written', out_path, len(src))
