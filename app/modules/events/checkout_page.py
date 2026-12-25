# ruff: noqa: E501
"""Remita / Flutterwave-style public web checkout page for Credify Event Tickets."""

import html
import json


def render_event_checkout_html(event_code: str, preselected_tier_id: str | None = None) -> str:
    safe_code = html.escape(event_code.strip().upper())
    code_json = json.dumps(event_code.strip().upper())
    tier_json = json.dumps(preselected_tier_id or "")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Credify Pay · Event Checkout ({safe_code})</title>
<style>
  :root {{
    --deep: #087254;
    --deeper: #065740;
    --mint: #10B86D;
    --tint: #E9F7F1;
    --bg: #F4F7F6;
    --card: #FFFFFF;
    --text: #101A1F;
    --muted: #586A72;
    --border: #DCE5E2;
    --danger: #C53030;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif; }}
  body {{ background: var(--bg); color: var(--text); min-height: 100vh; padding: 16px; display: flex; justify-content: center; }}
  .shell {{ width: 100%; max-width: 460px; }}
  .topbar {{ display: flex; justify-content: space-between; align-items: center; padding: 8px 4px 16px; }}
  .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 800; font-size: 19px; color: var(--deep); }}
  .brand-dot {{ width: 32px; height: 32px; border-radius: 10px; background: linear-gradient(135deg, var(--deep), var(--mint)); color: #fff; display: grid; place-items: center; font-weight: 800; }}
  .pill {{ background: var(--tint); color: var(--deep); padding: 5px 11px; border-radius: 999px; font-size: 12px; font-weight: 700; letter-spacing: .3px; }}
  .card {{ background: var(--card); border-radius: 22px; padding: 20px; box-shadow: 0 10px 30px rgba(8,114,84,.08); margin-bottom: 14px; border: 1px solid rgba(8,114,84,.06); }}
  .hero {{ background: linear-gradient(135deg, var(--deep), var(--deeper)); color: #fff; }}
  .hero h1 {{ font-size: 22px; line-height: 1.25; margin: 10px 0 6px; }}
  .hero p {{ color: rgba(255,255,255,.86); font-size: 14px; line-height: 1.45; }}
  .hero-badges {{ display: flex; flex-wrap: wrap; gap: 8px; }}
  .hero-pill {{ background: rgba(255,255,255,.16); color: #fff; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }}
  h2 {{ font-size: 16px; margin-bottom: 12px; }}
  .tier {{ border: 1.5px solid var(--border); border-radius: 16px; padding: 14px; margin-bottom: 10px; cursor: pointer; display: flex; justify-content: space-between; align-items: center; gap: 12px; transition: .15s ease; }}
  .tier.selected {{ border-color: var(--deep); background: var(--tint); }}
  .tier.soldout {{ opacity: .5; cursor: not-allowed; }}
  .tier-name {{ font-weight: 700; font-size: 15px; }}
  .tier-desc {{ font-size: 13px; color: var(--muted); margin-top: 2px; }}
  .tier-price {{ font-weight: 800; font-size: 16px; color: var(--deep); white-space: nowrap; }}
  label {{ display: block; font-size: 13px; font-weight: 600; margin: 12px 0 6px; }}
  input, select {{ width: 100%; padding: 12px 14px; border-radius: 12px; border: 1.5px solid var(--border); font-size: 15px; outline: none; background: #fff; }}
  input:focus {{ border-color: var(--deep); }}
  .qty-row {{ display: flex; justify-content: space-between; align-items: center; margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--border); }}
  .qty-ctrl {{ display: flex; align-items: center; gap: 12px; }}
  .qty-btn {{ width: 34px; height: 34px; border-radius: 10px; border: 1.5px solid var(--border); background: #fff; font-size: 18px; font-weight: 700; cursor: pointer; }}
  .btn {{ width: 100%; padding: 15px; border: none; border-radius: 999px; font-size: 15px; font-weight: 700; cursor: pointer; background: var(--deep); color: #fff; margin-top: 16px; transition: opacity .15s; }}
  .btn:disabled {{ opacity: .55; cursor: not-allowed; }}
  .btn-outline {{ background: #fff; color: var(--deep); border: 1.5px solid var(--deep); }}
  .transfer-box {{ background: var(--tint); border: 1.5px dashed var(--deep); border-radius: 18px; padding: 16px; margin: 14px 0; }}
  .kv {{ display: flex; justify-content: space-between; align-items: center; padding: 10px 0; border-bottom: 1px solid rgba(8,114,84,.12); gap: 8px; }}
  .kv:last-child {{ border-bottom: none; }}
  .kv-label {{ font-size: 13px; color: var(--muted); }}
  .kv-val {{ font-weight: 700; font-size: 15px; text-align: right; word-break: break-all; }}
  .big-amt {{ font-size: 28px; font-weight: 800; color: var(--deep); text-align: center; margin: 8px 0 4px; }}
  .copy-btn {{ background: var(--deep); color: #fff; border: none; border-radius: 8px; padding: 5px 10px; font-size: 12px; font-weight: 600; cursor: pointer; margin-left: 6px; }}
  .notice {{ background: #FEF6E6; color: #7B4A00; border-radius: 14px; padding: 12px 14px; font-size: 13px; line-height: 1.45; margin-top: 12px; }}
  .error {{ background: #FDECEC; color: var(--danger); border-radius: 14px; padding: 12px 14px; font-size: 13px; margin-top: 12px; display: none; }}
  .timer {{ text-align: center; font-size: 13px; color: var(--muted); margin-top: 6px; font-weight: 600; }}
  .pass {{ border: 2px solid var(--deep); border-radius: 20px; padding: 18px; text-align: center; background: #fff; margin-top: 14px; }}
  .pass-code {{ font-size: 20px; font-weight: 800; color: var(--deep); letter-spacing: 1px; margin: 10px 0 4px; }}
  .qr-frame {{ display: inline-block; padding: 12px; background: #fff; border: 1px solid var(--border); border-radius: 14px; margin: 10px 0; }}
  .footer {{ text-align: center; font-size: 12px; color: var(--muted); padding: 10px 0 24px; }}
  .hidden {{ display: none; }}
</style>
</head>
<body>
<div class="shell">
  <div class="topbar">
    <div class="brand"><div class="brand-dot">C</div><span>Credify Pay</span></div>
    <span class="pill" id="event-code-pill">{safe_code}</span>
  </div>

  <div id="loading-card" class="card" style="text-align:center; padding:36px 20px;">
    <p style="font-weight:600; color:var(--muted);">Loading event checkout…</p>
  </div>

  <div id="step-select" class="hidden">
    <div class="card hero">
      <div class="hero-badges">
        <span class="hero-pill" id="ev-cat">Event</span>
        <span class="hero-pill" id="ev-exp">Active</span>
      </div>
      <h1 id="ev-title"></h1>
      <p id="ev-meta"></p>
      <p id="ev-desc" style="margin-top:8px;"></p>
    </div>

    <div class="card" id="expired-banner" style="display:none; background:#FDECEC; color:#B91C1C;">
      <strong>This event ticket link has expired.</strong>
      <p style="margin-top:4px; font-size:13px;">Ticket sales are closed for this event.</p>
    </div>

    <div class="card" id="purchase-card">
      <h2>1. Choose your ticket tier</h2>
      <div id="tiers-list"></div>

      <div class="qty-row">
        <strong>Number of tickets</strong>
        <div class="qty-ctrl">
          <button type="button" class="qty-btn" id="qty-minus">−</button>
          <strong id="qty-val">1</strong>
          <button type="button" class="qty-btn" id="qty-plus">+</button>
        </div>
      </div>

      <label for="attendee-name">Attendee full name</label>
      <input id="attendee-name" type="text" placeholder="e.g. Tunde Adebayo" required />

      <label for="buyer-contact">Email or phone number (for receipt)</label>
      <input id="buyer-contact" type="text" placeholder="e.g. friend@example.com or 0803..." required />

      <div id="select-error" class="error"></div>
      <button type="button" class="btn" id="proceed-btn">Proceed to payment</button>
    </div>
  </div>

  <div id="step-pay" class="hidden">
    <div class="card">
      <div style="text-align:center;">
        <span class="pill">Credify Bank Transfer Checkout</span>
        <div class="big-amt" id="pay-amount">₦0.00</div>
        <div class="timer" id="pay-timer">Transfer expires in 15:00</div>
      </div>

      <div class="transfer-box">
        <div class="kv">
          <span class="kv-label">Bank Name</span>
          <span class="kv-val" id="pay-bank">Credify Checkout Bank</span>
        </div>
        <div class="kv">
          <span class="kv-label">Account Number</span>
          <span class="kv-val">
            <span id="pay-acct"></span>
            <button type="button" class="copy-btn" onclick="copyText('pay-acct')">Copy</button>
          </span>
        </div>
        <div class="kv">
          <span class="kv-label">Account Name</span>
          <span class="kv-val" id="pay-acct-name"></span>
        </div>
        <div class="kv">
          <span class="kv-label">Event Payment Code</span>
          <span class="kv-val">
            <span id="pay-code"></span>
            <button type="button" class="copy-btn" onclick="copyText('pay-code')">Copy</button>
          </span>
        </div>
        <div class="kv">
          <span class="kv-label">Ticket Tier</span>
          <span class="kv-val" id="pay-tier"></span>
        </div>
      </div>

      <div class="notice">
        Transfer the <strong>exact amount</strong> above to this event account number with your Event Payment Code as narration. Once you have sent the transfer, click <strong>I have made the payment</strong> below so Credify can verify and credit the organizer's event wallet.
      </div>

      <div id="pay-error" class="error"></div>
      <button type="button" class="btn" id="confirm-btn">I have made the payment</button>
      <button type="button" class="btn btn-outline" id="back-btn">Change tier or details</button>
    </div>
  </div>

  <div id="step-done" class="hidden">
    <div class="card" style="text-align:center;">
      <div style="width:64px;height:64px;border-radius:50%;background:var(--tint);color:var(--deep);display:grid;place-items:center;margin:0 auto 12px;font-size:32px;font-weight:800;">✓</div>
      <h2 style="font-size:22px;margin-bottom:6px;">Payment Confirmed!</h2>
      <p style="color:var(--muted);font-size:14px;">Your ticket payment has been verified and credited to the organizer's event wallet.</p>
      <div id="tickets-container"></div>
      <button type="button" class="btn btn-outline" onclick="window.print()">Print / Save Ticket Pass</button>
    </div>
  </div>

  <div class="footer">Secured by Credify Pay · Event Code {safe_code}</div>
</div>

<script>
const EVENT_CODE = {code_json};
const PRESELECTED_TIER = {tier_json};
let eventData = null;
let selectedTierId = null;
let quantity = 1;
let checkoutSession = null;
let timerInterval = null;

function fmtNgn(val) {{
  const n = Number(val || 0);
  return '₦' + n.toLocaleString('en-NG', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
}}

function showErr(id, msg) {{
  const el = document.getElementById(id);
  if (!msg) {{ el.style.display = 'none'; el.textContent = ''; return; }}
  el.textContent = msg;
  el.style.display = 'block';
}}

function copyText(id) {{
  const text = document.getElementById(id).textContent.trim();
  navigator.clipboard?.writeText(text);
  alert('Copied: ' + text);
}}

// Minimal deterministic SVG matrix visual for ticket pass verification offline
function buildPassSvg(code) {{
  let hash = 2166136261;
  for (let i = 0; i < code.length; i++) {{
    hash ^= code.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }}
  const size = 21;
  let cells = '';
  const finder = (ox, oy) => {{
    for (let y = 0; y < 7; y++) for (let x = 0; x < 7; x++) {{
      const border = x === 0 || y === 0 || x === 6 || y === 6 || (x >= 2 && x <= 4 && y >= 2 && y <= 4);
      if (border) cells += `<rect x="${{(ox+x)*7}}" y="${{(oy+y)*7}}" width="7" height="7" fill="#101A1F"/>`;
    }}
  }};
  finder(0, 0); finder(size - 7, 0); finder(0, size - 7);
  for (let y = 0; y < size; y++) {{
    for (let x = 0; x < size; x++) {{
      const inFinder = (x < 8 && y < 8) || (x >= size - 8 && y < 8) || (x < 8 && y >= size - 8);
      if (inFinder) continue;
      hash = Math.imul(hash ^ (x * 31 + y * 17), 16777619);
      if ((hash >>> 0) % 2 === 0) {{
        cells += `<rect x="${{x*7}}" y="${{y*7}}" width="7" height="7" fill="#101A1F"/>`;
      }}
    }}
  }}
  return `<svg width="147" height="147" viewBox="0 0 147 147" xmlns="http://www.w3.org/2000/svg"><rect width="147" height="147" fill="#fff"/>${{cells}}</svg>`;
}}

function renderTiers() {{
  const list = document.getElementById('tiers-list');
  list.innerHTML = '';
  for (const tier of eventData.tiers) {{
    const soldOut = tier.quantity_remaining <= 0;
    const div = document.createElement('div');
    div.className = 'tier' + (tier.id === selectedTierId ? ' selected' : '') + (soldOut ? ' soldout' : '');
    div.innerHTML = `
      <div>
        <div class="tier-name">${{tier.name}}</div>
        <div class="tier-desc">${{tier.description || 'Event ticket pass'}} · ${{soldOut ? 'Sold out' : tier.quantity_remaining + ' left'}}</div>
      </div>
      <div class="tier-price">${{fmtNgn(tier.price)}}</div>
    `;
    if (!soldOut) {{
      div.onclick = () => {{ selectedTierId = tier.id; renderTiers(); updateProceedButton(); }};
    }}
    list.appendChild(div);
  }}
  updateProceedButton();
}}

function updateProceedButton() {{
  const btn = document.getElementById('proceed-btn');
  const tier = eventData.tiers.find(t => t.id === selectedTierId);
  if (!tier || eventData.is_expired) {{ btn.disabled = true; return; }}
  const total = Number(tier.price) * quantity;
  btn.disabled = tier.quantity_remaining < quantity;
  btn.textContent = `Pay ${{fmtNgn(total)}} · ${{tier.name}} (×${{quantity}})`;
}}

async function init() {{
  try {{
    const res = await fetch(`/api/v1/events/public/${{encodeURIComponent(EVENT_CODE)}}`);
    const body = await res.json();
    if (!res.ok) throw new Error(body?.error?.message || 'Event not found.');
    eventData = body;
    document.getElementById('loading-card').classList.add('hidden');
    document.getElementById('step-select').classList.remove('hidden');
    document.getElementById('ev-cat').textContent = eventData.category;
    const expDate = new Date(eventData.expires_at).toLocaleDateString();
    document.getElementById('ev-exp').textContent = eventData.is_expired ? 'Expired' : `Valid until ${{expDate}}`;
    document.getElementById('ev-title').textContent = eventData.title;
    document.getElementById('ev-meta').textContent = `${{eventData.venue}} · Hosted by ${{eventData.organizer_name}}`;
    document.getElementById('ev-desc').textContent = eventData.description;
    if (eventData.is_expired) {{
      document.getElementById('expired-banner').style.display = 'block';
      document.getElementById('purchase-card').style.display = 'none';
      return;
    }}
    const pre = eventData.tiers.find(t => t.id === PRESELECTED_TIER && t.quantity_remaining > 0);
    const firstAvail = eventData.tiers.find(t => t.quantity_remaining > 0);
    selectedTierId = (pre || firstAvail || eventData.tiers[0])?.id || null;
    renderTiers();
  }} catch (err) {{
    document.getElementById('loading-card').innerHTML = `<p style="color:#C53030;font-weight:700;">${{err.message}}</p>`;
  }}
}}

document.getElementById('qty-minus').onclick = () => {{ if (quantity > 1) {{ quantity--; document.getElementById('qty-val').textContent = quantity; updateProceedButton(); }} }};
document.getElementById('qty-plus').onclick = () => {{ if (quantity < 10) {{ quantity++; document.getElementById('qty-val').textContent = quantity; updateProceedButton(); }} }};

document.getElementById('proceed-btn').onclick = async () => {{
  showErr('select-error', '');
  const attendee = document.getElementById('attendee-name').value.trim();
  const contact = document.getElementById('buyer-contact').value.trim();
  if (attendee.length < 2) {{ showErr('select-error', 'Please enter the attendee full name.'); return; }}
  if (contact.length < 5) {{ showErr('select-error', 'Please enter your email or phone number.'); return; }}
  const btn = document.getElementById('proceed-btn');
  btn.disabled = true;
  btn.textContent = 'Generating transfer account…';
  try {{
    const res = await fetch(`/api/v1/events/public/${{encodeURIComponent(EVENT_CODE)}}/checkout`, {{
      method: 'POST',
      headers: {{ 'Content-Type': 'application/json' }},
      body: JSON.stringify({{ tier_id: selectedTierId, quantity, attendee_name: attendee, buyer_contact: contact }}),
    }});
    const body = await res.json();
    if (!res.ok) throw new Error(body?.error?.message || 'Could not start checkout.');
    checkoutSession = body;
    document.getElementById('pay-amount').textContent = fmtNgn(body.amount);
    document.getElementById('pay-bank').textContent = body.bank_name;
    document.getElementById('pay-acct').textContent = body.account_number;
    document.getElementById('pay-acct-name').textContent = body.account_name;
    document.getElementById('pay-code').textContent = body.checkout_code;
    document.getElementById('pay-tier').textContent = `${{body.tier_name}} × ${{body.quantity}}`;
    document.getElementById('step-select').classList.add('hidden');
    document.getElementById('step-pay').classList.remove('hidden');
    startCountdown(new Date(body.expires_at));
  }} catch (err) {{
    showErr('select-error', err.message);
    updateProceedButton();
  }}
}};

function startCountdown(expiresAt) {{
  if (timerInterval) clearInterval(timerInterval);
  const tick = () => {{
    const diff = Math.max(0, Math.floor((expiresAt.getTime() - Date.now()) / 1000));
    const m = String(Math.floor(diff / 60)).padStart(2, '0');
    const s = String(diff % 60).padStart(2, '0');
    document.getElementById('pay-timer').textContent = diff > 0 ? `Transfer window expires in ${{m}}:${{s}}` : 'Transfer window expired';
  }};
  tick();
  timerInterval = setInterval(tick, 1000);
}}

document.getElementById('back-btn').onclick = () => {{
  document.getElementById('step-pay').classList.add('hidden');
  document.getElementById('step-select').classList.remove('hidden');
  updateProceedButton();
}};

document.getElementById('confirm-btn').onclick = async () => {{
  showErr('pay-error', '');
  const btn = document.getElementById('confirm-btn');
  btn.disabled = true;
  btn.textContent = 'Verifying payment with Credify…';
  try {{
    const res = await fetch(`/api/v1/events/public/checkout/${{encodeURIComponent(checkoutSession.checkout_code)}}/confirm`, {{
      method: 'POST',
      headers: {{ 'Content-Type': 'application/json' }},
    }});
    const body = await res.json();
    if (!res.ok) throw new Error(body?.error?.message || 'Payment verification failed.');
    if (timerInterval) clearInterval(timerInterval);
    const container = document.getElementById('tickets-container');
    container.innerHTML = '';
    for (const t of body.tickets) {{
      const card = document.createElement('div');
      card.className = 'pass';
      card.innerHTML = `
        <span class="pill">${{t.tier_name}} Pass</span>
        <div class="qr-frame">${{buildPassSvg(t.ticket_code)}}</div>
        <div class="pass-code">${{t.ticket_code}}</div>
        <div style="font-size:14px;font-weight:600;">${{t.attendee_name}}</div>
        <div style="font-size:13px;color:var(--muted);margin-top:4px;">${{t.event_title}} · ${{t.event_venue}}</div>
        <div style="font-size:12px;color:var(--deep);font-weight:700;margin-top:6px;">Paid ${{fmtNgn(t.amount)}} · Present this code at entry</div>
      `;
      container.appendChild(card);
    }}
    document.getElementById('step-pay').classList.add('hidden');
    document.getElementById('step-done').classList.remove('hidden');
  }} catch (err) {{
    showErr('pay-error', err.message);
    btn.disabled = false;
    btn.textContent = 'I have made the payment';
  }}
}};

init();
</script>
</body>
</html>
"""
