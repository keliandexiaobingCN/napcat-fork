// 复验修正后的退避曲线
const CAP = 300000, BASE = 5000, JITTER = 0.2;

function delay(retry) {
  return Math.min(BASE * Math.pow(2, retry - 1), CAP)
       * (1 - JITTER + Math.random() * (2 * JITTER));
}

console.log("retry  裸延迟(ms)   实际范围(ms)        状态");
console.log("-".repeat(58));
let total = 0;
for (let n = 1; n <= 14; n++) {
  const raw = BASE * Math.pow(2, n - 1);
  const capped = Math.min(raw, CAP);
  const lo = capped * (1 - JITTER), hi = capped * (1 + JITTER);
  console.log(
    String(n).padEnd(6) +
    String(Math.round(raw)).padEnd(13) +
    (Math.round(lo) + "-" + Math.round(hi)).padEnd(20) +
    (raw > CAP ? "已封顶" : "")
  );
  total += (lo + hi) / 2;
}
console.log("\n前 14 次累计等待: " + (total / 60000).toFixed(1) + " 分钟");
console.log("固定 5 秒策略下 14 次 = 1.2 分钟（每小时 720 次尝试）");
console.log("退避后稳态: 每小时约 " + Math.ceil(3600000 / (CAP * 1.0)) + " 次（含抖动）");

// 边界校验
let bad = 0;
for (let i = 0; i < 50000; i++) {
  const r = 1 + Math.floor(Math.random() * 20);
  const d = delay(r);
  const capped = Math.min(BASE * Math.pow(2, r - 1), CAP);
  if (d < capped * 0.8 - 1e-6 || d > capped * 1.2 + 1e-6) bad++;
  if (d > CAP * 1.2 + 1e-6) bad++;
}
console.log("\n50000 次采样越界数: " + bad + (bad === 0 ? "  ✓" : "  ✗"));
