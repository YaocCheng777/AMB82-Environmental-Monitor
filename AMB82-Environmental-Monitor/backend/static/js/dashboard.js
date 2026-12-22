(() => {
  'use strict';

  const POLL_MS = 2000;
  const series = [
    { key: 'temperature_c', chartId: 'temperature-chart', statsId: 'temperature-stats', valueId: 'temperature-value', ageId: 'temperature-age', warningId: 'temperature-warning', color: '#ff9c55', unit: '°C' },
    { key: 'humidity_pct', chartId: 'humidity-chart', statsId: 'humidity-stats', valueId: 'humidity-value', ageId: 'humidity-age', warningId: 'humidity-warning', color: '#56b8ff', unit: '%RH' },
    { key: 'pressure_hpa', chartId: 'pressure-chart', statsId: 'pressure-stats', valueId: 'pressure-value', ageId: 'pressure-age', warningId: null, color: '#5bd6a2', unit: 'hPa' },
  ];
  let selectedRange = '1h';
  let latestAge = null;
  let lastPollAt = 0;
  const charts = {};
  const $ = (id) => document.getElementById(id);
  const fixed = (value) => Number(value).toFixed(2);

  function localTime(value) {
    if (!value) return '—';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '時間格式錯誤' : date.toLocaleString('zh-TW', { hour12: false });
  }

  async function getJson(path) {
    const response = await fetch(path, { cache: 'no-store' });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  function updateConnection(state) {
    const badge = $('connection-badge');
    badge.classList.remove('online', 'offline', 'waiting');
    const label = badge.querySelector('span');
    if (state.online) {
      badge.classList.add('online');
      label.textContent = '設備在線';
      $('device-status').textContent = '在線';
      $('device-status').className = '';
    } else if (state.has_data) {
      badge.classList.add('offline');
      label.textContent = '資料中斷';
      $('device-status').textContent = '離線 / 資料過期';
      $('device-status').className = 'error-text';
    } else {
      badge.classList.add('waiting');
      label.textContent = '等待資料';
      $('device-status').textContent = '等待資料';
      $('device-status').className = 'waiting-text';
    }
    $('stale-alert').classList.toggle('hidden', !state.has_data || state.online);
    $('side-device').textContent = state.latest?.device_id || '等待資料';
  }

  function updateLatest(state) {
    $('last-update').textContent = localTime(state.last_update);
    $('device-updated').textContent = localTime(state.last_update);
    $('received-count').textContent = Number(state.received_count || 0).toLocaleString('zh-TW');
    $('device-id').textContent = state.latest?.device_id || '—';
    latestAge = state.age_seconds;
    lastPollAt = Date.now();
    for (const item of series) {
      const value = state.latest?.[item.key];
      $(item.valueId).textContent = Number.isFinite(value) ? fixed(value) : '—';
      $(item.ageId).textContent = state.has_data ? (state.online ? '最後接收' : '已過期') : '等待資料';
    }
    updateConnection(state);
    $('read-error').classList.toggle('hidden', !state.read_error);
    if (state.read_error) $('read-error-text').textContent = state.read_error;
  }

  function updateStatistics(data) {
    for (const item of series) {
      const stats = data.statistics?.[item.key];
      const target = $(item.statsId);
      if (!stats) {
        target.innerHTML = '<div class="stat-item"><span>最低</span><strong>—</strong></div><div class="stat-item"><span>最高</span><strong>—</strong></div><div class="stat-item"><span>平均</span><strong>—</strong></div>';
        continue;
      }
      target.innerHTML = [['最低', stats.min], ['最高', stats.max], ['平均', stats.avg]]
        .map(([label, value]) => `<div class="stat-item"><span>${label}</span><strong>${fixed(value)} ${item.unit}</strong></div>`).join('');
    }
  }

  function createChart(item) {
    if (!window.Chart) return;
    const context = $(item.chartId).getContext('2d');
    const gradient = context.createLinearGradient(0, 0, 0, 190);
    gradient.addColorStop(0, `${item.color}35`);
    gradient.addColorStop(1, `${item.color}00`);
    charts[item.key] = new Chart(context, {
      type: 'line',
      data: { labels: [], datasets: [{ data: [], borderColor: item.color, backgroundColor: gradient, fill: true, tension: 0.28, borderWidth: 2, pointRadius: 0, pointHoverRadius: 4 }] },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        interaction: { intersect: false, mode: 'index' },
        plugins: { legend: { display: false }, tooltip: { backgroundColor: '#0b1220', borderColor: '#34445b', borderWidth: 1, titleColor: '#dce6f1', bodyColor: item.color, displayColors: false, callbacks: { label: (context) => `${fixed(context.parsed.y)} ${item.unit}` } } },
        scales: {
          x: { grid: { display: false }, border: { display: false }, ticks: { color: '#738198', maxTicksLimit: 5, maxRotation: 0, font: { family: 'DM Mono', size: 9 } } },
          y: { beginAtZero: false, grace: '8%', grid: { color: '#243147' }, border: { display: false }, ticks: { color: '#738198', maxTicksLimit: 5, font: { family: 'DM Mono', size: 9 }, callback: (value) => item.key === 'pressure_hpa' ? Number(value).toFixed(2) : `${value}` } },
        },
      },
    });
  }

  function updateCharts(samples) {
    for (const item of series) {
      const canvas = $(item.chartId);
      const empty = canvas.parentElement.querySelector('.chart-empty');
      if (!charts[item.key]) {
        empty.textContent = '圖表函式庫載入失敗';
        empty.classList.remove('hidden');
        continue;
      }
      empty.classList.toggle('hidden', samples.length > 0);
      charts[item.key].data.labels = samples.map((sample) => new Date(sample.timestamp).toLocaleTimeString('zh-TW', { hour12: false }));
      charts[item.key].data.datasets[0].data = samples.map((sample) => sample[item.key]);
      charts[item.key].update('none');
    }
  }

  function renderAnomaly(snapshot, history) {
    const status = snapshot.status;
    const states = {
      offline: ['設備離線', '資料中斷；數值及警告標記僅代表最後收到的資料。', 'state-offline'],
      waiting: ['等待資料', '尚無有效感測資料。', 'state-waiting'],
      anomaly: ['環境異常', '異常警告已觸發；需連續 3 筆正常資料才解除。', 'state-anomaly'],
      pending: ['異常待確認', `目前讀值超出門檻，連續 ${snapshot.pending_count}/3 筆。`, 'state-pending'],
      normal: ['環境正常', '目前資料位於溫度與濕度門檻內。', 'state-normal'],
    };
    const [label, message, stateClass] = states[status] || states.waiting;
    $('anomaly-label').textContent = label;
    $('anomaly-label').className = stateClass;
    $('anomaly-message').textContent = message;

    const violations = snapshot.instantaneous_violations || [];
    for (const item of series) {
      if (!item.warningId) continue;
      const matched = violations.filter((violation) => violation.field === item.key);
      const card = $(item.valueId).closest('.metric-card');
      card.classList.toggle('threshold-warning', matched.length > 0);
      $(item.warningId).textContent = matched.map((violation) => violation.label).join(' / ');
    }

    const active = snapshot.active_event;
    $('anomaly-types').textContent = active?.anomaly_types?.join('、') || violations.map((item) => item.label).join('、') || '—';
    $('anomaly-start').textContent = active?.started_at ? localTime(active.started_at) :
      (snapshot.pending_start_timestamp ? `待確認：${localTime(snapshot.pending_start_timestamp)}` : '—');
    const t = snapshot.thresholds;
    $('active-thresholds').textContent = `溫度 ${t.temperature_low_c.toFixed(1)}–${t.temperature_high_c.toFixed(1)}°C · 濕度 ${t.humidity_low_pct.toFixed(1)}–${t.humidity_high_pct.toFixed(1)}%RH`;
    $('confirmation-status').textContent = active && snapshot.normal_recovery_count > 0 ?
      `恢復確認 ${snapshot.normal_recovery_count}/3 筆` : `異常確認 ${snapshot.pending_count}/3 筆；解除需連續 3 筆正常`;
    if (snapshot.settings_error) setThresholdFeedback(snapshot.settings_error, true);
    renderEvents(history.events || []);
  }

  function renderEvents(events) {
    $('anomaly-event-count').textContent = `${events.length} 筆`;
    const host = $('anomaly-events');
    host.replaceChildren();
    if (!events.length) {
      const empty = document.createElement('p');
      empty.className = 'no-events';
      empty.textContent = '目前沒有異常事件。';
      host.append(empty);
      return;
    }
    for (const event of events.slice(-8).reverse()) {
      const article = document.createElement('article');
      article.className = `anomaly-event${event.active ? '' : ' recovered'}`;
      const time = document.createElement('time');
      time.textContent = `發生 ${localTime(event.started_at)}${event.recovered_at ? ` · 恢復 ${localTime(event.recovered_at)}` : ' · 尚未恢復'}`;
      const body = document.createElement('div');
      body.className = 'anomaly-event-main';
      const title = document.createElement('strong');
      title.textContent = event.anomaly_types.join('、');
      const start = event.start_values;
      const detail = document.createElement('p');
      detail.textContent = `開始值：${Number(start.temperature_c).toFixed(2)}°C / ${Number(start.humidity_pct).toFixed(2)}%RH / ${Number(start.pressure_hpa).toFixed(2)} hPa`;
      body.append(title, detail);
      if (event.active && event.last_values) {
        const latestValue = document.createElement('p');
        latestValue.textContent = `最新異常值：${Number(event.last_values.temperature_c).toFixed(2)}°C / ${Number(event.last_values.humidity_pct).toFixed(2)}%RH / ${Number(event.last_values.pressure_hpa).toFixed(2)} hPa`;
        body.append(latestValue);
      }
      if (event.recovered_at && event.recovery_values) {
        const recovery = document.createElement('p');
        recovery.className = 'event-recovery';
        recovery.textContent = `恢復值：${Number(event.recovery_values.temperature_c).toFixed(2)}°C / ${Number(event.recovery_values.humidity_pct).toFixed(2)}%RH / ${Number(event.recovery_values.pressure_hpa).toFixed(2)} hPa`;
        body.append(recovery);
      }
      article.append(time, body);
      host.append(article);
    }
  }

  function setThresholdFeedback(message, failed = false) {
    const feedback = $('threshold-feedback');
    feedback.textContent = message;
    feedback.classList.toggle('error-text', failed);
  }

  async function loadThresholds() {
    try {
      const result = await getJson('/api/anomaly/thresholds');
      const form = $('threshold-form');
      Object.entries(result.thresholds).forEach(([name, value]) => { form.elements[name].value = value; });
      if (result.settings_error) setThresholdFeedback(result.settings_error, true);
    } catch (error) {
      setThresholdFeedback(`讀取門檻失敗：${error.message}`, true);
    }
  }

  async function refresh() {
    try {
      const query = `range=${encodeURIComponent(selectedRange)}`;
      const [latest, history, stats, anomaly, events] = await Promise.all([
        getJson('/api/latest'), getJson(`/api/history?${query}`), getJson(`/api/statistics?${query}`),
        getJson('/api/anomaly/latest'), getJson(`/api/anomaly/history?${query}`),
      ]);
      updateLatest(latest);
      updateCharts(history.samples || []);
      updateStatistics(stats);
      renderAnomaly(anomaly, events);
    } catch (error) {
      $('read-error').classList.remove('hidden');
      $('read-error-text').textContent = `無法更新儀表板：${error.message}`;
    }
  }

  document.querySelectorAll('.range-switch button').forEach((button) => {
    button.addEventListener('click', () => {
      document.querySelector('.range-switch .selected')?.classList.remove('selected');
      button.classList.add('selected');
      selectedRange = button.dataset.range;
      refresh();
    });
  });

  $('threshold-toggle').addEventListener('click', () => {
    const form = $('threshold-form');
    const opening = form.classList.contains('hidden');
    form.classList.toggle('hidden', !opening);
    $('threshold-toggle').setAttribute('aria-expanded', String(opening));
  });

  $('threshold-form').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (!form.reportValidity()) return;
    const thresholds = Object.fromEntries(new FormData(form).entries());
    for (const key of Object.keys(thresholds)) thresholds[key] = Number(thresholds[key]);
    if (thresholds.temperature_low_c >= thresholds.temperature_high_c || thresholds.humidity_low_pct >= thresholds.humidity_high_pct) {
      setThresholdFeedback('各項下限必須低於對應上限。', true);
      return;
    }
    try {
      const response = await fetch('/api/anomaly/thresholds', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ thresholds }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || `HTTP ${response.status}`);
      setThresholdFeedback('門檻已儲存。');
      await refresh();
    } catch (error) {
      setThresholdFeedback(`儲存失敗：${error.message}`, true);
    }
  });

  function renderLlmRecommendation(result) {
    const sections = result.sections || {};
    $('llm-environment-state').textContent = sections['目前環境狀態'] || '—';
    const devices = sections['建議開啟的設備'] || '—';
    const icons = [['冷氣', '❄️'], ['冷房', '❄️'], ['暖氣', '🔥'], ['電暖器', '🔥'], ['除濕', '💧'], ['加濕', '🌫️']];
    const markers = [...new Set(icons.filter(([word]) => devices.includes(word)).map(([, emoji]) => emoji))];
    $('llm-devices').textContent = `${markers.join(' ')}${markers.length ? ' ' : '• '}${devices}`;
    $('llm-settings').textContent = sections['建議設定值'] || '—';
    $('llm-duration').textContent = sections['建議運轉時間'] || '—';
    $('llm-follow-up').textContent = sections['後續處理方式'] || '—';
    $('llm-analysis-time').textContent = localTime(result.analysis_time);
    $('llm-sensor-time').textContent = localTime(result.sensor_timestamp);
    $('llm-model').textContent = `${result.model_name || 'qwen3:8b'} · ${result.method || 'Ollama'}`;
    $('llm-empty').classList.add('hidden');
    $('llm-sections').classList.remove('hidden');
    $('llm-metadata').classList.remove('hidden');
  }

  async function loadLlmStatus() {
    try {
      const status = await getJson('/api/llm/status');
      $('llm-status').textContent = status.status === 'ready'
        ? `Ollama 已就緒 · ${status.model_name}`
        : (status.error || (status.status === 'model_not_installed' ? `模型 ${status.model_name} 尚未安裝。` : 'Ollama 尚未啟動。'));
      $('llm-status').classList.toggle('error-text', status.status !== 'ready');
      if (status.last_recommendation) renderLlmRecommendation(status.last_recommendation);
    } catch (error) {
      $('llm-status').textContent = `無法檢查 Ollama 狀態：${error.message}`;
      $('llm-status').classList.add('error-text');
    }
  }

  $('llm-analyze-button').addEventListener('click', async () => {
    const button = $('llm-analyze-button');
    if (button.disabled) return;
    button.disabled = true;
    $('llm-feedback').textContent = 'AI 分析中，請稍候';
    $('llm-feedback').classList.remove('error-text');
    try {
      const response = await fetch('/api/llm/analyze', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error?.message || `HTTP ${response.status}`);
      renderLlmRecommendation(result);
      $('llm-feedback').textContent = '分析完成。此建議依畫面標示的感測資料時間產生。';
    } catch (error) {
      $('llm-feedback').textContent = `本次分析未完成：${error.message}。若已有前次建議，仍保留其分析時間。`;
      $('llm-feedback').classList.add('error-text');
    } finally {
      button.disabled = false;
    }
  });

  for (const item of series) createChart(item);
  loadThresholds();
  loadLlmStatus();
  refresh();
  window.setInterval(refresh, POLL_MS);
  window.setInterval(() => {
    if (latestAge === null) return;
    if (latestAge + (Date.now() - lastPollAt) / 1000 > 10 && $('connection-badge').classList.contains('online')) {
      $('connection-badge').classList.replace('online', 'offline');
      $('connection-badge').querySelector('span').textContent = '資料中斷';
      $('device-status').textContent = '離線 / 資料過期';
      $('device-status').className = 'error-text';
      $('stale-alert').classList.remove('hidden');
      document.querySelectorAll('.metric-age').forEach((element) => { element.textContent = '已過期'; });
      $('anomaly-label').textContent = '設備離線';
      $('anomaly-label').className = 'state-offline';
      $('anomaly-message').textContent = '資料中斷；數值及警告標記僅代表最後收到的資料。';
    }
  }, 1000);
})();
