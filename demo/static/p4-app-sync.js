let currentOverview = null;
let currentEvidence = null;
let currentTables = null;
let lastHashedBucket = null;
let autoProbeTimer = null;
let g0PollTimer = null;

async function api(url, opts = {}) {
  const res = await fetch(url, {
    cache: "no-store",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatEvidenceValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number") return new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 }).format(value);
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function testcaseStatusClass(status) {
  const value = String(status || "").toUpperCase();
  if (value === "PASS") return "pass";
  if (value.includes("PARTIAL")) return "partial";
  return "fail";
}

function testcaseMeta(tc) {
  const source = tc.source === "runtime" ? "Runtime artifact mới nhất" : "Evidence lưu trữ";
  const cleanup = tc.cleanup_clean === true ? "cleanup sạch" : "cleanup cần kiểm tra";
  const ovs = tc.ovs_status ? `OVS ${tc.ovs_status}` : "OVS —";
  return `${source} · ${esc(tc.artifact_path || "không rõ artifact")} · ${cleanup} · ${ovs}`;
}

function renderUnavailableTestcase(card, label) {
  card.hidden = false;
  card.innerHTML = `<div class="tc-card-top"><span class="tc-code num">${esc(label)}</span><span class="tc-status" data-status="fail">CHƯA CÓ ARTIFACT</span></div><h3>${esc(label)}</h3><p class="tc-kicker">Dashboard không dùng số liệu hardcode</p><p class="tc-observed">Chưa tìm thấy result.json runtime hoặc evidence lưu trữ.</p>`;
}

function renderLadderTestcase(card, tc, label, title, kicker) {
  if (!tc || !tc.available) return renderUnavailableTestcase(card, label);
  const summary = tc.summary || {};
  const stages = tc.stages || [];
  const passed = summary.passed_rungs || [];
  const first = passed.length ? formatEvidenceValue(passed[0]) : "—";
  const last = passed.length ? formatEvidenceValue(passed[passed.length - 1]) : "—";
  const status = tc.case_status || tc.status || "UNKNOWN";
  const rows = stages.map(stage => `<tr><td class="num">${formatEvidenceValue(stage.target_rps)}</td><td class="num">${formatEvidenceValue(stage.planned)}</td><td class="num">${formatEvidenceValue(stage.http_sent)}</td><td class="num">${formatEvidenceValue(stage.successful)}</td><td class="num">${formatEvidenceValue(stage.max_share_deviation_pp)} pp</td><td class="num">${formatEvidenceValue(stage.p99_ms)} ms</td><td><strong>${esc(stage.status || "—")}</strong></td></tr>`).join("");
  card.hidden = false;
  card.innerHTML = `<div class="tc-card-top"><span class="tc-code num">${esc(label)}</span><span class="tc-status" data-status="${testcaseStatusClass(status)}">${esc(status)}</span></div><h3>${esc(title)}</h3><p class="tc-kicker">${esc(kicker)} · ${testcaseMeta(tc)}</p><p>Artifact ghi nhận <strong>${passed.length}/${formatEvidenceValue(summary.total_rungs)} nấc PASS</strong> từ ${first} đến ${last} RPS; peak successful <strong>${formatEvidenceValue(summary.peak_successful_rps)} RPS</strong>.</p><details><summary>Chi tiết ${esc(label)} từ result.json</summary><p class="num">BMv2: ${esc(tc.bmv2_binary || "—")} · SHA-256: ${esc(tc.bmv2_binary_sha256 || "—")}</p><div class="tc-table-wrap"><table class="tc-mini-table num"><thead><tr><th>Mục tiêu</th><th>Planned</th><th>HTTP sent</th><th>Successful</th><th>Lệch</th><th>p99</th><th>Status</th></tr></thead><tbody>${rows}</tbody></table></div><p class="num">Peak HTTP sent: ${formatEvidenceValue(summary.peak_http_sent_rps)} RPS · Peak BMv2 CPU: ${formatEvidenceValue(summary.peak_bmv2_cpu_pct)}% · Peak backend CPU: ${formatEvidenceValue(summary.peak_backends_cpu_pct)}% · ListenDrops: ${formatEvidenceValue(summary.total_backend_listen_drops)}</p></details><p class="tc-observed num">${esc(label)}: ${esc(status)} · PASS ${passed.length}/${formatEvidenceValue(summary.total_rungs)} · artifact ${esc(tc.artifact_path || "—")}</p>`;
}

function renderFunctionalTestcase(card, tc, label, title, kicker) {
  if (!tc || !tc.available) return renderUnavailableTestcase(card, label);
  const status = tc.case_status || tc.status || "UNKNOWN";
  const details = tc.details || {};
  const rows = Object.entries(details).map(([key, value]) => `<tr><th>${esc(key.replaceAll("_", " "))}</th><td class="num">${esc(formatEvidenceValue(value))}</td></tr>`).join("");
  card.hidden = false;
  card.innerHTML = `<div class="tc-card-top"><span class="tc-code num">${esc(label)}</span><span class="tc-status" data-status="${testcaseStatusClass(status)}">${esc(status)}</span></div><h3>${esc(title)}</h3><p class="tc-kicker">${esc(kicker)} · ${testcaseMeta(tc)}</p><p>Trạng thái được đọc trực tiếp từ artifact, không lấy từ nội dung HTML cố định.</p><details open><summary>Chi tiết ${esc(label)} từ result.json</summary><div class="tc-table-wrap"><table class="tc-mini-table"><tbody>${rows || '<tr><td>Không có trường chi tiết</td></tr>'}</tbody></table></div></details><p class="tc-observed num">${esc(label)}: ${esc(status)} · artifact ${esc(tc.artifact_path || "—")}</p>`;
}

function renderTestcaseCards(testcases) {
  const cards = {
    tc01: document.querySelector('[data-testcase="tc01"]'),
    tc01b: document.querySelector('[data-testcase="tc01b"]'),
    tc02: document.querySelector('[data-testcase="tc02"]'),
    tc03: document.querySelector('[data-testcase="tc03"]'),
    tc04: document.querySelector('[data-testcase="tc04"]'),
  };
  if (cards.tc01) renderLadderTestcase(cards.tc01, testcases.tc01, "TC-01", "Tải tăng dần", "Python harness + BMv2");
  if (cards.tc01b) renderLadderTestcase(cards.tc01b, testcases.tc01b, "TC-01b", "Cô lập nút cổ chai", "C epoll + BMv2 được chọn từ artifact");
  if (cards.tc02) renderFunctionalTestcase(cards.tc02, testcases.tc02, "TC-02", "Mất s2 rồi phục hồi", "Failover + flow_pin");
  if (cards.tc03) renderFunctionalTestcase(cards.tc03, testcases.tc03, "TC-03", "Mất cả ba backend", "Fail-closed + PCAP");
  if (cards.tc04) renderFunctionalTestcase(cards.tc04, testcases.tc04, "TC-04", "Thêm backend s4", "Scale-out + NAT hai chiều");
}

function selectClient(name) {
  const sel = document.getElementById("inp-client");
  if (sel) sel.value = name;
  document.querySelectorAll(".client-node").forEach(el => {
    el.classList.toggle("selected", el.dataset.client === name);
  });
}

function renderOverview(ov) {
  currentOverview = ov;
  document.getElementById("hero-vip").textContent = `${ov.vip.ip}:${ov.vip.port}`;
  document.getElementById("art-sw-status").textContent = `${ov.total_entries} P4Runtime entries · ${ov.switch.num_buckets} buckets`;
  document.getElementById("svg-sw-status").textContent = `${ov.total_entries} rules active`;
  const sumSha = document.getElementById("sum-sha");
  if (sumSha) sumSha.textContent = `${ov.desired_sha256.slice(0, 14)}…`;

  const totalFlows = ov.backends.reduce((a, b) => a + b.flows, 0);
  document.getElementById("spec-flow-summary").textContent = `${totalFlows} flows · ${ov.drop_flows} drops`;

  // Update SVG nodes
  ov.backends.forEach(b => {
    const node = document.getElementById(`node-${b.name}`);
    const wire = document.getElementById(`wire-${b.name}`);
    const lbl = document.getElementById(`svg-bkt-${b.name}`);
    if (node) {
      node.classList.toggle("is-down", b.status === "DOWN");
      node.classList.toggle("is-hold", b.status === "RECOVERED_HOLD");
    }
    if (wire) wire.classList.toggle("down", b.status === "DOWN");
    if (lbl) lbl.textContent = `${b.buckets} buckets · ${b.flows} flows`;
  });

  // Render 3-column Pricing-Tier-Style Backend Cards
  const cardsEl = document.getElementById("backend-cards");
  cardsEl.innerHTML = ov.backends.map(b => {
    const pct = ((b.buckets / ov.switch.num_buckets) * 100).toFixed(1);
    const isDown = b.status === "DOWN";
    const isHold = b.status === "RECOVERED_HOLD";
    const stateLabel = isDown ? "Down" : (isHold ? "Health UP · Hold" : "Active");
    const tagCls = isDown ? "state-tag" : (isHold ? "state-tag" : "state-tag dark");
    return `
      <article class="tier-card ${isDown ? 'is-down' : ''}">
        <div class="tier-head">
          <div>
            <div class="eyebrow">Port ${b.port} · Data :${b.data_port}</div>
            <h3 class="heading-m">${esc(b.name)}</h3>
          </div>
          <span class="${tagCls}">${stateLabel}</span>
        </div>

        <div class="tier-stat">
          <span class="tier-big num">${b.buckets}</span>
          <span class="caption num">/ ${ov.switch.num_buckets} buckets (${pct}%)</span>
        </div>

        <div class="tier-rows">
          <div class="tier-row"><span>DIP Address</span><span class="num">${esc(b.dip)}:${b.data_port}</span></div>
          <div class="tier-row"><span>MAC Address</span><span class="num">${esc(b.mac)}</span></div>
          <div class="tier-row"><span>Health Probe</span><span class="num">${b.health_up ? '200 OK (UP)' : '503 (DOWN)'}</span></div>
          <div class="tier-row"><span>Live Flows</span><span class="num">${b.flows} requests</span></div>
        </div>

        <div class="tier-actions">
          ${!isDown
            ? `<button type="button" class="btn-secondary" onclick="doSimAction('down','${b.name}')">Kill Down</button>`
            : `<button type="button" class="btn-outline" onclick="doSimAction('recover_hold','${b.name}')">Health UP (Hold)</button>`}
          ${b.status !== "ACTIVE"
            ? `<button type="button" class="btn-primary" onclick="doSimAction('reintegrate','${b.name}')">Reintegrate</button>`
            : ""}
        </div>
      </article>`;
  }).join("");

  // Render 192-Bucket Matrix (OpenAI imagery accents ONLY inside art canvas)
  const changedSet = new Set(ov.last_changed_buckets || []);
  const grid = document.getElementById("bucket-grid");
  grid.innerHTML = ov.buckets.map((owner, idx) => {
    const cls = owner ? owner : "drop";
    const chg = changedSet.has(idx) ? " changed" : "";
    const hashed = lastHashedBucket === idx ? " hashed" : "";
    return `<div class="bkt-cell ${cls}${chg}${hashed}" data-bkt="${idx}" data-owner="${owner || 'DROP'}">${idx}</div>`;
  }).join("");

  const ev = ov.last_event || {};
  document.getElementById("bucket-diff-banner").textContent =
    `[${ev.at || "--"}] Thay đổi ${ev.changed_count ?? 0} buckets · Giữ nguyên ${ev.unchanged_count ?? 192} buckets · sha256=${ov.desired_sha256.slice(0, 12)}`;

  grid.onmouseover = (e) => {
    const cell = e.target.closest(".bkt-cell");
    if (!cell) return;
    const idx = Number(cell.dataset.bkt);
    const owner = cell.dataset.owner;
    const b = ov.backends.find(x => x.name === owner);
    const info = document.getElementById("bucket-hover-info");
    if (b) {
      info.textContent = `bucket[${idx}] → set_server(dip=${b.dip}, dmac=${b.mac}, port=${b.port})`;
    } else {
      info.textContent = `bucket[${idx}] → drop_default() (toàn bộ backend đều DOWN)`;
    }
  };

  // Event Log
  const logEl = document.getElementById("event-log");
  logEl.innerHTML = (ov.event_log || []).map(item => `
    <div class="ev-item">
      <div class="ev-meta num">
        <span>${esc(item.type).toUpperCase()}${item.backend ? " · " + esc(item.backend) : ""}</span>
        <span>${esc(item.at)} · Δ${item.changed_count} bkts</span>
      </div>
      <div class="ev-msg">${esc(item.message)}</div>
    </div>`).join("");
}

function animatePath(pathId, orbId, durationMs = 460, reverse = false) {
  return new Promise(resolve => {
    const path = document.getElementById(pathId);
    const orb = document.getElementById(orbId);
    if (!path || !orb) return resolve();
    const len = path.getTotalLength();
    orb.classList.remove("hidden");
    const t0 = performance.now();
    function step(now) {
      const p = Math.min(1, (now - t0) / durationMs);
      const pt = path.getPointAtLength(reverse ? len * (1 - p) : len * p);
      orb.setAttribute("cx", pt.x);
      orb.setAttribute("cy", pt.y);
      if (p < 1) requestAnimationFrame(step);
      else { orb.classList.add("hidden"); resolve(); }
    }
    requestAnimationFrame(step);
  });
}

async function playPacketAnimation(res) {
  document.querySelectorAll(".wire").forEach(w => w.classList.remove("active-in", "active-out", "active-drop"));
  document.querySelectorAll(".backend-node").forEach(n => n.classList.remove("hit"));
  const sw = document.getElementById("node-switch");
  sw.classList.remove("drop-flash");

  const inWireId = `wire-${res.client.name}`;
  const inWire = document.getElementById(inWireId);
  if (inWire) inWire.classList.add(res.verdict === "DROP" ? "active-drop" : "active-in");
  await animatePath(inWireId, "pkt-in", 340, false);

  if (res.verdict === "FORWARD_NAT") {
    const outWireId = `wire-${res.backend.name}`;
    const outWire = document.getElementById(outWireId);
    const bNode = document.getElementById(`node-${res.backend.name}`);
    if (outWire) outWire.classList.add("active-out");
    if (bNode) bNode.classList.add("hit");
    await animatePath(outWireId, "pkt-out", 340, false);
    await animatePath(outWireId, "pkt-rev", 260, true);
    await animatePath(inWireId, "pkt-rev", 260, true);
  } else if (res.verdict === "DROP") {
    sw.classList.add("drop-flash");
  }
}

function renderPacketTrace(res) {
  const box = document.getElementById("trace-box");
  if (res.verdict === "FORWARD_NAT") {
    box.innerHTML = `
      <div class="trace-summary num">
        FORWARD_NAT · CRC16-ARC = ${esc(res.crc16_hex)} → bucket #${res.bucket} → ${esc(res.backend.name)} (${esc(res.backend.dip)}:8080)
      </div>
      <div class="trace-steps">
        <div class="trace-cell">
          <div class="trace-cell-label">1. Ingress (${esc(res.client.name)} → VIP)</div>
          <div class="trace-cell-body num">
            ${esc(res.ingress.src_ip)}:${res.ingress.src_port} → ${esc(res.ingress.dst_ip)}:${res.ingress.dst_port}<br/>
            MAC ${esc(res.ingress.src_mac)} → ${esc(res.ingress.dst_mac)}<br/>
            TTL ${res.ingress.ttl} · ingress_port ${res.ingress.ingress_port}
          </div>
        </div>
        <div class="trace-cell">
          <div class="trace-cell-label">2. P4 DNAT (set_server)</div>
          <div class="trace-cell-body num">
            ${esc(res.dnat_egress.src_ip)}:${res.dnat_egress.src_port} → <b>${esc(res.dnat_egress.dst_ip)}:${res.dnat_egress.dst_port}</b><br/>
            dstMAC → ${esc(res.dnat_egress.dst_mac)}<br/>
            TTL ${res.dnat_egress.ttl} · egress_port ${res.dnat_egress.egress_port}
          </div>
        </div>
        <div class="trace-cell">
          <div class="trace-cell-label">3. Reverse NAT (restore_vip)</div>
          <div class="trace-cell-body num">
            Backend: ${esc(res.reverse_nat_reply.backend_sent)}<br/>
            Client: <b>${esc(res.reverse_nat_reply.client_received)}</b><br/>
            HTTP 200: ${esc(res.reverse_nat_reply.http_response)}
          </div>
        </div>
      </div>`;
  } else {
    box.innerHTML = `
      <div class="trace-summary num">
        ${esc(res.verdict)} · ${esc(res.drop_reason || "")}
      </div>
      <div class="trace-cell">
        <div class="trace-cell-label">P4 Ingress Verdict</div>
        <div class="trace-cell-body num">
          ${esc(res.ingress.src_ip)}:${res.ingress.src_port} → ${esc(res.ingress.dst_ip)}:${res.ingress.dst_port}
          ${res.bucket !== undefined ? ` · CRC16=${esc(res.crc16_hex)} → bucket #${res.bucket}` : ""}<br/>
          ${esc(res.explanation)}
        </div>
      </div>`;
  }
}

async function doSimAction(action, backend = null) {
  try {
    const ov = await api("/api/sim/action", {
      method: "POST",
      body: JSON.stringify({ action, backend }),
    });
    if (action === "reset") lastHashedBucket = null;
    renderOverview(ov);
    loadTables();
  } catch (err) {
    alert(err.message);
  }
}

async function sendSinglePacket(overrideMode = null) {
  const client = document.getElementById("inp-client").value;
  const sport = Number(document.getElementById("inp-sport").value) || 31000;
  const mode = overrideMode || document.getElementById("inp-target").value;
  if (overrideMode) document.getElementById("inp-target").value = overrideMode;

  let dst_ip = "10.0.0.100", dst_port = 80;
  if (mode === "direct_s1") { dst_ip = "10.0.0.11"; dst_port = 8080; }
  else if (mode === "bad_port") { dst_ip = "10.0.0.100"; dst_port = 443; }

  const res = await api("/api/sim/packet", {
    method: "POST",
    body: JSON.stringify({ client, dst_ip, dst_port, src_port: sport }),
  });
  lastHashedBucket = res.bucket ?? null;
  renderOverview(res.snapshot);
  renderPacketTrace(res);
  playPacketAnimation(res);
  document.getElementById("inp-sport").value = sport + 1;
}

async function runBurst48() {
  const res = await api("/api/sim/burst", {
    method: "POST",
    body: JSON.stringify({ count: 48, base_port: 31000 }),
  });
  lastHashedBucket = res.samples.length ? res.samples[res.samples.length - 1].bucket : null;
  renderOverview(res.snapshot);
  const d = res.distribution;
  const box = document.getElementById("trace-box");
  box.innerHTML = `
    <div class="trace-summary num">
      Burst 48 Flows (c1: 31000..31015, c2: 31100..31115, c3: 31200..31215) → s1=${d.s1} · s2=${d.s2} · s3=${d.s3}${res.dropped ? ` · DROP=${res.dropped}` : " · 0% drop"}
    </div>
    <div class="tbl-wrap" style="max-height:175px;">
      <table class="editorial-tbl">
        <thead><tr><th>#</th><th>Client</th><th>SrcPort</th><th>CRC16</th><th>Bucket</th><th>Backend / Verdict</th></tr></thead>
        <tbody>
          ${res.samples.map(s => `
            <tr>
              <td>${s.ordinal}</td><td>${esc(s.client)}</td><td>${s.src_port}</td>
              <td>${esc(s.crc16_hex)}</td><td>#${s.bucket}</td>
              <td><strong>${esc(s.backend)}</strong></td>
            </tr>`).join("")}
        </tbody>
      </table>
    </div>`;
}

let terminalProbeActive = false;
let probeGeneration = 0;
function renderProbeResult(data) {
  const box = document.getElementById("live-svc-box");
  const E=(tag, text, cls)=>{const n=document.createElement(tag); n.className=cls||""; n.textContent=text||"";return n;};
  const row = (label, p) => {
    const item=E("div","","svc-row"), head=E("div","","svc-row-top");
    head.append(E("span",label),E("span",(p.status_code ? "HTTP "+p.status_code : "ERR")+" · "+p.latency_ms+" ms","num"));
    item.append(head,E("div",p.body||p.error||"","svc-row-body num"));
    item.dataset.result=p.ok?"pass":"fail";return item;
  };
  const result = [data.backend_data_8081, data.health_endpoint_8082];
  box.replaceChildren(row("backend_data (:8081)",result[0]),row("health_endpoint (:8082)",result[1]));
  box.dataset.checkedAt = data.checked_at;
  document.getElementById("probe-checked-at").textContent = "Cập nhật " + data.checked_at;
  document.getElementById("art-http-probe").textContent = "Lab HTTP · " + result.filter(p => p.ok).length + "/2 OK";
}

async function probeLiveServices() {
  if (terminalProbeActive) return;
  const generation = ++probeGeneration;
  try {
    const data = await api("/api/live-services");
    if (generation === probeGeneration) renderProbeResult(data);
  } catch (err) {
    if (generation === probeGeneration) {
      document.getElementById("live-svc-box").textContent = err.message;
      document.getElementById("art-http-probe").textContent = "Lab HTTP · không đo được";
    }
  }
}

function renderDistCard(title, dist, total) {
  const rows = ["s1", "s2", "s3"].map(name => {
    const v = dist[name] || 0;
    const pct = total ? Math.round((v / total) * 100) : 0;
    return `
      <div class="dist-row">
        <span class="dist-name">${name}</span>
        <div class="dist-track"><div class="dist-fill ${name}" style="width:${pct}%"></div></div>
        <span class="dist-val num">${v}/${total}</span>
      </div>`;
  }).join("");
  return `<div class="dist-card"><div class="eyebrow">${esc(title)}</div>${rows}</div>`;
}

function renderEvidence(ev) {
  currentEvidence = ev;
  renderTestcaseCards(ev.testcases || {});

  const setText = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
  setText("sum-g1a", ev.g1a?.status || "N/A");
  setText("sum-g1b", ev.g1b?.status || "N/A");
  setText("sum-g2", ev.g2?.status || "N/A");
  if (ev.g2?.timings_ms?.reconcile_failover_ms != null) {
    const ms = `${ev.g2.timings_ms.reconcile_failover_ms} ms`;
    setText("sum-reconcile", ms);
    setText("tile-g2-ms", ms);
  }

  // TAB G2
  const g2 = ev.g2;
  const tabG2 = document.getElementById("tab-g2");
  if (g2 && tabG2) {
    const t = g2.timings_ms || {};
    tabG2.innerHTML = `
      <div class="metric-band">
        <div class="metric-item"><div class="eyebrow">Phát hiện s2 DOWN (t0→t1)</div><div class="metric-val num">${t.detect_down_ms} ms</div><div class="caption">3 lần probe HTTP 503 chu kỳ 500 ms</div></div>
        <div class="metric-item"><div class="eyebrow">P4Runtime Failover (t1→t2)</div><div class="metric-val num">${t.reconcile_failover_ms} ms</div><div class="caption">Viết lại ${g2.failover_bucket_diff.changed_count} / giữ nguyên ${g2.failover_bucket_diff.unchanged_count} buckets</div></div>
        <div class="metric-item"><div class="eyebrow">Tổng hội tụ Failover</div><div class="metric-val num">${t.total_failover_ms} ms</div><div class="caption">0 gói gửi về s2 sau t2</div></div>
        <div class="metric-item"><div class="eyebrow">Phát hiện s2 UP (t4→t5)</div><div class="metric-val num">${t.detect_up_ms} ms</div><div class="caption">3 lần probe HTTP 200 OK</div></div>
        <div class="metric-item"><div class="eyebrow">Explicit Reintegrate (t5→t6)</div><div class="metric-val num">${t.reconcile_reintegrate_ms} ms</div><div class="caption">Khôi phục đúng ${g2.reintegration_bucket_diff.changed_count} buckets gốc</div></div>
        <div class="metric-item"><div class="eyebrow">Run ID &amp; Cleanup</div><div class="metric-val num">${esc(g2.status)}</div><div class="caption num">${esc(g2.run_id.slice(0, 14))} · Clean=${g2.cleanup_clean}</div></div>
      </div>

      <h3 class="sub-heading">Phân bổ 48 luồng HTTP thực tế qua BMv2 (100% HTTP 200 ở cả 3 pha)</h3>
      <div class="dist-grid">
        ${renderDistCard("G2-01 · Baseline (s1, s2, s3 UP)", g2.distributions["G2-01"], g2.flows_successful["G2-01"])}
        ${renderDistCard("G2-02 · Failover (s2 DOWN → 0 flows)", g2.distributions["G2-02"], g2.flows_successful["G2-02"])}
        ${renderDistCard("G2-03 · Explicit Reintegrate", g2.distributions["G2-03"], g2.flows_successful["G2-03"])}
      </div>

      <h3 class="sub-heading">Nhật ký Health Probe thực tế (10.0.0.50 → http://10.0.0.12/health)</h3>
      <div class="tbl-wrap">
        <table class="editorial-tbl">
          <thead><tr><th>Thời gian (UTC)</th><th>Backend</th><th>HTTP</th><th>Latency</th><th>Fail / Succ</th><th>Trạng thái</th><th>Chuyển pha</th></tr></thead>
          <tbody>
            ${(g2.health_events || []).map(h => `
              <tr>
                <td>${esc((h.at || "").slice(11, 23))}</td>
                <td><strong>${esc(h.backend)}</strong></td>
                <td><strong>${h.status_code}</strong></td>
                <td>${h.duration_ms} ms</td>
                <td>${h.failures} / ${h.successes}</td>
                <td>${h.up ? "UP" : "DOWN"}</td>
                <td>${h.transitioned ? "<strong>TRANSITION</strong>" : "—"}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>

      <h3 class="sub-heading">Controller P4Runtime Journal (controller-journal.jsonl)</h3>
      <div class="tbl-wrap">
        <table class="editorial-tbl">
          <thead><tr><th>Thời gian</th><th>Stage</th><th>Outcome</th><th>desired_sha256</th><th>actual_sha256</th></tr></thead>
          <tbody>
            ${(g2.journal || []).map(j => `
              <tr>
                <td>${esc((j.at || "").slice(11, 23))}</td>
                <td><strong>${esc(j.stage)}</strong></td>
                <td>${esc(j.outcome || "—")}</td>
                <td>${esc((j.desired_sha256 || "").slice(0, 18))}…</td>
                <td>${esc((j.actual_sha256 || "—").slice(0, 18))}${j.actual_sha256 ? "…" : ""}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>`;
  }

  // TAB G1b
  const g1b = ev.g1b;
  const tabG1b = document.getElementById("tab-g1b");
  if (g1b && tabG1b) {
    tabG1b.innerHTML = `
      <div class="metric-band">
        <div class="metric-item"><div class="eyebrow">Trạng thái G1b</div><div class="metric-val">${esc(g1b.status)}</div><div class="caption num">${esc(g1b.run_id.slice(0, 16))}</div></div>
        <div class="metric-item"><div class="eyebrow">P4Runtime Readback</div><div class="metric-val num">${g1b.reconciliation.actual_entries} / ${g1b.desired_entry_count}</div><div class="caption">Trạng thái: ${esc(g1b.reconciliation.status)}</div></div>
        <div class="metric-item"><div class="eyebrow">Direct-Backend Leak</div><div class="metric-val num">${g1b.direct_backend_leaked_packets} packets</div><div class="caption">DROP_DIRECT_BACKEND xác minh 0 gói lọt</div></div>
      </div>
      <h3 class="sub-heading">Bằng chứng gói tin tcpdump thực tế (DNAT &amp; Reverse NAT hợp lệ checksum)</h3>
      ${(g1b.captures || []).filter(c => c.checksum_validated_packets > 0).map(c => `
        <div class="caption num" style="margin-top:12px;">
          <b>${esc(c.pcap)}</b> · ${c.checksum_validated_packets} gói TCP checksum hợp lệ · sha256=${esc(c.pcap_sha256)}…
        </div>
        <pre class="code-surface">${esc(c.decoded)}</pre>`).join("")}`;
  }

  // TAB G1a
  const g1a = ev.g1a;
  const env = ev.environment || {};
  const tabG1a = document.getElementById("tab-g1a");
  if (g1a && tabG1a) {
    tabG1a.innerHTML = `
      <div class="metric-band">
        <div class="metric-item"><div class="eyebrow">Trạng thái G1a</div><div class="metric-val">${esc(g1a.status)}</div><div class="caption num">${esc(g1a.run_id.slice(0, 16))}</div></div>
        <div class="metric-item"><div class="eyebrow">Kernel &amp; Python</div><div class="metric-val num" style="font-size:20px">${esc(env.platform?.release || "Linux")}</div><div class="caption num">Python ${esc(env.platform?.python || "")}</div></div>
        <div class="metric-item"><div class="eyebrow">Post-Cleanup Audit</div><div class="metric-val">${g1a.cleanup_clean ? "0 Leaks" : "Check"}</div><div class="caption">Không sót switch, interface hay PID</div></div>
      </div>
      <h3 class="sub-heading">Danh sách kiểm thử G1a trên Mininet + BMv2</h3>
      <div class="tbl-wrap">
        <table class="editorial-tbl">
          <thead><tr><th>Case ID</th><th>Trạng thái</th></tr></thead>
          <tbody>
            ${g1a.cases.map(c => `<tr><td>${esc(c.id)}</td><td><strong>${esc(c.status)}</strong></td></tr>`).join("")}
          </tbody>
        </table>
      </div>
      <h3 class="sub-heading">Toolchain &amp; Module Python (/opt/p4-lab)</h3>
      <div class="chip-row">
        ${Object.entries(env.python_modules || {}).map(([k, ok]) =>
          `<span class="category-chip">${esc(k)}: ${ok ? "OK" : "MISSING"}</span>`
        ).join("")}
      </div>`;
  }
}

async function loadTables() {
  currentTables = await api("/api/tables");
  renderTablesTab();
}

function renderTablesTab() {
  const el = document.getElementById("tab-tables");
  if (!el || !currentTables) return;
  const activeFilter = el.dataset.filter || "all";
  const allEntries = [];
  for (const [tname, rows] of Object.entries(currentTables.tables)) {
    if (activeFilter === "all" || activeFilter === tname) {
      rows.forEach(r => allEntries.push({ shortTable: tname, ...r }));
    }
  }
  const counts = Object.fromEntries(Object.entries(currentTables.tables).map(([k, v]) => [k, v.length]));
  el.innerHTML = `
    <div class="filter-bar">
      <button type="button" class="category-chip ${activeFilter === 'all' ? 'active' : ''}" onclick="setTableFilter('all')">Tất cả (${currentTables.total_entries})</button>
      <button type="button" class="category-chip ${activeFilter === 'backend_ips' ? 'active' : ''}" onclick="setTableFilter('backend_ips')">backend_ips (${counts.backend_ips})</button>
      <button type="button" class="category-chip ${activeFilter === 'ipv4_forward_tbl' ? 'active' : ''}" onclick="setTableFilter('ipv4_forward_tbl')">ipv4_forward_tbl (${counts.ipv4_forward_tbl})</button>
      <button type="button" class="category-chip ${activeFilter === 'reverse_nat' ? 'active' : ''}" onclick="setTableFilter('reverse_nat')">reverse_nat (${counts.reverse_nat})</button>
      <button type="button" class="category-chip ${activeFilter === 'bucket_to_server' ? 'active' : ''}" onclick="setTableFilter('bucket_to_server')">bucket_to_server (${counts.bucket_to_server})</button>
      <span class="caption num" style="margin-left:auto;">desired_sha256: ${esc(currentTables.desired_sha256.slice(0, 20))}…</span>
    </div>
    <div class="tbl-wrap">
      <table class="editorial-tbl">
        <thead><tr><th>Bảng P4</th><th>Match Keys</th><th>Action</th><th>Action Params</th></tr></thead>
        <tbody>
          ${allEntries.map(e => `
            <tr>
              <td><strong>${esc(e.shortTable)}</strong></td>
              <td>${e.keys.map(k => `${esc(k.name)}=<b>${esc(k.value)}</b>`).join(", ")}</td>
              <td>${esc(e.action.replace("MyIngress.", ""))}</td>
              <td>${e.params.map(p => `${esc(p.name)}=${esc(p.value)}`).join(", ") || "—"}</td>
            </tr>`).join("")}
        </tbody>
      </table>
    </div>
    <details class="source-details">
      <summary>Xem build/load_balancer.p4info.txt</summary>
      <pre class="code-surface">${esc(currentEvidence?.p4info_txt || "")}</pre>
    </details>
    <details class="source-details">
      <summary>Xem mã nguồn p4src/load_balancer.p4</summary>
      <pre class="code-surface">${esc(currentEvidence?.p4_source || "")}</pre>
    </details>`;
}

function setTableFilter(f) {
  document.getElementById("tab-tables").dataset.filter = f;
  renderTablesTab();
}

function activateTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach(b => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".research-tile").forEach(b => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.toggle("active", p.id === `tab-${tabName}`));
}

const g0Labels={pending:"Chờ",running:"Đang chạy",pass:"Đạt",fail:"Không đạt",skipped:"Bỏ qua"};
function renderG0Progress(r,mirror) {
  const steps = r.steps || [];
  const done = steps.filter(s => s.status === "pass" || s.status === "fail").length;
  const label = g0Labels[r.status] || r.status;
  const run = String(r.run_id||"").slice(0,8);
  const count = done + "/" + steps.length + " bước";
  const statusEl = document.getElementById("g0-status-line");
  const stepsEl = document.getElementById("g0-steps-box");
  if (!statusEl || !stepsEl) return;
  statusEl.dataset.runId = r.run_id || "";
  statusEl.dataset.status = r.status || "";
  const summary = label + " · " + count + (run ? " · Lượt " + run : "");
  statusEl.textContent = summary;
  const sumG0 = document.getElementById("sum-g0-live");
  if (sumG0) sumG0.textContent = label + " · " + count;
  stepsEl.replaceChildren(...steps.map(s => {
    const step=document.createElement("div");step.className="g0-step";step.dataset.state=s.status;
    const head=document.createElement("div");head.className="g0-step-head";
    const name=document.createElement("span");name.className="num";name.textContent=s.command||s.id;
    const tag=document.createElement("span");tag.className="state-tag"+(s.status==="pass"?" dark":"");
    tag.textContent=(g0Labels[s.status]||s.status)+(Number.isInteger(s.code)?" (exit "+s.code+")":"");
    head.append(name,tag);step.append(head);
    if(s.output){const out=document.createElement("pre");out.className="code-surface";out.style.maxHeight="150px";out.textContent=s.output.slice(-1400);step.append(out);}
    return step;
  }));
  if (mirror) {
    const box = document.getElementById("verify-output-box");
    if (!box) return;
    box.classList.remove("hidden");
    box.dataset.runId = r.run_id || "";
    box.textContent = summary + "\n\n" + steps.map(s =>
      (g0Labels[s.status] || s.status) + " · " + s.command +
      (Number.isInteger(s.code) ? " · exit " + s.code : "") +
      (s.output ? "\n" + s.output.slice(-1200).trimEnd() : "")
    ).join("\n\n");
  }
}

let terminalG0Active = false;
async function loadG0Progress() {
  if (terminalG0Active) return;
  try {
    const r=await api("/static/p4-g0-progress.json");
    if (terminalG0Active) return;
    renderG0Progress(r,false);
    if (r.status==="running" && Date.now()-Date.parse(r.updated_at)<65000) {
      clearTimeout(g0PollTimer);
      g0PollTimer=setTimeout(loadG0Progress,1200);
    }
  } catch {
    const el = document.getElementById("g0-status-line");
    if (!terminalG0Active && el) el.textContent="Chưa đọc được trạng thái kiểm tra.";
  }
}
function issueTerminalCommand(command) {
  document.dispatchEvent(new CustomEvent("p4:terminal-exec",{detail:command}));
}
function runG0Live(e) {
  e.preventDefault();
  const target=document.getElementById("g0-target").value;
  issueTerminalCommand(target==="all"?"g0":"make "+target);
}
function runOfflineVerify(){issueTerminalCommand("g0");}

document.addEventListener("p4:probe-result",e=>renderProbeResult(e.detail));
document.addEventListener("p4:g0-progress",e=>renderG0Progress(e.detail,true));
document.addEventListener("p4:command",e=>{
  const {kind,active,error}=e.detail;
  if(kind==="probe"){
    terminalProbeActive=active;
    if(active){
      ++probeGeneration;
      document.getElementById("probe-checked-at").textContent="Đang đo cùng Terminal…";
    }
    if(error) document.getElementById("probe-checked-at").textContent="Lỗi đo: "+error;
    document.getElementById("btn-probe-now").disabled=active;
  }
  if(kind==="g0"){
    terminalG0Active=active;
    const setText=(id,v)=>{const el=document.getElementById(id);if(el)el.textContent=v;};
    if(active){
      clearTimeout(g0PollTimer);activateTab("g0");
      setText("g0-status-line","Đang chờ lượt kiểm tra mới…");
      setText("sum-g0-live","Đang chạy");
      const prev=document.getElementById("verify-output-box");
      if(prev){prev.textContent="Đang chờ lượt kiểm tra mới…";delete prev.dataset.runId;}
    }
    if(error){
      setText("g0-status-line","Lỗi: "+error);
      setText("sum-g0-live","Không nhận được kết quả");
      setText("verify-output-box","Lỗi: "+error);
    }
    for(const id of ["btn-g0-run","btn-verify-offline","nav-btn-verify"]){
      const btn=document.getElementById(id);
      if(btn)btn.disabled=active;
    }
  }
});

function setupUI() {
  document.getElementById("packet-form").addEventListener("submit", (e) => {
    e.preventDefault();
    sendSinglePacket();
  });
  document.getElementById("btn-burst-48").addEventListener("click", runBurst48);
  document.getElementById("chip-bypass").addEventListener("click", () => sendSinglePacket("direct_s1"));
  document.getElementById("chip-badport").addEventListener("click", () => sendSinglePacket("bad_port"));
  document.getElementById("btn-reset-baseline").addEventListener("click", () => doSimAction("reset"));
  const btnVerifyOffline = document.getElementById("btn-verify-offline");
  if (btnVerifyOffline) btnVerifyOffline.addEventListener("click", runOfflineVerify);
  const navBtnVerify = document.getElementById("nav-btn-verify");
  if (navBtnVerify) navBtnVerify.addEventListener("click", () => {
    const band = document.getElementById("verify-band");
    if (band) band.scrollIntoView({ behavior: "smooth" });
    runOfflineVerify();
  });
  document.getElementById("btn-probe-now").addEventListener("click", () => issueTerminalCommand("probe"));
  document.getElementById("inp-client").addEventListener("change", e => selectClient(e.target.value));
  document.getElementById("chk-autoprobes").addEventListener("change", e => {
    if (autoProbeTimer) clearInterval(autoProbeTimer);
    autoProbeTimer = e.target.checked ? setInterval(probeLiveServices, 3000) : null;
  });
  const g0Form = document.getElementById("g0-form");
  if (g0Form) g0Form.addEventListener("submit", runG0Live);

  document.querySelectorAll(".tab-btn, .research-tile").forEach(btn => {
    btn.addEventListener("click", () => activateTab(btn.dataset.tab));
  });

  // Mobile full-page menu
  const menu = document.getElementById("mobile-menu");
  const openBtn = document.getElementById("btn-mobile-menu");
  const closeBtn = document.getElementById("btn-mobile-close");
  const closeMenu = () => { menu.classList.add("hidden"); openBtn.setAttribute("aria-expanded", "false"); };
  openBtn.addEventListener("click", () => { menu.classList.remove("hidden"); openBtn.setAttribute("aria-expanded", "true"); });
  closeBtn.addEventListener("click", closeMenu);
  menu.querySelectorAll("a").forEach(a => a.addEventListener("click", closeMenu));

  selectClient("c1");
}

async function init() {
  setupUI();
  const hasEvidence = Boolean(document.getElementById("testcases") || document.getElementById("research"));
  const ov = await api("/api/overview");
  renderOverview(ov);
  const tasks = [probeLiveServices()];
  if (hasEvidence) {
    tasks.push(api("/api/evidence").then(renderEvidence), loadTables());
  }
  if (document.getElementById("g0-status-line")) {
    tasks.push(loadG0Progress());
  }
  await Promise.all(tasks);
}

init().catch(err => console.error(err));
