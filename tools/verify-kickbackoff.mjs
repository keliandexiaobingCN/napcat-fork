// 验证被踢重连退避：直接从源码摘出表达式逻辑做等价重算
const base = 3500, cap = 6e5, win = 36e5;

function simulate(n, gapMs = 0) {
  let k = 0, m = 0;
  const out = [];
  const t0 = Date.now();
  for (let i = 0; i < n; i++) {
    // 模拟：每次被踢发生在 t0 + i*gapMs 之后
    const now = t0 + (i + 1) * gapMs;
    const fak = (now - m > win) && (k = 0);
    m = now;
    k++;
    const delay = Math.min(base * Math.pow(2, k - 1), cap) * (1 - 0.2 + Math.random() * 0.4);
    out.push({ round: k, delay: Math.round(delay) });
  }
  return out;
}

console.log('=== 连续被踢（间隔 < 1h，计数持续累加）===');
const a = simulate(12, 60_000);
for (const r of a) {
  const s = r.delay / 1000;
  console.log(`第 ${String(r.round).padStart(2)} 次  延迟 ${String(r.delay).padStart(6)} ms  (${s.toFixed(1)} s)`);
}
const totalA = a.reduce((s, r) => s + r.delay, 0);
console.log(`前 12 次累计等待 ${(totalA / 1000 / 60).toFixed(1)} 分钟`);
console.log(`第 9 次起封顶，稳态约 ${(3600 / 600).toFixed(1)} 次/小时\n`);

console.log('=== 对比：原版固定 3500ms ===');
console.log(`前 12 次累计 ${(12 * 3500 / 1000 / 60).toFixed(2)} 分钟，稳态 ${(3600 / 3.5).toFixed(0)} 次/小时\n`);

console.log('=== 抖动边界（10 万次采样，检查是否越界 ±20%）===');
let lo = Infinity, hi = -Infinity, bad = 0;
for (let i = 0; i < 100000; i++) {
  const exp = Math.min(base, cap);
  const d = exp * (1 - 0.2 + Math.random() * 0.4);
  lo = Math.min(lo, d); hi = Math.max(hi, d);
  if (d < exp * 0.8 - 1e-9 || d > exp * 1.2 + 1e-9) bad++;
}
console.log(`k=1 延迟范围 ${Math.round(lo)} .. ${Math.round(hi)} ms（理论 2800 .. 4200），越界 ${bad} 次`);

console.log('\n=== 1 小时静默后计数归零 ===');
{
  let k = 0, m = 0;
  const now1 = Date.now(); (now1 - m > win) && (k = 0); m = now1; k++;
  console.log(`第一次 k=${k}`);
  const now2 = now1 + 40 * 60_000; (now2 - m > win) && (k = 0); m = now2; k++;
  console.log(`40 分钟后再被踢 k=${k}（<1h，累加）`);
  const now3 = now2 + 70 * 60_000; (now3 - m > win) && (k = 0); m = now3; k++;
  console.log(`再隔 70 分钟被踢 k=${k}（>1h，归零后从 1 开始）`);
}
