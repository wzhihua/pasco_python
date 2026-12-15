import csv
import json
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from pasco.pasco_ble_device import PASCOBLEDevice

# ================= 配置区 =================
SENSOR_ID = "197-782"
TARGET_MEASUREMENT = "Illuminance"  # 替换为你的实际主测量项名称
EXTRA_MEASUREMENTS = []  # 可选：其他要一并记录的测量项，如 ["SolarIrradiance"]
INTERVAL_SECONDS = 1.0

# 自动重连设置
AUTO_RECONNECT = True
RECONNECT_INTERVAL_SECONDS = 3.0  # 断开后每隔多少秒尝试重新连接

INITIAL_LOW_THRESHOLD = 50.0     # 初始下限阈值（设为 None 则不启用）
INITIAL_HIGH_THRESHOLD = 1000.0  # 初始上限阈值（设为 None 则不启用）
INITIAL_CSV_RECORDING = True     # 启动时是否默认写入 CSV

ALERT_COOLDOWN_SECONDS = 5.0

DASHBOARD_HOST = "127.0.0.1"
DASHBOARD_PORT = 8765
MAX_HISTORY_POINTS = 120  # 仪表盘折线图保留最近 120 个采样点

OUTPUT_DIR = Path.home() / "Desktop" / "PASCO_Light_Data"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
CSV_PATH = OUTPUT_DIR / f"light_dash_{SENSOR_ID}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
# =========================================

state_lock = threading.Lock()
shared_state = {
    "sensor_id": SENSOR_ID,
    "measurement": TARGET_MEASUREMENT,
    "unit": "",
    "connected": False,
    "reconnect_attempts": 0,
    "csv_recording": INITIAL_CSV_RECORDING,
    "saved_rows": 0,
    "latest_value": None,
    "latest_time": "--",
    "alert_status": "WAITING",
    "low_threshold": INITIAL_LOW_THRESHOLD,
    "high_threshold": INITIAL_HIGH_THRESHOLD,
    "min_value": None,
    "max_value": None,
    "history": deque(maxlen=MAX_HISTORY_POINTS),
    "alerts": deque(maxlen=20),
}

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>PASCO 197-782 实时光照仪表盘</title>
<style>
  :root {
    --bg: #0f172a;
    --card: #1e293b;
    --text: #f8fafc;
    --muted: #94a3b8;
    --ok: #22c55e;
    --warn: #f59e0b;
    --low: #38bdf8;
    --high: #ef4444;
    --border: #334155;
    --accent: #3b82f6;
  }
  * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  body { margin: 0; padding: 24px; background: var(--bg); color: var(--text); }
  .header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 20px; }
  .title { font-size: 20px; font-weight: 600; }
  .header-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
  .badge { padding: 6px 12px; border-radius: 999px; font-size: 13px; font-weight: 600; background: var(--card); border: 1px solid var(--border); }
  .btn {
    padding: 8px 14px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--accent);
    color: #fff;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    text-decoration: none;
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .btn:hover { opacity: 0.92; }
  .btn-secondary { background: #334155; }
  .btn-pause { background: #b45309; }
  .btn-resume { background: #15803d; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; margin-bottom: 20px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 20px; }
  .label { font-size: 13px; color: var(--muted); margin-bottom: 8px; }
  .big-val { font-size: 38px; font-weight: 700; letter-spacing: -0.02em; }
  .unit { font-size: 16px; color: var(--muted); margin-left: 6px; }
  .gauge-box { display: flex; flex-direction: column; align-items: center; justify-content: center; margin-top: 4px; }
  .gauge-svg { width: 100%; max-width: 320px; height: auto; overflow: visible; }
  .gauge-needle { transition: transform 0.45s cubic-bezier(0.22, 1, 0.36, 1); transform-origin: 150px 150px; }
  .gauge-readout { text-align: center; margin-top: -10px; }
  .status-NORMAL { color: var(--ok); }
  .status-LOW { color: var(--low); }
  .status-HIGH { color: var(--high); }
  .status-RECONNECTING, .status-WAITING { color: var(--warn); }
  .thresh-form { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 12px; margin-top: 10px; }
  .field { display: flex; flex-direction: column; gap: 4px; flex: 1; min-width: 120px; }
  .field label { font-size: 12px; color: var(--muted); }
  .field input {
    padding: 8px 10px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: #0f172a;
    color: var(--text);
    font-size: 14px;
  }
  .save-msg { font-size: 12px; color: var(--ok); margin-top: 8px; min-height: 16px; }
  canvas { width: 100%; height: 240px; display: block; }
  .alerts { max-height: 160px; overflow-y: auto; font-size: 13px; line-height: 1.7; color: var(--muted); }
  .alert-item { border-bottom: 1px solid var(--border); padding: 4px 0; }
</style>
</head>
<body>
  <div class="header">
    <div class="title">PASCO Wireless Light Sensor · <span id="sensorId">197-782</span></div>
    <div class="header-actions">
      <button class="btn btn-pause" id="csvToggleBtn" type="button" onclick="toggleCsvRecording()">暂停写 CSV</button>
      <a class="btn" href="/download.csv" download>下载 CSV 数据</a>
      <div class="badge" id="csvBadge">CSV: 记录中 (0 行)</div>
      <div class="badge" id="connBadge">连接中...</div>
    </div>
  </div>

  <div class="grid">
    <div class="card">
      <div class="label" id="measLabel">当前测量值</div>
      <div class="gauge-box">
        <svg class="gauge-svg" viewBox="0 0 300 185" aria-label="半圆刻度指针仪表盘">
          <path d="M 35 150 A 115 115 0 0 1 265 150" fill="none" stroke="#0f172a" stroke-width="18" stroke-linecap="round" />
          <g id="gaugeZones"></g>
          <g id="gaugeTicks"></g>
          <g id="gaugeNeedle" class="gauge-needle" transform="rotate(-90)">
            <polygon points="150,48 145,150 155,150" fill="#f8fafc" />
            <circle cx="150" cy="150" r="10" fill="#1e293b" stroke="#f8fafc" stroke-width="3" />
          </g>
        </svg>
        <div class="gauge-readout">
          <span class="big-val" id="curVal">--</span><span class="unit" id="curUnit"></span>
        </div>
      </div>
      <div class="label" style="margin-top:8px; text-align:center;" id="timeLabel">更新时间: --</div>
    </div>

    <div class="card" style="display:flex; flex-direction:column; justify-content:space-between;">
      <div>
        <div class="label">阈值状态与统计</div>
        <div class="big-val status-NORMAL" id="statusText" style="font-size:32px; margin-top:8px;">WAITING</div>
      </div>
      <div>
        <div class="label" id="threshInfo">下限: -- | 上限: --</div>
        <div class="label" id="minMaxInfo">历史最小: -- | 历史最大: --</div>
        <div class="label" id="scaleInfo">表盘量程: 0 ~ 1200</div>
      </div>
    </div>
  </div>

  <div class="card" style="margin-bottom:20px;">
    <div class="label">实时调整上下限阈值（留空表示不启用该侧阈值）</div>
    <div class="thresh-form">
      <div class="field">
        <label for="lowInput">下限阈值 (LOW)</label>
        <input id="lowInput" type="number" step="any" placeholder="例如 50" />
      </div>
      <div class="field">
        <label for="highInput">上限阈值 (HIGH)</label>
        <input id="highInput" type="number" step="any" placeholder="例如 1000" />
      </div>
      <button class="btn" type="button" onclick="saveThresholds()">应用阈值</button>
      <button class="btn btn-secondary" type="button" onclick="clearThresholds()">清空阈值</button>
    </div>
    <div class="save-msg" id="saveMsg"></div>
  </div>

  <div class="card" style="margin-bottom:20px;">
    <div class="label">实时变化趋势（最近 120 次采样）</div>
    <canvas id="trendChart" width="900" height="240"></canvas>
  </div>

  <div class="card">
    <div class="label">状态与阈值日志</div>
    <div class="alerts" id="alertList">暂无日志记录</div>
  </div>

<script>
let isEditingInputs = false;
let currentCsvRecording = true;

function bindInputFocus() {
  ['lowInput', 'highInput'].forEach(id => {
    const el = document.getElementById(id);
    el.addEventListener('focus', () => { isEditingInputs = true; });
    el.addEventListener('blur', () => { isEditingInputs = false; });
  });
}

function polarToCartesian(cx, cy, r, angleDeg) {
  const rad = (angleDeg - 90) * Math.PI / 180.0;
  return {
    x: cx + r * Math.cos(rad),
    y: cy + r * Math.sin(rad)
  };
}

function describeArc(cx, cy, r, startAngle, endAngle) {
  const start = polarToCartesian(cx, cy, r, startAngle);
  const end = polarToCartesian(cx, cy, r, endAngle);
  const largeArcFlag = (endAngle - startAngle) <= 180 ? "0" : "1";
  return `M ${start.x.toFixed(2)} ${start.y.toFixed(2)} A ${r} ${r} 0 ${largeArcFlag} 1 ${end.x.toFixed(2)} ${end.y.toFixed(2)}`;
}

function updateGauge(value, lowT, highT, maxObserved) {
  const cx = 150, cy = 150, r = 115;
  const minScale = 0;
  let maxScale = highT !== null ? highT * 1.25 : Math.max(100, (maxObserved || 100) * 1.2);
  if (value !== null && value > maxScale) {
    maxScale = Math.ceil(value * 1.15);
  }
  if (maxScale <= minScale) maxScale = 100;

  document.getElementById('scaleInfo').textContent = `表盘量程: ${minScale} ~ ${maxScale.toFixed(0)}`;

  const valToAngle = v => {
    const clamped = Math.min(maxScale, Math.max(minScale, v));
    return -90 + ((clamped - minScale) / (maxScale - minScale)) * 180;
  };

  const zonesEl = document.getElementById('gaugeZones');
  const lowAngle = lowT !== null ? valToAngle(lowT) : -90;
  const highAngle = highT !== null ? valToAngle(highT) : 90;
  let zonePaths = '';

  if (lowAngle > -90) {
    zonePaths += `<path d="${describeArc(cx, cy, r, -90, lowAngle)}" fill="none" stroke="#38bdf8" stroke-width="14" opacity="0.85" />`;
  }
  if (highAngle > lowAngle) {
    zonePaths += `<path d="${describeArc(cx, cy, r, lowAngle, highAngle)}" fill="none" stroke="#22c55e" stroke-width="14" opacity="0.85" />`;
  }
  if (90 > highAngle) {
    zonePaths += `<path d="${describeArc(cx, cy, r, highAngle, 90)}" fill="none" stroke="#ef4444" stroke-width="14" opacity="0.85" />`;
  }
  zonesEl.innerHTML = zonePaths;

  const ticksEl = document.getElementById('gaugeTicks');
  let ticksMarkup = '';
  const totalSubTicks = 20;
  for (let i = 0; i <= totalSubTicks; i++) {
    const ratio = i / totalSubTicks;
    const angle = -90 + ratio * 180;
    const isMajor = i % 4 === 0;
    const outerP = polarToCartesian(cx, cy, r - 9, angle);
    const innerP = polarToCartesian(cx, cy, isMajor ? r - 21 : r - 15, angle);
    ticksMarkup += `<line x1="${outerP.x.toFixed(1)}" y1="${outerP.y.toFixed(1)}" x2="${innerP.x.toFixed(1)}" y2="${innerP.y.toFixed(1)}" stroke="${isMajor ? '#e2e8f0' : '#64748b'}" stroke-width="${isMajor ? 2 : 1.2}" />`;

    if (isMajor) {
      const labelP = polarToCartesian(cx, cy, r - 34, angle);
      const tickVal = minScale + ratio * (maxScale - minScale);
      const labelStr = tickVal >= 100 ? Math.round(tickVal) : tickVal.toFixed(0);
      ticksMarkup += `<text x="${labelP.x.toFixed(1)}" y="${(labelP.y + 4).toFixed(1)}" fill="#94a3b8" font-size="11" text-anchor="middle">${labelStr}</text>`;
    }
  }
  ticksEl.innerHTML = ticksMarkup;

  const needleEl = document.getElementById('gaugeNeedle');
  const targetAngle = value !== null ? valToAngle(value) : -90;
  needleEl.setAttribute('transform', `rotate(${targetAngle.toFixed(2)})`);
}

async function toggleCsvRecording() {
  const nextState = !currentCsvRecording;
  try {
    const res = await fetch('/api/csv-recording', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ csv_recording: nextState })
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      currentCsvRecording = Boolean(data.csv_recording);
      document.getElementById('saveMsg').textContent =
        currentCsvRecording ? '已恢复写入 CSV 文件' : '已暂停写入 CSV 文件（实时监控仍在进行）';
      refresh();
    }
  } catch (e) {
    document.getElementById('saveMsg').textContent = '切换 CSV 写入状态失败';
  }
}

async function saveThresholds() {
  const lowRaw = document.getElementById('lowInput').value.trim();
  const highRaw = document.getElementById('highInput').value.trim();
  const lowVal = lowRaw === '' ? null : Number(lowRaw);
  const highVal = highRaw === '' ? null : Number(highRaw);

  if ((lowVal !== null && Number.isNaN(lowVal)) || (highVal !== null && Number.isNaN(highVal))) {
    document.getElementById('saveMsg').textContent = '请输入有效数字或留空';
    return;
  }
  if (lowVal !== null && highVal !== null && lowVal > highVal) {
    document.getElementById('saveMsg').textContent = '下限阈值不能大于上限阈值';
    return;
  }

  try {
    const res = await fetch('/api/thresholds', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ low_threshold: lowVal, high_threshold: highVal })
    });
    const data = await res.json();
    if (res.ok && data.ok) {
      document.getElementById('saveMsg').textContent =
        `已更新阈值 → 下限: ${data.low_threshold ?? '未设'} | 上限: ${data.high_threshold ?? '未设'}`;
      refresh();
    } else {
      document.getElementById('saveMsg').textContent = data.error || '更新失败';
    }
  } catch (e) {
    document.getElementById('saveMsg').textContent = '网络请求失败';
  }
}

async function clearThresholds() {
  document.getElementById('lowInput').value = '';
  document.getElementById('highInput').value = '';
  await saveThresholds();
}

function drawChart(history, lowT, highT) {
  const canvas = document.getElementById('trendChart');
  const ctx = canvas.getContext('2d');
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);

  if (!history || history.length < 2) {
    ctx.fillStyle = '#94a3b8';
    ctx.font = '14px sans-serif';
    ctx.fillText('等待更多采样点绘制曲线...', 20, 40);
    return;
  }

  const vals = history.map(p => p.v);
  let minV = Math.min(...vals);
  let maxV = Math.max(...vals);
  if (lowT !== null) minV = Math.min(minV, lowT);
  if (highT !== null) maxV = Math.max(maxV, highT);
  if (maxV === minV) { maxV += 10; minV = Math.max(0, minV - 10); }

  const padL = 55, padR = 20, padT = 20, padB = 30;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const toY = v => padT + plotH - ((v - minV) / (maxV - minV)) * plotH;
  const toX = i => padL + (i / (history.length - 1)) * plotW;

  ctx.strokeStyle = '#334155';
  ctx.lineWidth = 1;
  for (let g = 0; g <= 4; g++) {
    const y = padT + (g / 4) * plotH;
    ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(w - padR, y); ctx.stroke();
    const labelV = (maxV - (g / 4) * (maxV - minV)).toFixed(1);
    ctx.fillStyle = '#94a3b8';
    ctx.font = '12px sans-serif';
    ctx.fillText(labelV, 8, y + 4);
  }

  if (highT !== null) {
    const yH = toY(highT);
    ctx.strokeStyle = '#ef4444';
    ctx.setLineDash([6, 4]);
    ctx.beginPath(); ctx.moveTo(padL, yH); ctx.lineTo(w - padR, yH); ctx.stroke();
    ctx.setLineDash([]);
  }
  if (lowT !== null) {
    const yL = toY(lowT);
    ctx.strokeStyle = '#38bdf8';
    ctx.setLineDash([6, 4]);
    ctx.beginPath(); ctx.moveTo(padL, yL); ctx.lineTo(w - padR, yL); ctx.stroke();
    ctx.setLineDash([]);
  }

  ctx.strokeStyle = '#22c55e';
  ctx.lineWidth = 2.5;
  ctx.beginPath();
  history.forEach((pt, idx) => {
    const x = toX(idx), y = toY(pt.v);
    if (idx === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

async function refresh() {
  try {
    const res = await fetch('/api/data');
    const d = await res.json();
    document.getElementById('sensorId').textContent = d.sensor_id;
    document.getElementById('measLabel').textContent = '当前测量值 · ' + d.measurement;
    const curValEl = document.getElementById('curVal');
    curValEl.textContent = d.latest_value !== null ? Number(d.latest_value).toFixed(2) : '--';
    curValEl.className = 'big-val status-' + d.alert_status;
    document.getElementById('curUnit').textContent = d.unit || '';
    document.getElementById('timeLabel').textContent = '更新时间: ' + d.latest_time;

    currentCsvRecording = Boolean(d.csv_recording);
    const toggleBtn = document.getElementById('csvToggleBtn');
    const csvBadge = document.getElementById('csvBadge');
    if (currentCsvRecording) {
      toggleBtn.textContent = '暂停写 CSV';
      toggleBtn.className = 'btn btn-pause';
      csvBadge.textContent = `CSV: 记录中 (${d.saved_rows} 行)`;
      csvBadge.style.color = '#22c55e';
    } else {
      toggleBtn.textContent = '继续写 CSV';
      toggleBtn.className = 'btn btn-resume';
      csvBadge.textContent = `CSV: 已暂停 (${d.saved_rows} 行)`;
      csvBadge.style.color = '#f59e0b';
    }

    if (!isEditingInputs) {
      document.getElementById('lowInput').value = d.low_threshold !== null ? d.low_threshold : '';
      document.getElementById('highInput').value = d.high_threshold !== null ? d.high_threshold : '';
    }

    const badge = document.getElementById('connBadge');
    if (d.connected) {
      badge.textContent = '● 已连接';
      badge.style.color = '#22c55e';
    } else if (d.reconnect_attempts > 0) {
      badge.textContent = `↻ 重连中 (#${d.reconnect_attempts})`;
      badge.style.color = '#f59e0b';
    } else {
      badge.textContent = '○ 未连接';
      badge.style.color = '#f59e0b';
    }

    const st = document.getElementById('statusText');
    st.textContent = d.alert_status;
    st.className = 'big-val status-' + d.alert_status;

    document.getElementById('threshInfo').textContent =
      `下限: ${d.low_threshold ?? '未设'} | 上限: ${d.high_threshold ?? '未设'}`;
    document.getElementById('minMaxInfo').textContent =
      `历史最小: ${d.min_value !== null ? d.min_value.toFixed(2) : '--'} | 历史最大: ${d.max_value !== null ? d.max_value.toFixed(2) : '--'}`;

    updateGauge(d.latest_value, d.low_threshold, d.high_threshold, d.max_value);
    drawChart(d.history, d.low_threshold, d.high_threshold);

    const alertBox = document.getElementById('alertList');
    if (d.alerts && d.alerts.length > 0) {
      alertBox.innerHTML = d.alerts.slice().reverse().map(a => `<div class="alert-item">${a}</div>`).join('');
    }
  } catch (e) {}
}
bindInputFocus();
setInterval(refresh, 500);
refresh();
</script>
</body>
</html>
"""


class DashboardHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/data":
            with state_lock:
                payload = {
                    **shared_state,
                    "history": list(shared_state["history"]),
                    "alerts": list(shared_state["alerts"]),
                }
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/download.csv"):
            if not CSV_PATH.exists():
                self.send_error(404, "CSV file not ready yet")
                return
            data = CSV_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{CSV_PATH.name}"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        else:
            body = DASHBOARD_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def do_POST(self):
        if self.path == "/api/csv-recording":
            content_len = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(content_len)
            try:
                data = json.loads(raw_body.decode("utf-8"))
                if "csv_recording" not in data:
                    raise ValueError("缺少 csv_recording 参数")
                recording = bool(data["csv_recording"])
            except Exception as exc:
                err_body = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(err_body)))
                self.end_headers()
                self.wfile.write(err_body)
                return

            with state_lock:
                shared_state["csv_recording"] = recording

            ok_body = json.dumps({"ok": True, "csv_recording": recording}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(ok_body)))
            self.end_headers()
            self.wfile.write(ok_body)

        elif self.path == "/api/thresholds":
            content_len = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(content_len)
            try:
                data = json.loads(raw_body.decode("utf-8"))
                low_t = data.get("low_threshold", None)
                high_t = data.get("high_threshold", None)
                low_val = None if low_t is None or low_t == "" else float(low_t)
                high_val = None if high_t is None or high_t == "" else float(high_t)
                if low_val is not None and high_val is not None and low_val > high_val:
                    raise ValueError("下限阈值不能大于上限阈值")
            except Exception as exc:
                err_body = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(err_body)))
                self.end_headers()
                self.wfile.write(err_body)
                return

            with state_lock:
                shared_state["low_threshold"] = low_val
                shared_state["high_threshold"] = high_val

            ok_body = json.dumps(
                {"ok": True, "low_threshold": low_val, "high_threshold": high_val},
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(ok_body)))
            self.end_headers()
            self.wfile.write(ok_body)
        else:
            self.send_error(404, "Not Found")

    def log_message(self, format, *args):
        pass


def start_dashboard_server():
    server = ThreadingHTTPServer((DASHBOARD_HOST, DASHBOARD_PORT), DashboardHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


def append_log_message(msg: str):
    print(msg)
    with state_lock:
        shared_state["alerts"].append(msg)


def safe_disconnect(sensor):
    if sensor is None:
        return
    try:
        sensor.disconnect()
    except Exception:
        pass


def connect_sensor_with_retry(sensor_id: str, measurements: list[str], initial_connect: bool):
    """连接传感器；若断开或刚启动连不上，按间隔持续重试直到 Ctrl+C。"""
    attempt = 0
    while True:
        attempt += 1
        sensor = None
        try:
            with state_lock:
                shared_state["connected"] = False
                shared_state["reconnect_attempts"] = attempt
                shared_state["alert_status"] = "RECONNECTING" if not initial_connect else "WAITING"

            if attempt == 1 or attempt % 3 == 1:
                append_log_message(
                    f"[{datetime.now().strftime('%H:%M:%S')}] 正在尝试连接传感器 {sensor_id}（第 {attempt} 次）..."
                )

            sensor = PASCOBLEDevice()
            sensor.connect_by_id(sensor_id)

            units = {}
            for m in measurements:
                units[m] = sensor.get_measurement_unit(m)

            with state_lock:
                shared_state["connected"] = True
                shared_state["reconnect_attempts"] = 0
                shared_state["unit"] = units[measurements[0]]
                shared_state["alert_status"] = "NORMAL"

            append_log_message(
                f"[{datetime.now().strftime('%H:%M:%S')}] 已成功连接传感器 {sensor_id}"
            )
            return sensor, units

        except KeyboardInterrupt:
            safe_disconnect(sensor)
            raise
        except Exception as exc:
            safe_disconnect(sensor)
            if not AUTO_RECONNECT and initial_connect:
                raise
            if attempt == 1:
                print(f"连接暂未建立（{exc}），将在 {RECONNECT_INTERVAL_SECONDS} 秒后继续重试...")
            time.sleep(RECONNECT_INTERVAL_SECONDS)


def main():
    url = f"http://{DASHBOARD_HOST}:{DASHBOARD_PORT}"
    server = start_dashboard_server()
    print(f"仪表盘已启动：{url}")
    webbrowser.open(url)

    all_measurements = [TARGET_MEASUREMENT] + [
        m for m in EXTRA_MEASUREMENTS if m != TARGET_MEASUREMENT
    ]

    headers = ["timestamp"]
    # 首次连上后再获取确切单位并写入表头
    sensor, units = connect_sensor_with_retry(SENSOR_ID, all_measurements, initial_connect=True)
    for m in all_measurements:
        unit = units[m]
        headers.append(f"{m} ({unit})" if unit else m)
    headers.append("alert_status")

    last_alert_time = {"LOW": 0.0, "HIGH": 0.0}
    print(f"开始每秒采集（按 Ctrl+C 停止），CSV 保存至：{CSV_PATH}")

    try:
        with CSV_PATH.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            f.flush()

            while True:
                loop_start = time.monotonic()
                now_dt = datetime.now()
                now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                short_time = now_dt.strftime("%H:%M:%S")

                try:
                    values = {m: sensor.read_data(m) for m in all_measurements}
                    target_val = values[TARGET_MEASUREMENT]
                    if target_val is None:
                        raise RuntimeError("传感器返回空读数，可能已断开连接")
                except KeyboardInterrupt:
                    raise
                except Exception as exc:
                    append_log_message(
                        f"[{short_time}] 蓝牙连接中断或读取失败（{exc}），准备自动重连..."
                    )
                    safe_disconnect(sensor)
                    if not AUTO_RECONNECT:
                        raise

                    # 重新打开电源并恢复红灯闪烁后，将自动连上
                    sensor, new_units = connect_sensor_with_retry(
                        SENSOR_ID, all_measurements, initial_connect=False
                    )
                    units.update(new_units)
                    with state_lock:
                        shared_state["unit"] = units[TARGET_MEASUREMENT]
                    continue

                alert_status = "NORMAL"

                with state_lock:
                    low_th = shared_state["low_threshold"]
                    high_th = shared_state["high_threshold"]
                    should_write_csv = shared_state["csv_recording"]

                now_mono = time.monotonic()
                if low_th is not None and target_val < low_th:
                    alert_status = "LOW"
                    if now_mono - last_alert_time["LOW"] >= ALERT_COOLDOWN_SECONDS:
                        last_alert_time["LOW"] = now_mono
                        msg = f"[{short_time}] 过低告警: {target_val} {units[TARGET_MEASUREMENT]} (< {low_th})"
                        append_log_message(msg)
                elif high_th is not None and target_val > high_th:
                    alert_status = "HIGH"
                    if now_mono - last_alert_time["HIGH"] >= ALERT_COOLDOWN_SECONDS:
                        last_alert_time["HIGH"] = now_mono
                        msg = f"[{short_time}] 过高告警: {target_val} {units[TARGET_MEASUREMENT]} (> {high_th})"
                        append_log_message(msg)

                with state_lock:
                    shared_state["latest_value"] = float(target_val)
                    shared_state["latest_time"] = now_str
                    shared_state["alert_status"] = alert_status
                    shared_state["min_value"] = (
                        float(target_val)
                        if shared_state["min_value"] is None
                        else min(shared_state["min_value"], float(target_val))
                    )
                    shared_state["max_value"] = (
                        float(target_val)
                        if shared_state["max_value"] is None
                        else max(shared_state["max_value"], float(target_val))
                    )
                    shared_state["history"].append({"t": short_time, "v": float(target_val)})

                if should_write_csv:
                    row = [now_str] + [values[m] for m in all_measurements] + [alert_status]
                    writer.writerow(row)
                    f.flush()
                    with state_lock:
                        shared_state["saved_rows"] += 1

                elapsed = time.monotonic() - loop_start
                time.sleep(max(0.0, INTERVAL_SECONDS - elapsed))

    except KeyboardInterrupt:
        print("\n采集已由用户停止。")
    finally:
        with state_lock:
            shared_state["connected"] = False
            shared_state["alert_status"] = "WAITING"
        safe_disconnect(sensor)
        server.shutdown()
        print("已断开蓝牙连接并关闭仪表盘服务。")


if __name__ == "__main__":
    main()