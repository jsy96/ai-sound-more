/* test_dsp.cjs — dsp.js 的 Node 冒烟测试（node test_dsp.cjs） */
'use strict';
const V = require('./dsp.js');

let failures = 0;
function ok(cond, msg) {
  if (cond) console.log('  PASS  ' + msg);
  else { failures++; console.error('  FAIL  ' + msg); }
}
function finite(a) {
  for (let i = 0; i < a.length; i += 1013) if (!Number.isFinite(a[i])) return false;
  return true;
}
function rms(a) {
  let s = 0; for (let i = 0; i < a.length; i++) s += a[i] * a[i];
  return Math.sqrt(s / Math.max(1, a.length));
}

// ---- 生成 440Hz 正弦 1s @48k ----
const sr = 48000, n = sr;
const sine = new Float32Array(n);
for (let i = 0; i < n; i++) sine[i] = 0.5 * Math.sin(2 * Math.PI * 440 * i / sr);

console.log('== 1. 重采样 ==');
{
  const y = V.resampleCubic(sine, 2);
  ok(y.length === Math.floor(n / 2), `速度2x 长度减半 (${y.length})`);
  ok(finite(y) && rms(y) > 0.3, `速度2x RMS=${rms(y).toFixed(3)}（音高应升八度）`);
  const z = V.resampleCubic(sine, 0.5);
  ok(z.length === n * 2, `速度0.5x 长度翻倍 (${z.length})`);
}

console.log('== 2. 变调（保时长） ==');
{
  const y = V.pitchShiftBuf(sine, 2, 85, sr);
  ok(y.length === n, '输出等长');
  // 双读头交叉淡化在颗粒边界有固有相位抵消（纯正弦约 -2dB），阈值放宽
  ok(finite(y) && rms(y) > 0.25, `升八度 RMS=${rms(y).toFixed(3)}（边界抵消属预期）`);
  // 过零率验证音高翻倍
  const zc = a => { let c = 0; for (let i = 1; i < a.length; i++) if ((a[i-1] < 0) !== (a[i] < 0)) c++; return c; };
  const ratioZC = zc(y) / zc(sine);
  ok(Math.abs(ratioZC - 2) < 0.15, `过零率比≈2（实测 ${ratioZC.toFixed(2)}）`);
  const d = V.pitchShiftBuf(sine, 0.5, 85, sr);
  const ratioZC2 = zc(d) / zc(sine);
  ok(Math.abs(ratioZC2 - 0.5) < 0.08, `降八度过零率比≈0.5（实测 ${ratioZC2.toFixed(2)}）`);
}

console.log('== 3. Biquad 系数 ==');
{
  const ls = V.biLowShelf(230, sr, 6);
  const dcLs = (ls[0] + ls[1] + ls[2]) / (1 + ls[3] + ls[4]);
  ok(Math.abs(dcLs - Math.pow(10, 6 / 20)) < 0.01, `低架+6dB 直流增益=${dcLs.toFixed(3)}（期望≈1.995）`);
  const nyLs = (ls[0] - ls[1] + ls[2]) / (1 - ls[3] + ls[4]);
  ok(Math.abs(nyLs - 1) < 0.01, `低架在奈奎斯特处增益≈1（实测 ${nyLs.toFixed(3)}）`);
  const hs = V.biHighShelf(3200, sr, 6);
  const dcHs = (hs[0] + hs[1] + hs[2]) / (1 + hs[3] + hs[4]);
  ok(Math.abs(dcHs - 1) < 0.01, `高架+6dB 直流增益≈1（实测 ${dcHs.toFixed(3)}）`);
  const hp = V.biHP(300, sr, 0.72);
  const dcHp = (hp[0] + hp[1] + hp[2]) / (1 + hp[3] + hp[4]);
  ok(Math.abs(dcHp) < 0.001, `高通300Hz 直流增益≈0（实测 ${dcHp.toFixed(5)}）`);
}

console.log('== 4. 电音修正音高吸附 ==');
{
  // 444Hz（比440高约15.6音分）应吸附到440 → ratio≈2^(-15.6/1200)≈0.991
  const s444 = new Float32Array(sr);
  for (let i = 0; i < sr; i++) s444[i] = 0.5 * Math.sin(2 * Math.PI * 444 * i / sr);
  const ratios = V.autotuneRatios(s444, sr, 1, 0, V.SCALES.chromatic);
  // 取中段均值
  let s = 0, c = 0;
  for (let i = sr * 0.3; i < sr * 0.9; i++) { s += ratios[i | 0]; c++; }
  const avg = s / c;
  const expect = Math.pow(2, (-(12 * Math.log2(444 / 440) * 100)) / 1200);
  ok(Math.abs(avg - expect) < 0.004, `444Hz 吸附比=${avg.toFixed(4)}（期望≈${expect.toFixed(4)}）`);
  // 静音输入 → 全 1
  const sil = new Float32Array(sr);
  const r2 = V.autotuneRatios(sil, sr, 1, 0, V.SCALES.chromatic);
  ok(r2.every(v => v === 1), '静音输入比恒为 1');
}

console.log('== 5. 完整管线 ==');
{
  const base = {
    reverse: false, autoTune: 0, atKey: 0, atScale: 'chromatic',
    semis: 0, speed: 1, harmUp: 0, harmDown: 0,
    lowcut: 0, highcut: 0, bassDb: 0, trebleDb: 0, wobble: 0,
    robotHz: 0, robotMix: 0, robotWave: 0,
    vibRate: 5, vibDepth: 0, tremRate: 0, tremDepth: 0,
    wow: 0, drive: 0, distMix: 0, noise: 0, whisper: 0,
    chorus: 0, echoTime: 0.25, echoFb: 0.35, echoMix: 0,
    revSize: 0.5, revMix: 0, comp: 0, widen: 0,
    norm: true, volDb: 0
  };

  // 花栗鼠
  let out = V.processPipeline([sine], sr, Object.assign({}, base, { semis: 7, trebleDb: 3 }));
  ok(out.length === 1 && out[0].length === n, `花栗鼠输出等长 (${out[0].length})`);
  ok(finite(out[0]), '花栗鼠无 NaN');
  let pk = 0; for (const v of out[0]) pk = Math.max(pk, Math.abs(v));
  ok(Math.abs(pk - 0.891) < 0.02, `归一化峰值≈0.891（实测 ${pk.toFixed(3)}）`);

  // 大杂烩：电音+和声+机器人+回声+混响+失真+合唱+气声
  const kitchen = Object.assign({}, base, {
    autoTune: 1, harmUp: 0.3, harmDown: 0.2,
    robotHz: 45, robotMix: 0.5, robotWave: 1,
    echoTime: 0.4, echoFb: 0.5, echoMix: 0.4,
    revSize: 0.85, revMix: 0.4, drive: 6, distMix: 0.4,
    chorus: 0.5, whisper: 0.3, comp: 0.5, widen: 0.6, wow: 0.4
  });
  const t0 = Date.now();
  out = V.processPipeline([sine], sr, kitchen);
  const ms = Date.now() - t0;
  ok(finite(out[0]), '全家桶单声道入 → 无 NaN');
  ok(out.length === 2, `混响+声场后变立体声 (chs=${out.length})`);
  ok(out[0].length > n, `带尾巴长度 (${out[0].length})`);
  console.log(`  INFO  全家桶 1s 立体声耗时 ${ms}ms（含电音修正）`);

  // 倒放
  out = V.processPipeline([sine], sr, Object.assign({}, base, { reverse: true }));
  ok(Math.abs(out[0][n - 1] - sine[0]) < 1e-3, '倒放首尾对应');

  // 速度
  out = V.processPipeline([sine], sr, Object.assign({}, base, { speed: 1.5 }));
  ok(Math.abs(out[0].length - n / 1.5) <= 1, `速度1.5 长度 (${out[0].length})`);
}

console.log(failures === 0 ? '\n全部通过 ✔' : `\n${failures} 项失败 ✘`);
process.exit(failures === 0 ? 0 : 1);
