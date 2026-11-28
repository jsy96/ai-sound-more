/* =========================================================================
 * dsp.js — 唱歌变声网页的纯 DSP 核心（无 DOM 依赖，可在 Node 中单测）
 * 项目: ai-sound-more/web  版本: v1.0.261128-1
 * 处理管线: 倒放 → 电音修正 → 音高移动 → 速度重采样 → 八度和声 →
 *           EQ(高通/低架/高架/低通/水波滤波) → 抖晃 → 颤音 → 机器人环形调制 →
 *           颤幅 → 失真 → 噪声 → 气声 → 合唱 → 回声 → 混响 → 压缩 → 声场 → 归一
 * ========================================================================= */
(function (global) {
  'use strict';

  var PI = Math.PI;
  var TWO_PI = 2 * PI;

  function db2lin(db) { return Math.pow(10, db / 20); }
  function clamp(v, a, b) { return v < a ? a : (v > b ? b : v); }

  /* ---------------- 线性插值取样（越界补零） ---------------- */
  function sampLin(x, r) {
    var n = x.length;
    if (r < 0 || r > n - 1) return 0;
    var i = r | 0, f = r - i;
    var a = x[i], b = (i + 1 < n) ? x[i + 1] : 0;
    return a + (b - a) * f;
  }

  /* ---------------- 立方 Hermite 重采样 ----------------
   * ratio = 读入步进 / 输出步进。ratio>1 → 时长变短、音高变高（快进）。
   * 输出长度 = floor(n / ratio)
   */
  function resampleCubic(x, ratio) {
    if (Math.abs(ratio - 1) < 1e-9) return x;
    var n = x.length, nOut = Math.max(1, Math.floor(n / ratio));
    var y = new Float32Array(nOut);
    for (var j = 0; j < nOut; j++) {
      var pos = j * ratio;
      var i1 = Math.floor(pos), t = pos - i1;
      var i0 = i1 - 1, i2 = i1 + 1, i3 = i1 + 2;
      var xm1 = (i0 >= 0 && i0 < n) ? x[i0] : 0;
      var x0 = (i1 >= 0 && i1 < n) ? x[i1] : 0;
      var x1 = (i2 >= 0 && i2 < n) ? x[i2] : 0;
      var x2 = (i3 >= 0 && i3 < n) ? x[i3] : 0;
      var c0 = x0;
      var c1 = 0.5 * (x1 - xm1);
      var c2 = xm1 - 2.5 * x0 + 2 * x1 - 0.5 * x2;
      var c3 = 0.5 * (x2 - xm1) + 1.5 * (x0 - x1);
      y[j] = c0 + t * (c1 + t * (c2 + t * c3));
    }
    return y;
  }

  /* ---------------- 双读头交叉淡化变调（保持时长） ----------------
   * 经典“旋转磁头”法：两个读指针以 ratio 速度前进，各配 sin² 窗，
   * 权重恒好互补（sin²θ + cos²θ = 1），跳变发生在权重为零处 → 无咔哒声。
   * ratio 可以是常数，也可以是逐样本数组（电音修正用）。
   */
  function pitchShiftBuf(x, ratio, grainMs, sr) {
    var useArr = (typeof ratio !== 'number');
    if (!useArr && Math.abs(ratio - 1) < 1e-4) return x;
    var G = Math.max(16, Math.round(grainMs / 1000 * sr));
    var n = x.length;
    var y = new Float32Array(n);
    if (useArr) {
      var flat = true;
      for (var q = 0; q < n; q += 97) { if (Math.abs(ratio[q] - 1) > 1e-4) { flat = false; break; } }
      if (flat) return x;
    }
    var rA = 0, rB = G / 2;
    for (var i = 0; i < n; i++) {
      var rt = useArr ? ratio[i] : ratio;
      var dA = i - rA, dB = i - rB;
      while (dA <= 0) dA += G; while (dA > G) dA -= G;
      while (dB <= 0) dB += G; while (dB > G) dB -= G;
      rA = i - dA; rB = i - dB;
      var sA = Math.sin(PI * dA / G), sB = Math.sin(PI * dB / G);
      y[i] = sA * sA * sampLin(x, rA) + sB * sB * sampLin(x, rB);
      rA += rt; rB += rt;
    }
    return y;
  }

  /* ---------------- 音高检测 + 音阶吸附（电音修正） ----------------
   * 16 kHz 降采样 → 分帧归一化自相关求 f0 → 换算 MIDI 吸附到音阶 →
   * 生成逐样本变调比数组。返回 Float32Array(len)，未发声处为 1。
   */
  var SCALES = {
    chromatic: [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11],
    major: [0, 2, 4, 5, 7, 9, 11],
    minor: [0, 2, 3, 5, 7, 8, 10]
  };

  function autotuneRatios(x, sr, strength, rootPc, scaleArr) {
    var dsr = 16000;
    var dx = resampleCubic(x, sr / dsr);
    var win = 1024, hop = 480;
    var minLag = 20, maxLag = Math.min(230, Math.floor(win * 0.35));
    var nFrames = Math.max(1, Math.floor((dx.length - win - maxLag) / hop) + 1);
    var fr = new Float32Array(nFrames + 2); fr.fill(1);
    var gE = 0;
    for (var e = 0; e < dx.length; e++) gE += dx[e] * dx[e];
    gE = Math.sqrt(gE / Math.max(1, dx.length));
    var anyVoiced = false;
    for (var k = 0; k < nFrames; k++) {
      var f = k * hop;
      var fe = 0;
      for (var i0 = f; i0 < f + win; i0++) fe += dx[i0] * dx[i0];
      fe = Math.sqrt(fe / win);
      if (fe < gE * 0.06) continue;
      var r0 = 0;
      for (var i1 = f; i1 < f + win; i1++) r0 += dx[i1] * dx[i1];
      var bestLag = -1, bestR = 0;
      for (var lag = minLag; lag <= maxLag; lag++) {
        var r = 0, rr = 0;
        for (var i2 = f; i2 < f + win; i2++) {
          var v = dx[i2], w = dx[i2 + lag];
          r += v * w; rr += w * w;
        }
        var nrm = r / Math.sqrt(r0 * rr + 1e-12);
        if (nrm > bestR) { bestR = nrm; bestLag = lag; }
      }
      if (bestLag > 0 && bestR > 0.6) {
        var f0v = dsr / bestLag;
        var midi = 69 + 12 * Math.log2(f0v / 440);
        var best = null, bestD = 1e9;
        for (var m = Math.floor(midi) - 1; m <= Math.floor(midi) + 2; m++) {
          var pc = ((m % 12) + 12) % 12;
          if (scaleArr.indexOf(((pc - rootPc) % 12 + 12) % 12) >= 0) {
            var dd = Math.abs(m - midi);
            if (dd < bestD) { bestD = dd; best = m; }
          }
        }
        if (best !== null) {
          var cents = (best - midi) * 100;
          fr[k + 1] = Math.pow(2, cents * strength / 1200);
          anyVoiced = true;
        }
      }
    }
    var ratios = new Float32Array(x.length);
    if (!anyVoiced) return ratios.fill(1);
    // 三点平滑，避免逐帧跳变
    var sm = new Float32Array(nFrames + 2);
    for (var k2 = 0; k2 < nFrames + 2; k2++) {
      var a = fr[Math.max(0, k2 - 1)], b = fr[k2], c = fr[Math.min(nFrames + 1, k2 + 1)];
      sm[k2] = (a + b + c) / 3;
    }
    var pos = dsr / (sr * hop); // 原始采样点 i 对应帧位置 = i * pos
    for (var i = 0; i < x.length; i++) {
      var fp = i * pos;
      var kk = Math.floor(fp);
      var tt = fp - kk;
      var ra = sm[clamp(kk, 0, nFrames + 1)], rb = sm[clamp(kk + 1, 0, nFrames + 1)];
      ratios[i] = ra + (rb - ra) * tt;
    }
    return ratios;
  }

  /* ---------------- Biquad（RBJ 公式） ---------------- */
  function biLP(f, sr, Q) {
    Q = Q || 0.707;
    var w0 = TWO_PI * f / sr, cs = Math.cos(w0), sn = Math.sin(w0), al = sn / (2 * Q);
    var a0 = 1 + al;
    return [(1 - cs) / 2 / a0, (1 - cs) / a0, (1 - cs) / 2 / a0, -2 * cs / a0, (1 - al) / a0];
  }
  function biHP(f, sr, Q) {
    Q = Q || 0.707;
    var w0 = TWO_PI * f / sr, cs = Math.cos(w0), sn = Math.sin(w0), al = sn / (2 * Q);
    var a0 = 1 + al;
    return [(1 + cs) / 2 / a0, -(1 + cs) / a0, (1 + cs) / 2 / a0, -2 * cs / a0, (1 - al) / a0];
  }
  function biLowShelf(f, sr, dB) {
    var A = Math.pow(10, dB / 40);
    var w0 = TWO_PI * f / sr, cs = Math.cos(w0), sn = Math.sin(w0);
    var al = sn / 2 * Math.sqrt((A + 1 / A) * 0 + 2); // S=1
    var sqA = 2 * Math.sqrt(A) * al;
    var a0 = (A + 1) + (A - 1) * cs + sqA;
    return [
      (A * ((A + 1) - (A - 1) * cs + sqA)) / a0,
      (2 * A * ((A - 1) - (A + 1) * cs)) / a0,
      (A * ((A + 1) - (A - 1) * cs - sqA)) / a0,
      (-2 * ((A - 1) + (A + 1) * cs)) / a0,
      ((A + 1) + (A - 1) * cs - sqA) / a0
    ];
  }
  function biHighShelf(f, sr, dB) {
    var A = Math.pow(10, dB / 40);
    var w0 = TWO_PI * f / sr, cs = Math.cos(w0), sn = Math.sin(w0);
    var al = sn / 2 * Math.sqrt((A + 1 / A) * 0 + 2);
    var sqA = 2 * Math.sqrt(A) * al;
    var a0 = (A + 1) - (A - 1) * cs + sqA;
    return [
      (A * ((A + 1) + (A - 1) * cs + sqA)) / a0,
      (-2 * A * ((A - 1) + (A + 1) * cs)) / a0,
      (A * ((A + 1) + (A - 1) * cs - sqA)) / a0,
      (2 * ((A - 1) - (A + 1) * cs)) / a0,
      ((A + 1) - (A - 1) * cs - sqA) / a0
    ];
  }
  function applyBiquad(x, c) {
    var b0 = c[0], b1 = c[1], b2 = c[2], a1 = c[3], a2 = c[4];
    var x1 = 0, x2 = 0, y1 = 0, y2 = 0;
    var n = x.length, y = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var xi = x[i];
      var yi = b0 * xi + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2;
      x2 = x1; x1 = xi; y2 = y1; y1 = yi; y[i] = yi;
    }
    return y;
  }

  /* ---------------- 水波低通（水下效果） ---------------- */
  function wobbleFx(x, sr, amt) {
    if (amt <= 0.02) return x;
    var n = x.length, y = new Float32Array(n);
    var x1 = 0, x2 = 0, y1 = 0, y2 = 0, c = null;
    for (var i = 0; i < n; i++) {
      if ((i & 31) === 0) {
        var ph = Math.sin(TWO_PI * 0.45 * i / sr);
        var fc = (1600 - 900 * amt) * (1 + 0.55 * amt * ph);
        c = biLP(Math.max(140, fc), sr, 0.9);
      }
      var xi = x[i];
      var yi = c[0] * xi + c[1] * x1 + c[2] * x2 - c[3] * y1 - c[4] * y2;
      x2 = x1; x1 = xi; y2 = y1; y1 = yi; y[i] = yi;
    }
    return y;
  }

  /* ---------------- 抖晃（wow & flutter，老唱片/磁带） ---------------- */
  function wowFx(x, sr, amt) {
    var base = 0.008 * sr, dep = 0.0016 * amt * sr;
    var n = x.length, y = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var d = base + dep * (0.6 * Math.sin(TWO_PI * 0.6 * i / sr) + 0.4 * Math.sin(TWO_PI * 2.7 * i / sr + 1.3));
      y[i] = sampLin(x, i - d);
    }
    return y;
  }

  /* ---------------- 颤音（音高 LFO，调制延迟线） ---------------- */
  function vibratoFx(x, sr, rate, depthMs) {
    if (depthMs <= 0.05) return x;
    var base = 0.006 * sr, dep = depthMs / 1000 * sr;
    var n = x.length, y = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var d = base + dep * Math.sin(TWO_PI * rate * i / sr);
      y[i] = sampLin(x, i - d);
    }
    return y;
  }

  /* ---------------- 机器人（环形调制） ---------------- */
  function ringModFx(x, sr, hz, mix, square) {
    var n = x.length, y = new Float32Array(n);
    var w = TWO_PI * hz / sr;
    for (var i = 0; i < n; i++) {
      var cv = Math.sin(w * i);
      if (square) cv = (cv >= 0 ? 1 : -1) * 0.7;
      y[i] = (1 - mix) * x[i] + mix * x[i] * cv;
    }
    return y;
  }

  /* ---------------- 颤幅（tremolo） ---------------- */
  function tremoloFx(x, sr, rate, depth) {
    var n = x.length, y = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var lfo = 0.5 - 0.5 * Math.cos(TWO_PI * rate * i / sr);
      y[i] = x[i] * (1 - depth * lfo);
    }
    return y;
  }

  /* ---------------- 失真（tanh 软削波） ---------------- */
  function distFx(x, sr, drive, mix) {
    var k = 1 + drive;
    var normK = Math.tanh(k);
    var n = x.length, y = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var d = Math.tanh(x[i] * k) / normK;
      y[i] = (1 - mix) * x[i] + mix * d;
    }
    return y;
  }

  /* ---------------- 噪声 / 唱片爆点 ---------------- */
  function noiseFx(x, sr, amt, crackle) {
    var n = x.length, y = new Float32Array(n);
    var env = 0, pop = 0;
    for (var i = 0; i < n; i++) {
      var ax = Math.abs(x[i]);
      env = ax > env ? 0.5 * (env + ax) : 0.92 * env + 0.08 * ax;
      var nz = (Math.random() * 2 - 1) * 0.3 * amt * Math.min(1, env * 6);
      if (crackle && Math.random() < amt * 0.0008) pop = 1;
      pop *= 0.94;
      nz += pop * 0.5 * amt;
      y[i] = x[i] + nz;
    }
    return y;
  }

  /* ---------------- 气声耳语 ---------------- */
  function whisperFx(x, sr, m) {
    if (m <= 0.02) return x;
    var n = x.length;
    var hp = applyBiquad(x, biHP(240, sr, 0.7));
    var nzArr = new Float32Array(n);
    for (var r = 0; r < n; r++) nzArr[r] = Math.random() * 2 - 1;
    var nz = applyBiquad(nzArr, biHP(900, sr, 0.7));
    var y = new Float32Array(n);
    var env = 0;
    for (var i = 0; i < n; i++) {
      var ax = Math.abs(x[i]);
      env = ax > env ? 0.4 * env + 0.6 * ax : 0.985 * env + 0.015 * ax;
      y[i] = (1 - m) * x[i] + m * (hp[i] * 0.75 + nz[i] * Math.min(1.4, env * 4) * 1.4);
    }
    return y;
  }

  /* ---------------- 合唱（3 声部 LFO 延迟） ---------------- */
  function chorusFx(x, sr, depth) {
    if (depth <= 0.03) return x;
    var voices = [
      { d: 0.013, r: 0.29, ph: 0 },
      { d: 0.019, r: 0.41, ph: 2.1 },
      { d: 0.026, r: 0.57, ph: 4.2 }
    ];
    var n = x.length, y = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var s = x[i] * (1 - 0.35 * depth);
      for (var v = 0; v < 3; v++) {
        var vv = voices[v];
        var d = (vv.d + 0.0028 * Math.sin(TWO_PI * vv.r * i / sr + vv.ph)) * sr;
        s += sampLin(x, i - d) * 0.33 * depth;
      }
      y[i] = s;
    }
    return y;
  }

  /* ---------------- 回声（阻尼反馈延迟） ---------------- */
  function echoFx(x, sr, time, fb, mix) {
    if (mix <= 0.01) return x;
    var D = Math.max(1, Math.round(time * sr));
    var buf = new Float32Array(D);
    var n = x.length, y = new Float32Array(n);
    var j = 0, lp = 0;
    var fbc = Math.min(0.88, fb);
    for (var i = 0; i < n; i++) {
      var v = buf[j];
      lp += 0.42 * (v - lp);
      buf[j] = x[i] + lp * fbc;
      y[i] = x[i] * (1 - mix) + lp * mix;
      j++; if (j >= D) j = 0;
    }
    return y;
  }

  /* ---------------- 混响（Schroeder：8 梳状 + 4 全通） ---------------- */
  function reverbFx(x, sr, size, mix, chOffset) {
    if (mix <= 0.01) return x;
    var scale = sr / 44100;
    var combT = [1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617];
    var apT = [556, 441, 341, 225];
    var fb = 0.77 + 0.17 * clamp(size, 0, 1);
    var combs = [], aps = [];
    for (var i = 0; i < combT.length; i++) combs.push({ buf: new Float32Array(Math.max(4, Math.round(combT[i] * scale)) + chOffset), i: 0 });
    for (var a = 0; a < apT.length; a++) aps.push({ buf: new Float32Array(Math.max(4, Math.round(apT[a] * scale)) + chOffset), i: 0 });
    var n = x.length, y = new Float32Array(n);
    for (var s = 0; s < n; s++) {
      var xin = x[s], sum = 0;
      for (var c = 0; c < combs.length; c++) {
        var cb = combs[c];
        var v = cb.buf[cb.i];
        cb.buf[cb.i] = xin + v * fb;
        sum += v;
      }
      sum *= 0.25;
      for (var p = 0; p < aps.length; p++) {
        var ap = aps[p];
        var av = ap.buf[ap.i];
        var o = -sum + av;
        ap.buf[ap.i] = sum + av * 0.5;
        sum = o;
      }
      y[s] = xin * (1 - mix) + sum * mix;
      for (var c2 = 0; c2 < combs.length; c2++) { combs[c2].i++; if (combs[c2].i >= combs[c2].buf.length) combs[c2].i = 0; }
      for (var p2 = 0; p2 < aps.length; p2++) { aps[p2].i++; if (aps[p2].i >= aps[p2].buf.length) aps[p2].i = 0; }
    }
    return y;
  }

  /* ---------------- 压缩 ---------------- */
  function compFx(x, sr, amt) {
    if (amt <= 0.02) return x;
    var aA = Math.exp(-1 / (sr * 0.008)), aR = Math.exp(-1 / (sr * 0.16));
    var thr = 0.28, env = 0;
    var n = x.length, y = new Float32Array(n);
    for (var i = 0; i < n; i++) {
      var ax = Math.abs(x[i]);
      env = ax > env ? aA * env + (1 - aA) * ax : aR * env + (1 - aR) * ax;
      var g = 1;
      if (env > thr) g = Math.pow(thr / env, amt);
      y[i] = x[i] * g;
    }
    return y;
  }

  /* ---------------- 声场扩展（单声道→Haas 双声道 / 立体声→M/S） ---------------- */
  function widenFx(chs, sr, amt) {
    if (amt <= 0.02 || chs.length === 0) return chs;
    if (chs.length === 1) {
      var x = chs[0], n = x.length;
      var d = 0.014 * amt * sr;
      var R = new Float32Array(n);
      for (var i = 0; i < n; i++) R[i] = sampLin(x, i - d) * 0.95;
      return [x, R];
    }
    var L = chs[0], Rr = chs[1], m = L.length;
    for (var j = 0; j < m; j++) {
      var mid = (L[j] + Rr[j]) * 0.5;
      var side = (L[j] - Rr[j]) * 0.5 * (1 + 1.4 * amt);
      L[j] = mid + side; Rr[j] = mid - side;
    }
    return chs;
  }

  /* ---------------- 收尾：归一化 + 音量 + 边缘淡出 ---------------- */
  function finishFx(x, sr, norm, volDb) {
    var peak = 0;
    for (var i = 0; i < x.length; i++) { var v = Math.abs(x[i]); if (v > peak) peak = v; }
    var g = 1;
    if (norm && peak > 1e-6) g = 0.891 / peak;
    g *= db2lin(volDb || 0);
    var n = x.length;
    var fd = Math.min(Math.round(sr * 0.003), (n / 2) | 0);
    var y = new Float32Array(n);
    for (var j = 0; j < n; j++) {
      var o = x[j] * g;
      if (j < fd) o *= j / fd;
      if (j >= n - fd) o *= (n - j) / fd;
      y[j] = o < -1 ? -1 : (o > 1 ? 1 : o);
    }
    return y;
  }

  /* ---------------- 总管线 ---------------- */
  function processPipeline(chs, sr, P) {
    var cs = chs.map(function (c) { return c; });

    if (P.reverse) cs = cs.map(function (x) { return x.slice().reverse(); });

    if (P.autoTune > 0.02) {
      var scaleArr = SCALES[P.atScale] || SCALES.chromatic;
      var ratios = autotuneRatios(cs[0], sr, P.autoTune, P.atKey | 0, scaleArr);
      cs = cs.map(function (x) { return pitchShiftBuf(x, ratios, 55, sr); });
    }

    if (Math.abs(P.semis) > 0.01) {
      var rr = Math.pow(2, P.semis / 12);
      cs = cs.map(function (x) { return pitchShiftBuf(x, rr, 85, sr); });
    }

    if (Math.abs(P.speed - 1) > 0.005) {
      cs = cs.map(function (x) { return resampleCubic(x, P.speed); });
    }

    if (P.harmUp > 0.01 || P.harmDown > 0.01) {
      cs = cs.map(function (x) {
        var y = Float32Array.from(x);
        if (P.harmUp > 0.01) {
          var up = pitchShiftBuf(x, 2, 85, sr);
          for (var i = 0; i < y.length; i++) y[i] += up[i] * P.harmUp;
        }
        if (P.harmDown > 0.01) {
          var dn = pitchShiftBuf(x, 0.5, 85, sr);
          for (var j = 0; j < y.length; j++) y[j] += dn[j] * P.harmDown;
        }
        return y;
      });
    }

    cs = cs.map(function (x) {
      if (P.lowcut > 20) x = applyBiquad(x, biHP(P.lowcut, sr, 0.72));
      if (Math.abs(P.bassDb) > 0.3) x = applyBiquad(x, biLowShelf(230, sr, P.bassDb));
      if (Math.abs(P.trebleDb) > 0.3) x = applyBiquad(x, biHighShelf(3200, sr, P.trebleDb));
      if (P.highcut > 1000 && P.highcut < sr / 2 - 1500) x = applyBiquad(x, biLP(P.highcut, sr, 0.72));
      if (P.wobble > 0.02) x = wobbleFx(x, sr, P.wobble);
      return x;
    });

    if (P.wow > 0.02) cs = cs.map(function (x) { return wowFx(x, sr, P.wow); });
    if (P.vibDepth > 0.05) cs = cs.map(function (x) { return vibratoFx(x, sr, P.vibRate || 5, P.vibDepth); });
    if (P.robotMix > 0.02 && P.robotHz > 0) cs = cs.map(function (x) { return ringModFx(x, sr, P.robotHz, P.robotMix, P.robotWave === 1); });
    if (P.tremRate > 0.05 && P.tremDepth > 0.02) cs = cs.map(function (x) { return tremoloFx(x, sr, P.tremRate, P.tremDepth); });
    if (P.distMix > 0.02 && P.drive > 0) cs = cs.map(function (x) { return distFx(x, sr, P.drive, P.distMix); });
    if (P.noise > 0.002) cs = cs.map(function (x) { return noiseFx(x, sr, P.noise, !!P.crackle); });
    if (P.whisper > 0.02) cs = cs.map(function (x) { return whisperFx(x, sr, P.whisper); });
    if (P.chorus > 0.03) cs = cs.map(function (x) { return chorusFx(x, sr, P.chorus); });

    // 回声/混响需要尾巴：补零延长
    var tail = (P.echoMix > 0.02 ? Math.min(2, (P.echoTime || 0.25) * 4) : 0) + (P.revMix > 0.02 ? 1.8 : 0);
    if (tail > 0) {
      var pad = Math.round(tail * sr);
      cs = cs.map(function (x) {
        var y2 = new Float32Array(x.length + pad); y2.set(x); return y2;
      });
    }

    if (P.echoMix > 0.02) cs = cs.map(function (x) { return echoFx(x, sr, P.echoTime || 0.25, P.echoFb || 0.35, P.echoMix); });
    if (P.revMix > 0.02) {
      if (cs.length === 1) cs = [cs[0], cs[0].slice()];
      cs = cs.map(function (x, ci) { return reverbFx(x, sr, P.revSize == null ? 0.5 : P.revSize, P.revMix, ci === 0 ? 0 : 23); });
    }
    if (P.comp > 0.02) cs = cs.map(function (x) { return compFx(x, sr, P.comp); });
    if (P.widen > 0.02) cs = widenFx(cs, sr, P.widen);

    cs = cs.map(function (x) { return finishFx(x, sr, P.norm !== false, P.volDb || 0); });
    return cs;
  }

  var api = {
    SCALES: SCALES,
    resampleCubic: resampleCubic,
    pitchShiftBuf: pitchShiftBuf,
    autotuneRatios: autotuneRatios,
    biLP: biLP, biHP: biHP, biLowShelf: biLowShelf, biHighShelf: biHighShelf,
    applyBiquad: applyBiquad,
    processPipeline: processPipeline
  };

  global.VDSP = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
