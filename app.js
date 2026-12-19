// 國民法官模擬器前端（單頁，不需要任何框架）
const $app = document.getElementById("app");
const $drawer = document.getElementById("drawer");
const STEPS = ["開庭", "起訴要旨", "證據調查", "補充訊問", "評議", "宣判"];
let META = { max_questions: 6, fake: false };
let S = null; // 目前這場審判的狀態

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const ym = (m) => (m < 12 ? `${m} 個月` : `${Math.floor(m / 12)} 年${m % 12 ? ` ${m % 12} 月` : ""}`);
const pct = (v) => (v == null ? "—" : Math.round(v * 100) + "%");

async function api(path, body) {
  let res;
  try {
    res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  } catch {
    throw new Error("連不上伺服器。請確認網路正常；如果是朋友分享的網址，可能對方已經關閉遊戲了。");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    let msg = data.detail;
    if (Array.isArray(msg)) {
      // 欄位驗證錯誤（例如理由太短），轉成看得懂的話
      msg = msg.some((d) => (d.loc || []).includes("reason")) ? "判決理由至少要寫 10 個字，最多 600 字。"
        : msg.some((d) => (d.loc || []).includes("question")) ? "問題不能是空的，最多 200 字。" : "送出的內容格式不對，請再試一次。";
    }
    if (!msg && res.status >= 500) msg = "AI 或伺服器暫時忙線中，請等幾秒再試一次。";
    if (res.status === 404 && /審判/.test(msg || "")) msg += "（伺服器可能重新啟動過，請回首頁重新開庭）";
    throw new Error(msg || `發生錯誤（${res.status}），請再試一次。`);
  }
  return data;
}

// ------------------------------------------------------------------ 路由
window.addEventListener("hashchange", route);
async function route() {
  const h = location.hash.replace(/^#\/?/, "");
  window.scrollTo(0, 0);
  try {
    if (h.startsWith("case/")) return await openCase(h.slice(5));
    if (h === "stats") return await viewStats();
    if (h === "about") return viewAbout();
    return await viewHome();
  } catch (e) {
    $app.innerHTML = `<div class="card err">發生錯誤：${esc(e.message)}　<a href="#/">回首頁</a></div>`;
  }
}

// ------------------------------------------------------------------ 首頁
async function viewHome() {
  const data = await api("/api/cases");
  META = data;
  const invalid = Object.keys(data.invalid || {});
  $app.innerHTML = `
    <div class="hero">
      <div class="kicker">CITIZEN JUDGE SIMULATOR</div>
      <h1>你被抽中當國民法官了。<br>如果是你，你會怎麼判？</h1>
      <p>2023 年起，台灣的重大刑事案件由 3 位法官和 6 位一般民眾共同審判。這裡收錄真實發生過的案件：
      閱讀起訴要旨和證據，向 AI 扮演的證人、被告提問，聽檢察官與辯護人的說明，做出你的判決。宣判後，看看真正的法院怎麼判，以及你可能忽略了什麼。</p>
      ${data.fake ? `<p class="notice">目前是「假 AI 模式」：AI 的回答是固定的測試內容。</p>` : ""}
    </div>
    <div class="grid">
      ${data.cases.map((c) => `
        <div class="card case-card" onclick="location.hash='#/case/${c.id}'">
          <div class="meta">${esc(c.card_year)}　<span class="tag ${c.mode}">${c.mode === "guilt" ? "判斷有罪或無罪" : "決定刑度"}</span>
            <span class="muted small" style="float:right">約 ${c.minutes} 分鐘</span></div>
          <h3>${esc(c.card_title)}</h3>
          <div class="muted small" style="margin-bottom:8px">罪名：${esc(c.card_charge)}</div>
          <p>${esc(c.card_teaser)}</p>
          <div><button class="btn">開庭 →</button></div>
        </div>`).join("")}
    </div>
    ${invalid.length ? `<p class="err small">有 ${invalid.length} 個案件檔案格式有誤，沒有載入：${esc(invalid.join("、"))}（執行 python -m scripts.check_cases 看原因）</p>` : ""}
    <p class="muted small" style="margin-top:28px">提醒：案件涉及真實的被害人與家屬。內容不描述血腥細節，遊戲中以「○」隱藏姓名，宣判後才公開案件全貌與出處。</p>`;
}

// ------------------------------------------------------------------ 進入案件
async function openCase(id) {
  if (!S || S.case.id !== id || S.result) {
    const [c, sess] = await Promise.all([api(`/api/cases/${id}`), api("/api/session", { case_id: id })]);
    S = { case: c, sid: sess.session_id, maxQ: sess.max_questions, step: 0, reached: 0, marked: new Set(),
          history: [], target: "prosecutor", busy: false, phase: "form",
          decision: c.mode === "guilt" ? { verdict: null } : { months: c.sentence.jishou_min_months + 24, jishou: true, art59: false },
          reason: "", challenge: null, result: null };
  }
  renderCase();
}

function go(step) {
  if (step > S.reached) return;
  S.step = step;
  renderCase();
  window.scrollTo(0, 0);
}
function next() {
  S.reached = Math.max(S.reached, S.step + 1);
  go(S.step + 1);
}

function renderCase() {
  const c = S.case;
  const stepper = STEPS.map((name, i) => {
    const locked = i > S.reached || (i === 5 && !S.result);
    return `<button class="${i === S.step ? "on" : i < S.reached ? "done" : ""}" ${locked ? "disabled" : ""} onclick="go(${i})">${i + 1}. ${name}</button>`;
  }).join("");
  const body = [viewOpen, viewIndictment, viewEvidence, viewAsk, viewDeliberate, viewResult][S.step]();
  $app.innerHTML = `
    <div class="case-head">
      <div class="meta">${esc(c.card_year)}・${esc(c.card_charge)}・被告 ${esc(c.defendant)}</div>
      <h1>${esc(c.card_title)}</h1>
    </div>
    <div class="steps">${stepper}</div>
    ${body}`;
  if (S.step === 3 && S.scrollToChat) {
    S.scrollToChat = false;
    const target = document.querySelector("#chat .typing") || [...document.querySelectorAll("#chat .bubble")].pop();
    target?.scrollIntoView({ behavior: "smooth", block: "center" });
  }
}

function viewOpen() {
  const c = S.case;
  const guilt = c.mode === "guilt";
  const P = guilt ? [
    ["無罪推定", "在被證明有罪之前，被告都被推定為無罪。你不需要證明他無罪。"],
    ["檢察官負舉證責任", "要證明被告有罪的是檢察官。證據不夠，就不能判有罪。"],
    ["沒有合理懷疑", "必須確信到「沒有合理懷疑」才能判有罪。如果還有合理的其他可能，就應該判無罪。"],
  ] : [
    ["先確定範圍", "法律規定了刑度的上下限，並且有自首、情堪憫恕等減輕事由。"],
    ["審酌一切情狀", "依刑法第 57 條，考慮動機、所受刺激、手段、生活狀況、與被害人關係、危害、犯後態度等。"],
    ["說出你的理由", "量刑沒有標準答案，但判得輕或重，都要說得出理由。"],
  ];
  return `
    <div class="card">
      <h2>審判長說明</h2>
      <p>${esc(c.intro)}</p>
    </div>
    <div class="principles">${P.map(([t, d]) => `<div class="card"><h3>${t}</h3><div class="small">${d}</div></div>`).join("")}</div>
    <div class="notice" style="margin-bottom:16px">
      <b>關於本模擬</b>：本案依真實判決改編。為了遊戲體驗，證人與被告的回答由 AI 依判決書與報導的記載改寫成第一人稱，並潤飾語氣、加入情緒；
      但不會新增記載以外的事實。被問到記載沒有的事時，他們會說自己無法確定。</div>
    <div class="card small muted">
      流程：閱讀起訴要旨 → 檢視 ${c.evidence.length} 項證據（可以標記你覺得關鍵的證據）→ 補充訊問：向證人、被告提問，或請檢察官、辯護人說明（最多 ${S.maxQ} 題）→ 評議並宣判。
      AI 扮演的角色只能根據卷證回答，並會標出引用的證據編號。
    </div>
    <div class="row" style="margin-top:20px"><span class="spacer"></span><button class="btn" onclick="next()">閱讀起訴要旨 →</button></div>`;
}

function viewIndictment() {
  const c = S.case;
  return `
    <div class="doc">
      <div class="stamp">起訴</div>
      <h2>起訴要旨</h2>
      <p class="small" style="font-family:var(--sans);color:var(--muted);text-align:center;margin-top:-8px">本頁依判決書整理檢察官起訴的事實，並非起訴書原文</p>
      <p><b>被告</b>：${esc(c.defendant)}</p>
      <p><b>罪名</b>：${esc(c.card_charge)}</p>
      <p><b>犯罪事實</b>：${esc(c.indictment)}</p>
    </div>
    <div class="row" style="margin-top:20px"><span class="spacer"></span><button class="btn" onclick="next()">開始調查證據 →</button></div>`;
}

const LEVELS = () => Object.fromEntries(S.case.sources.map((s) => [s.id, s.level]));

function evidenceCard(e) {
  const marked = S.marked.has(e.id);
  return `
    <div class="card ev ${marked ? "marked" : ""}" onclick="openEvidence('${e.id}')">
      <span class="kind">${esc(e.kind)}</span>
      <div><span class="id">${e.id}</span></div>
      <h3>${esc(e.title)}</h3>
      <div class="preview">${esc(e.content)}</div>
      ${marked ? `<div class="star">★ 關鍵</div>` : ""}
    </div>`;
}

function viewEvidence() {
  return `
    <p class="muted">點開每一項證據，可以看到檢察官和辯護人各自的解讀，以及資料來源。你可以把最影響你判斷的證據標記為「關鍵」。</p>
    <p class="muted small" style="margin-top:-6px">${MARK_HELP}</p>
    <div class="grid">${S.case.evidence.map(evidenceCard).join("")}</div>
    <div class="row" style="margin-top:22px"><span class="muted small">已標記 ${S.marked.size} / ${MAX_MARK} 項關鍵證據</span><span class="spacer"></span>
      <button class="btn" onclick="next()">進入補充訊問 →</button></div>`;
}

function openEvidence(id) {
  const lawItem = (S.case.law || []).find((x) => x.id === id);
  if (lawItem) {
    $drawer.innerHTML = `
      <div class="panel" onclick="event.stopPropagation()">
        <button class="close" onclick="closeDrawer()">×</button>
        <div><span style="font-family:monospace;color:var(--gold);font-weight:700">${lawItem.id}</span>　<span class="muted small">法律說明</span></div>
        <h2>${esc(lawItem.title)}</h2>
        <p>${esc(lawItem.content)}</p>
        <div class="src">出處：<span class="level l-官方文件">${esc(lawItem.src)}</span>
          ${lawItem.url ? `<a href="${esc(lawItem.url)}" target="_blank" rel="noopener">在全國法規資料庫看條文原文</a>` : ""}</div>
      </div>`;
    $drawer.hidden = false;
    return;
  }
  const e = S.case.evidence.find((x) => x.id === id);
  if (!e) return;
  const lv = LEVELS();
  const marked = S.marked.has(id);
  $drawer.innerHTML = `
    <div class="panel" onclick="event.stopPropagation()">
      <button class="close" onclick="closeDrawer()">×</button>
      <div><span class="id" style="font-family:monospace;color:var(--gold);font-weight:700">${e.id}</span>　<span class="muted small">${esc(e.kind)}</span></div>
      <h2>${esc(e.title)}</h2>
      <p>${esc(e.content)}</p>
      <div class="sides">
        <div class="side p"><b>檢察官的解讀</b>${sideText(e.prosecution)}</div>
        <div class="side d"><b>辯護人的解讀</b>${sideText(e.defense)}</div>
      </div>
      <div class="src">資料來源：${e.src.map((s) => `<span class="level l-${esc((lv[s] || "").split("（")[0])}">${esc(lv[s] || s)}</span>`).join("")}
        <br>完整出處在宣判後公開（出處標題含有真實姓名）。</div>
      <div class="row" style="margin-top:20px">
        <button class="btn ${marked ? "ghost" : "gold"}" onclick="toggleMark('${id}')">${marked ? "取消標記" : "★ 標記為關鍵證據"}</button>
      </div>
    </div>`;
  $drawer.hidden = false;
}
function closeDrawer() { $drawer.hidden = true; }
$drawer.addEventListener("click", closeDrawer);
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeDrawer(); });
const MAX_MARK = 3;

// 標記／取消關鍵證據；最多 3 項，逼自己挑出真正讓你下判斷的證據
function flipMark(id) {
  if (S.marked.has(id)) { S.marked.delete(id); return true; }
  if (S.marked.size >= MAX_MARK) {
    alertBox(`最多只能標記 ${MAX_MARK} 項關鍵證據。請先取消一項，再標記這一項。`);
    return false;
  }
  S.marked.add(id);
  return true;
}
function alertBox(msg) {
  let el = document.getElementById("toast");
  if (!el) { el = document.createElement("div"); el.id = "toast"; el.className = "toast"; document.body.appendChild(el); }
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), 3000);
}
function toggleMark(id) {
  flipMark(id);
  openEvidence(id);
  if (S.step === 2 || S.step === 4) renderCase();
}
const MARK_HELP = `最多 3 項。評議時會自動帶入；審判長會優先針對你「沒有」標記的反方證據反問；宣判後用來分析你的判斷涵蓋了哪些重點，也會匿名統計大家最依賴哪些證據。`;

// ------------------------------------------------------------------ 補充訊問
function targets() {
  return [
    { id: "prosecutor", name: "檢察官", cls: "prosecutor" },
    { id: "defense", name: "辯護人", cls: "defense" },
    ...S.case.witnesses.map((w) => ({ id: w.id, name: w.name, about: w.about, topics: w.topics || [], cls: "w" })),
  ];
}
function suggestions() {
  const guilt = S.case.mode === "guilt";
  const t = S.target;
  if (t === "prosecutor") return guilt ? ["你認為最有力的證據是什麼？", "被告說自白是被逼的，你怎麼回應？", "現場有被告的指紋或跡證嗎？"]
    : ["為什麼求刑 8 到 12 年？", "被告長期被家暴，你怎麼看？", "被告自首了，為什麼不能判更輕？"];
  if (t === "defense") return guilt ? ["你認為最大的疑點是什麼？", "如果被告是無辜的，他為什麼會自白？", "有哪些證據對被告不利？"]
    : ["為什麼應該從輕量刑？", "她為什麼不離開或接受庇護？", "你主張適用刑法第 59 條的理由是什麼？"];
  return ["請說明你知道的情況。", "你的結論有哪些不確定的地方？"];
}

function viewAsk() {
  const remaining = S.maxQ - S.history.length;
  const T = targets();
  const tname = (id) => T.find((x) => x.id === id) || {};
  const log = S.history.map((h, i) => `
    <div class="bubble q"><div class="who">你 → ${esc(tname(h.target).name)}${h.topic ? "・話題" : ""}</div>${esc(h.question)}</div>
    <div class="bubble a"><div class="who ${tname(h.target).cls}">${esc(h.speaker)}</div>${esc(h.answer)}
      <div>${(h.cites || []).map((c) => `<span class="cite" onclick="openEvidence('${c}')">${c}</span>`).join("")}</div>
      ${h.speaker && tname(h.target).cls === "w" ? `<div class="retrieved">※ 依判決與報導記載改寫、潤飾，不是本人的逐字發言。</div>` : ""}
      ${h.retrieved ? `<div class="retrieved">AI 這次查閱的卷證：${h.retrieved.join("、")}${h.fallback ? "（AI 回答沒通過檢查，改為直接指出卷證）" : ""}</div>` : ""}
      ${h.speaker ? (h.flagged ? `<div class="retrieved">已回報，謝謝你幫忙找問題。</div>`
        : `<button class="flag" onclick="flagAnswer(${i})">這個回答怪怪的？回報</button>`) : ""}
    </div>`).join("");
  return `
    <div class="card">
      <div class="row"><h2 style="margin:0">補充訊問</h2><span class="spacer"></span><span class="muted small">還可以問 <b>${remaining}</b> 題</span></div>
      <p style="margin:8px 0 4px;font-weight:500">向證人、被告提問，找出證據卡上沒寫到的細節；對檢察官、辯護人的主張有疑問，也可以請他們說明。</p>
      <p class="muted small" style="margin:0 0 14px">依國民法官法第 73 條，國民法官可以在告知審判長後，補充訊問證人、鑑定人或被告。
        本模擬另外讓你直接請檢察官、辯護人說明主張（真實法庭上，這是在開審陳述與辯論時進行）。
        證人與被告的回答由 AI 依判決書與報導的記載改寫成第一人稱並潤飾語氣，不是本人的逐字發言，但不會新增記載以外的事實。每個角色只能根據卷證回答，點擊回答下方的編號可以查看對應證據。</p>
      ${issuesPanel(remaining)}
      <h3 style="font-size:1rem;margin:18px 0 8px">向個別角色提問</h3>
      <div class="targets">${T.map((t) => `<button class="target ${S.target === t.id ? "on" : ""}" title="${esc(t.about || "")}" onclick="S.target='${t.id}';renderCase()">${esc(t.name)}</button>`).join("")}</div>
      ${tname(S.target).about ? `<div class="muted small" style="margin:-4px 0 8px">${esc(tname(S.target).about)}</div>` : ""}
      ${topicsPanel(tname(S.target), remaining)}
      <div class="chat" id="chat">${log || `<div class="muted small">還沒有提問。可以從下面的建議問題開始。</div>`}
        ${S.busy ? `<div class="typing">${esc(tname(S.target).name)} 正在翻閱卷證……</div>` : ""}</div>
      ${remaining > 0 ? `
        <form class="ask-box" onsubmit="event.preventDefault();sendAsk()">
          <input id="q" maxlength="200" placeholder="向${esc(tname(S.target).name)}提問…" ${S.busy ? "disabled" : ""}>
          <button class="btn" ${S.busy ? "disabled" : ""}>提問</button>
        </form>
        ${(S.case.issues || []).length ? "" : `<div class="suggest">${suggestions().map((q) => `<button onclick="sendAsk(${esc(JSON.stringify(q))})" ${S.busy ? "disabled" : ""}>${esc(q)}</button>`).join("")}</div>`}
        <p class="muted small" style="margin:6px 0 0">點證人的話題，回答會緊貼判決與報導的記載；也可以在上面自己打字自由提問，但自由提問時 AI 仍可能答錯，看到怪怪的回答請按「回報」。</p>
        <div id="askErr" class="err"></div>` : `<p class="muted">提問次數已用完。</p>`}
    </div>
    <div class="row" style="margin-top:20px"><span class="spacer"></span><button class="btn" onclick="next()">進入評議 →</button></div>`;
}

// 證人「知道哪些事」：只給話題方向，不給內容；問出來的話題打勾
function topicsPanel(t, remaining) {
  if (!t.topics || !t.topics.length) return "";
  const got = new Set(S.history.filter((h) => h.target === t.id).flatMap((h) => h.surfaced_topics || []));
  return `<div class="topics"><span class="muted small">請${esc(t.name)}說明：</span>
    ${t.topics.map((x) => `<button class="topic ${got.has(x) ? "done" : ""}" ${remaining <= 0 || S.busy ? "disabled" : ""}
      title="${got.has(x) ? "已經問到這部分了" : "點一下，請他說明這件事（會用掉 1 題）"}"
      onclick='askTopic(${esc(JSON.stringify(x))})'>${esc(x)}${got.has(x) ? " ✓" : ""}</button>`).join("")}</div>`;
}
function askTopic(x) {
  sendAsk(`請說明「${x}」的情況。`, x);
}
async function flagAnswer(i) {
  try {
    await api("/api/flag", { session_id: S.sid, index: i });
    S.history[i].flagged = true;
    renderCase();
  } catch (e) { alertBox(e.message); }
}

function issuesPanel(remaining) {
  const issues = S.case.issues || [];
  if (!issues.length) return "";
  const T = targets();
  const nameOf = (id) => (T.find((x) => x.id === id) || {}).name || id;
  const asked = new Set(S.history.map((h) => h.target + "|" + h.question));
  return `
    <h3 style="font-size:1rem;margin:6px 0 8px">本案爭點</h3>
    <p class="muted small" style="margin:0 0 10px">國民法官可以針對爭點補充提問。點選下面的問題，就會向對應的人提問。</p>
    <div class="issues">${issues.map((iss) => `
      <div class="issue">
        <div class="issue-title">${esc(iss.title)}</div>
        <div class="small muted">${esc(iss.desc)}</div>
        <div style="margin:6px 0">${(iss.evidence || []).map((x) => `<span class="cite" onclick="openEvidence('${x}')">${x}</span>`).join("")}</div>
        <div class="issue-asks">${iss.ask.map((a) => {
          const done = asked.has(a.target + "|" + a.q);
          return `<button ${S.busy || remaining <= 0 || done ? "disabled" : ""} onclick='askPreset(${esc(JSON.stringify(a.target))}, ${esc(JSON.stringify(a.q))})'>
            <b>${["prosecutor", "defense"].includes(a.target) ? "請" + esc(nameOf(a.target)) + "說明" : "問" + esc(nameOf(a.target))}</b>${esc(a.q)}${done ? "　✓" : ""}</button>`;
        }).join("")}</div>
      </div>`).join("")}</div>`;
}

function askPreset(target, q) {
  S.target = target;
  sendAsk(q);
}

async function sendAsk(preset, topic) {
  const input = document.getElementById("q");
  const q = (preset || input?.value || "").trim();
  if (!q || S.busy) return;
  S.busy = true;
  S.history.push({ target: S.target, question: q, speaker: "", answer: "…", cites: [], topic: topic || null });
  S.scrollToChat = true;
  renderCase();
  try {
    const r = await api("/api/ask", { session_id: S.sid, target: S.target, question: q, topic: topic || null });
    Object.assign(S.history[S.history.length - 1], r);
    S.scrollToChat = true;
  } catch (e) {
    S.history.pop();
    S.busy = false;
    renderCase();
    document.getElementById("askErr").textContent = e.message;
    return;
  }
  S.busy = false;
  renderCase();
}

// ------------------------------------------------------------------ 評議
function viewDeliberate() {
  const c = S.case;
  const d = S.decision;
  const locked = S.phase === "challenged" || S.phase === "sending";
  let pick;
  if (c.mode === "guilt") {
    pick = `
      <div class="verdict-pick">
        <button class="convict ${d.verdict === "convict" ? "on" : ""}" ${locked ? "disabled" : ""} onclick="S.decision.verdict='convict';renderCase()">有罪</button>
        <button class="acquit ${d.verdict === "acquit" ? "on" : ""}" ${locked ? "disabled" : ""} onclick="S.decision.verdict='acquit';renderCase()">無罪</button>
      </div>`;
  } else {
    const s = c.sentence;
    const lo = minMonths();
    if (d.months < lo) d.months = lo;
    pick = `
      <div class="sentence-box">
        <label class="toggle"><input type="checkbox" ${d.jishou ? "checked" : ""} ${locked ? "disabled" : ""} onchange="S.decision.jishou=this.checked;renderCase()">
          <div><b>適用${esc(r1(c).name)}</b>（${esc(r1(c).law)}）<div class="muted small">法定最低刑度從 ${ym(s.base_min_months)} 降為 ${ym(s.jishou_min_months)}</div></div></label>
        <label class="toggle"><input type="checkbox" ${d.art59 ? "checked" : ""} ${locked ? "disabled" : ""} onchange="S.decision.art59=this.checked;renderCase()">
          <div><b>認定情堪憫恕，再酌量減輕</b>（刑法第 59 條）<div class="muted small">犯罪情狀顯可憫恕、判最低刑度仍嫌過重時才能適用；與${esc(r1(c).name)}併用時最低 ${ym(s.art59_min_months)}</div></div></label>
        <div class="card">
          <div class="row"><span class="muted">你判處有期徒刑</span><span class="spacer"></span><span class="muted small">檢察官求刑：${esc(s.prosecution_request)}</span></div>
          <div class="months">${ym(d.months)}</div>
          <input type="range" min="${lo}" max="${s.max_months}" step="1" value="${d.months}" ${locked ? "disabled" : ""}
            oninput="S.decision.months=+this.value;this.previousElementSibling.textContent=ym(+this.value)">
          <div class="row muted small"><span>${ym(lo)}</span><span class="spacer"></span><span>${ym(s.max_months)}</span></div>
          <div class="muted small">本模擬簡化：只在有期徒刑範圍內選擇，上限以 ${ym(s.max_months)} 計。</div>
        </div>
      </div>`;
  }
  const chips = c.evidence.map((e) => `<button class="chip ${S.marked.has(e.id) ? "on" : ""}" ${locked ? "disabled" : ""}
      onclick="flipMark('${e.id}');renderCase()" title="${esc(e.title)}">${e.id} ${esc(e.title)}</button>`).join("");
  const ch = S.challenge;
  return `
    <div class="card">
      <h2>${c.mode === "guilt" ? "你的判決" : "你的量刑"}</h2>
      ${pick}
      <h3 style="margin-top:20px;font-size:1.05rem">你最依賴的關鍵證據（${S.marked.size} / ${MAX_MARK}）</h3>
      <p class="muted small" style="margin:-6px 0 8px">${MARK_HELP}</p>
      <div class="chips">${chips}</div>
      <h3 style="margin-top:20px;font-size:1.05rem">判決理由</h3>
      <textarea id="reason" maxlength="600" ${locked ? "disabled" : ""} placeholder="用你自己的話說明：哪些證據讓你這樣判？有沒有讓你猶豫的地方？（至少 10 個字）"
        oninput="S.reason=this.value">${esc(S.reason)}</textarea>
      <div id="decErr" class="err"></div>
      ${S.phase === "form" ? `<div class="row" style="margin-top:14px"><span class="spacer"></span><button class="btn" onclick="submitFirst()">送出評議</button></div>` : ""}
      ${S.phase === "editing" ? `<div class="row" style="margin-top:14px"><span class="spacer"></span><button class="btn gold" onclick="submitFinal()">送出最終判決並宣判</button></div>` : ""}
    </div>
    ${ch ? `
      <div class="judge">
        <div class="who">審判長的反問</div>
        <p style="margin:6px 0">${esc(ch.question)}</p>
        <div>${(ch.cites || []).map((x) => `<span class="cite" onclick="openEvidence('${x}')">${x}</span>`).join("")}</div>
        ${S.phase === "challenged" || S.phase === "editing" ? `
          <label class="small" for="reply" style="display:block;margin-top:12px;font-weight:700">你的回應（必填）</label>
          <textarea id="reply" maxlength="400" style="min-height:70px" placeholder="回應審判長提到的那一點：它有沒有改變你的判斷？為什麼？"
            oninput="S.reply=this.value">${esc(S.reply || "")}</textarea>
          <div id="replyErr" class="err"></div>` : ""}
        ${S.phase === "challenged" ? `
          <div class="row" style="margin-top:12px">
            <button class="btn" onclick="submitFinal()">維持我的判決，宣判</button>
            <button class="btn ghost" onclick="S.reply=document.getElementById('reply').value;S.phase='editing';renderCase()">我要修改判決</button>
          </div>` : ""}
      </div>` : ""}
    ${S.phase === "sending" ? `<p class="typing">評議中……</p>` : ""}`;
}

function minMonths() {
  const s = S.case.sentence, d = S.decision;
  if (d.jishou && d.art59) return s.art59_min_months;
  if (d.jishou || d.art59) return s.jishou_min_months;
  return s.base_min_months;
}

function decisionBody() {
  const reason = (document.getElementById("reason")?.value ?? S.reason).trim();
  S.reason = reason;
  const reply = (document.getElementById("reply")?.value ?? S.reply ?? "").trim();
  S.reply = reply;
  const body = { session_id: S.sid, reason, evidence: [...S.marked], reply };
  if (S.case.mode === "guilt") body.verdict = S.decision.verdict;
  else Object.assign(body, { months: S.decision.months, jishou: S.decision.jishou, art59: S.decision.art59 });
  return body;
}
function validDecision(body) {
  if (S.case.mode === "guilt" && !body.verdict) return "請先選擇有罪或無罪。";
  if (body.reason.length < 10) return "請寫下至少 10 個字的判決理由。";
  return null;
}

async function submitFirst() {
  const body = decisionBody();
  const err = validDecision(body);
  if (err) return (document.getElementById("decErr").textContent = err);
  S.phase = "sending";
  renderCase();
  try {
    S.challenge = await api("/api/deliberate", body);
    S.phase = "challenged";
  } catch (e) {
    S.phase = "form";
    renderCase();
    document.getElementById("decErr").textContent = e.message;
    return;
  }
  renderCase();
}

async function submitFinal() {
  const body = decisionBody();
  const err = validDecision(body);
  if (err) return (document.getElementById("decErr").textContent = err);
  if (S.challenge && body.reply.length < 5) {
    const el = document.getElementById("replyErr");
    el.textContent = "請先寫幾句話回應審判長的反問（至少 5 個字）。";
    document.getElementById("reply")?.focus();
    return;
  }
  const prev = S.phase;
  S.phase = "sending";
  renderCase();
  try {
    S.result = await api("/api/final", body);
  } catch (e) {
    S.phase = prev;
    renderCase();
    document.getElementById("decErr").textContent = e.message;
    return;
  }
  S.phase = "done";
  S.reached = 5;
  go(5);
}

// ------------------------------------------------------------------ 宣判
function decisionLabel(d) {
  if (d.verdict === "convict") return ["有罪", "convict"];
  if (d.verdict === "acquit") return ["無罪", "acquit"];
  return [`${ym(d.months)}`, "sentence"];
}

function viewResult() {
  const r = S.result;
  if (!r) return `<p>尚未宣判。</p>`;
  const c = S.case, rv = r.reveal, real = rv.real;
  const [mine, mcls] = decisionLabel(r.decision);
  const realLbl = c.mode === "guilt" ? (real.verdict === "acquit" ? ["無罪", "acquit"] : ["有罪", "convict"]) : [ym(rv.sentence.real.months), "sentence"];
  const srcMap = Object.fromEntries(rv.sources.map((s) => [s.id, s]));
  const covered = new Set(r.feedback.covered);
  let cmpText;
  if (c.mode === "guilt") cmpText = r.compare.same ? "你的判決和法院最後的判決相同。" : "你的判決和法院最後的判決不同。這不代表你錯了，請看看雙方的理由。";
  else {
    const dm = r.compare.diff_months;
    cmpText = dm === 0 ? "你的刑度和法院完全相同。" : `你的刑度比法院${dm > 0 ? "重" : "輕"} ${ym(Math.abs(dm))}。`;
    cmpText += ` 法院${rv.sentence.real.jishou ? "有" : "沒有"}適用${r1(c).name}，${rv.sentence.real.art59 ? "有" : "沒有"}適用刑法第 59 條。`;
  }
  return `
    <div class="card verdict-hero">
      <div class="kicker">宣判</div>
      <h2>${esc(rv.title_full)}</h2>
      <div class="vs">
        <div class="box"><div class="lbl">你的判決</div><div class="val ${mcls}">${esc(mine)}</div>
          ${r.changed ? `<div class="muted small">（審判長反問後，你修改了判決）</div>` : ""}</div>
        <div class="muted">vs</div>
        <div class="box"><div class="lbl">法院最後的判決</div><div class="val ${realLbl[1]}">${esc(realLbl[0])}</div></div>
      </div>
      <p><b>${esc(real.headline)}</b></p>
      <p class="muted">${esc(cmpText)}</p>
    </div>

    ${qualityBlock(r.feedback.quality)}
    ${missedBlock(r)}

    ${storyBlock(real, srcMap)}

    <section class="card">
      <h2>真實的審判經過</h2>
      <p>${esc(real.summary)}</p>
      <div class="timeline">${real.timeline.map((t) => `<div><b>${esc(t.date)}</b>${esc(t.event)}</div>`).join("")}</div>
    </section>

    <section class="two">
      <div class="card">
        <h2>你的理由涵蓋了哪些重點？</h2>
        <ul class="rubric">${rv.rubric.map((k) => `<li class="${covered.has(k.id) ? "hit" : ""}">${esc(k.point)}
          <span class="lean ${k.leans}">${{ acquit: "有利被告", convict: "不利被告", lighter: "從輕", heavier: "從重" }[k.leans] || ""}</span>
          ${k.evidence.map((x) => `<span class="cite" onclick="openEvidence('${x}')">${x}</span>`).join("")}</li>`).join("")}</ul>
        <p class="muted small">● 表示你的理由或你標記的關鍵證據有涵蓋到。</p>
        ${r.feedback.comment ? `<div class="judge"><div class="who">AI 助教講評</div><p style="margin:4px 0">${esc(r.feedback.comment)}</p></div>` : ""}
      </div>
      <div class="card">
        <h2>其他國民法官怎麼判</h2>
        ${othersBlock(r.stats, c, rv)}
        ${keyFoundBlock(r.stats)}
      </div>
    </section>

    <section class="card">
      <h2>這個案件教我們的事</h2>
      <div class="principles">${real.lessons.map((l) => `<div class="card"><h3>${esc(l.title)}</h3><div class="small">${esc(l.text)}</div></div>`).join("")}</div>
    </section>

    <section class="card">
      <h2>不同的聲音</h2>
      ${real.perspectives.map((p) => `<p><b>${esc(p.who)}</b>：${esc(p.text)}${p.src && srcMap[p.src] ? ` <a class="small" href="${esc(srcMap[p.src].url)}" target="_blank" rel="noopener">[來源]</a>` : ""}</p>`).join("")}
    </section>

    <section class="card">
      <h2>資料來源</h2>
      <ul>${rv.sources.map((s) => `<li><span class="level l-${esc(s.level.split("（")[0])}">${esc(s.level)}</span>
        <a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a></li>`).join("")}</ul>
      <p class="muted small">本模擬為教學目的整理並簡化了卷證內容，完整事實與理由請以判決書原文為準。</p>
    </section>

    <div class="row"><a class="btn ghost" href="#/" style="text-decoration:none">審理其他案件</a><a class="btn" href="#/stats" style="text-decoration:none">看所有統計</a></div>`;
}

// 宣判後：案件始末（依判決與報導整理，不是故事改寫）
function storyBlock(real, srcMap) {
  if (!real.story || !real.story.length) return "";
  const cite = (ids) => (ids || []).filter((x) => srcMap[x]).map((x) =>
    `<a class="small" href="${esc(srcMap[x].url)}" target="_blank" rel="noopener" title="${esc(srcMap[x].title)}">[${esc(srcMap[x].level)}]</a>`).join(" ");
  return `
    <section class="card story">
      <h2>案件始末</h2>
      <p class="muted small" style="margin:4px 0 12px">依判決書與報導整理，只寫有出處的事；點每段後面的連結可以看原始來源。</p>
      ${real.story.map((p) => `<div class="story-part"><h3>${esc(p.title)}</h3><p>${esc(p.text)} ${cite(p.src)}</p></div>`).join("")}
      ${real.reflect ? `<div class="reflect"><b>想一想</b><p>${esc(real.reflect)}</p></div>` : ""}
    </section>`;
}

// 宣判後：補充訊問中沒有問到的關鍵證詞
function missedBlock(r) {
  const total = r.keys_total || 0;
  if (!total) return "";
  const got = total - r.missed.length;
  return `
    <section class="card">
      <h2>補充訊問：你問出了 ${got} / ${total} 段關鍵證詞</h2>
      ${r.missed.length ? `
        <p class="muted small" style="margin:4px 0 12px">下面是你這次沒問到的證詞。問到了不一定會改變判決，但可以想想：知道這些之後，你的判斷會不會不一樣？</p>
        <div class="missed">${r.missed.map((k) => `
          <div class="miss">
            <div class="small"><b>${esc(k.name)}</b><span class="muted">・${esc(k.topic)}</span>
              <span class="cite" onclick="openEvidence('${k.ev}')">${k.ev}</span></div>
            <div class="miss-text">「${esc(k.text)}」</div>
            <div class="small muted">為什麼重要：${esc(k.why)}</div>
          </div>`).join("")}</div>
        <p class="muted small">※ 證詞依判決與報導記載改寫，不是本人的逐字發言。</p>`
      : `<p>關鍵證詞你都問到了，補充訊問做得很完整。</p>`}
    </section>`;
}

function keyFoundBlock(st) {
  const k = (st && st.key_found) || [];
  if (!st || !st.n || !k.length) return "";
  return `<p class="small" style="margin-top:14px"><b>大家在補充訊問中問出關鍵證詞的比例</b></p>
    <ul class="small" style="margin:4px 0;padding-left:18px">${k.map((x) => `<li>${esc(x.name)}・${esc(x.topic)}：${pct(x.rate)}</li>`).join("")}</ul>`;
}

// 來源沒有記載某一方的看法時，用較淡的字顯示（不替他們編論點）
function sideText(t) {
  return (t || "").startsWith("（資料沒有記載") ? `<span class="muted small">${esc(t)}</span>` : esc(t);
}

// 量刑案件的第一個減刑事由（預設是自首；例如高齡案件是「年滿 80 歲減輕」）
function r1(c) {
  return (c.sentence && c.sentence.reduce1) || { name: "自首減刑", law: "刑法第 62 條，得減輕其刑" };
}

const Q_NAMES = { coverage: "關鍵證據", balance: "正反兩面", specific: "理由具體", reply: "回應審判長的反問" };

function qualityBlock(q) {
  if (!q) return "";
  const item = (k) => `<li><b>${Q_NAMES[k]}</b>　${esc(q.notes[k])}</li>`;
  return `
    <section class="card">
      <h2>對你這次判斷的回饋</h2>
      <p class="muted small" style="margin:4px 0 14px">這裡看的是你「怎麼判」：有沒有依據關鍵證據、兼顧正反兩面、說出具體理由，以及怎麼回應審判長的反問。
        和法院判得一不一樣，不是重點。</p>
      <div class="two">
        <div class="fb good"><h3>做得好的地方</h3>
          ${q.good.length ? `<ul>${q.good.map(item).join("")}</ul>` : `<p class="small muted">這次還沒有特別突出的地方，看看右邊的建議。</p>`}</div>
        <div class="fb improve"><h3>可以再想想的地方</h3>
          ${q.improve.length ? `<ul>${q.improve.map(item).join("")}</ul>` : `<p class="small muted">這次的判斷很完整。可以試試另一個案件。</p>`}</div>
      </div>
    </section>`;
}

function othersBlock(st, c, rv) {
  if (!st || !st.n) return `<p class="muted">你是第一位審理這個案件的國民法官。</p>`;
  return (st.n < 5 ? `<p class="small muted">目前只有 ${st.n} 位國民法官審理過這個案件，下面的比例僅供參考。</p>` : "") + othersInner(st, c, rv);
}
function othersInner(st, c, rv) {
  if (c.mode === "guilt") {
    const f = st.final || {};
    const n = st.n, cv = f.convict || 0, aq = f.acquit || 0;
    return `
      <p class="muted small">共 ${n} 位國民法官（包含你）</p>
      <div class="bar">
        ${cv ? `<div style="width:${(cv / n) * 100}%;background:var(--red)">有罪 ${Math.round((cv / n) * 100)}%</div>` : ""}
        ${aq ? `<div style="width:${(aq / n) * 100}%;background:var(--blue)">無罪 ${Math.round((aq / n) * 100)}%</div>` : ""}
      </div>
      <p class="small">審判長反問後改判的比例：<b>${pct(st.changed_rate)}</b></p>
      ${topEvidence(st)}`;
  }
  const max = Math.max(...st.histogram.map((h) => h[1]));
  const realYear = Math.floor(rv.sentence.real.months / 12);
  return `
    <p class="muted small">共 ${st.n} 位國民法官，平均判 <b>${ym(Math.round(st.avg_months))}</b>；金色是法院判決所在區間</p>
    <div class="hist">${st.histogram.map(([k, v]) => `<div class="${k.startsWith(realYear + "–") ? "real" : ""}" style="height:${(v / max) * 100}%" title="${v} 人"><span>${esc(k)}</span></div>`).join("")}</div>
    <p class="small" style="margin-top:30px">適用${esc(r1(c).name)}：${pct(st.jishou_rate)}　適用刑法第 59 條：${pct(st.art59_rate)}</p>
    ${topEvidence(st)}`;
}
function topEvidence(st) {
  if (!st.top_evidence?.length) return "";
  return `<p class="small"><b>最多人標記的關鍵證據</b><br>${st.top_evidence.map((e) => `${e.id} ${esc(e.title)}（${e.count}）`).join("<br>")}</p>`;
}

// ------------------------------------------------------------------ 統計
async function viewStats() {
  const d = await api("/api/stats");
  $app.innerHTML = `
    <div class="hero"><h1>大家怎麼判</h1>
      <p>所有完成審理的判決都會匿名進入統計，總共 <b>${d.total}</b> 份判決。<a href="/api/export">下載全部數據（JSON）</a></p></div>
    ${d.ai && d.ai.n ? `<div class="card" style="margin-bottom:18px"><h3>AI 角色的回答品質</h3>
      <p class="small">共 ${d.ai.n} 次提問。第一次就通過檢查：<b>${pct(d.ai.first_try_rate)}</b>　重答後通過：${pct(d.ai.retried_rate)}　
      都沒通過、改為直接指出卷證：${pct(d.ai.fallback_rate)}　回答不知道或卷內沒有：${pct(d.ai.not_in_file_rate)}　平均回答次數：${d.ai.avg_attempts}<br>
      點話題提問的比例：${pct(d.ai.topic_rate)}　被玩家回報「怪怪的」：<b>${pct(d.ai.flagged_rate)}</b></p></div>` : ""}
    <div class="grid">${d.cases.map((s) => `
      <div class="card">
        <h3>${esc(s.title)}</h3>
        ${!s.n ? `<p class="muted">還沒有人審理。</p>` : s.mode === "guilt" ? `
          <p class="muted small">${s.n} 份判決</p>
          <div class="bar">
            ${(s.final.convict || 0) ? `<div style="width:${(s.final.convict / s.n) * 100}%;background:var(--red)">有罪 ${s.final.convict}</div>` : ""}
            ${(s.final.acquit || 0) ? `<div style="width:${(s.final.acquit / s.n) * 100}%;background:var(--blue)">無罪 ${s.final.acquit}</div>` : ""}
          </div>
          <p class="small">反問前判有罪：${s.initial.convict || 0}　反問後改判：${pct(s.changed_rate)}<br>
          與法院相同：${pct(s.same_as_real_rate)}　平均提問：${s.avg_questions} 題<br>
          有提問者與法院相同：${pct(s.same_rate_if_asked)}　沒提問者：${pct(s.same_rate_if_not_asked)}</p>` : `
          <p class="muted small">${s.n} 份判決，平均 ${ym(Math.round(s.avg_months))}</p>
          <p class="small">與法院相差半年內：${pct(s.same_as_real_rate)}　反問後調整刑度：${pct(s.changed_rate)}<br>
          適用${esc(s.reduce1_name || "自首減刑")}：${pct(s.jishou_rate)}　適用第 59 條：${pct(s.art59_rate)}　平均提問：${s.avg_questions} 題</p>`}
        ${s.n && s.quality && s.quality.balance != null ? `<p class="small">理由兼顧正反兩面的比例：${pct(s.quality.balance)}　理由具體的比例：${pct(s.quality.specific)}
          ${s.quality.reply != null ? `<br>具體回應了審判長反問的比例：${pct(s.quality.reply)}` : ""}
          ${s.balance_by_questions.three_plus != null && s.balance_by_questions.under_three != null ? `<br>兼顧正反兩面：提問 3 題以上的人 ${pct(s.balance_by_questions.three_plus)}，少於 3 題的人 ${pct(s.balance_by_questions.under_three)}` : ""}</p>` : ""}
        ${s.n ? topEvidence(s) : ""}
      </div>`).join("")}</div>`;
}

function viewAbout() {
  $app.innerHTML = `
    <div class="hero"><h1>關於這個專案</h1></div>
    <div class="card">
      <h2>為什麼做這個？</h2>
      <p>國民法官制度在 2023 年施行，任何一般民眾都可能被抽中，參與重大刑事案件的審判。但多數人沒有依證據判斷的經驗，
      容易憑直覺、憑「他都認罪了」或憑新聞印象下判斷。台灣也確實發生過因自白、共犯指認而判死刑，多年後才平反的案件。
      這個模擬器讓你在安全的環境中練習：只看證據、說出理由，再和真實法院的判斷對照。</p>
      <h2>AI 在這裡做什麼？</h2>
      <p>檢察官、辯護人、證人與審判長都由大型語言模型扮演（透過 AISuite 呼叫 Groq）。為了避免 AI 編造真實案件的內容：</p>
      <ul>
        <li><b>檢索</b>：每次提問，程式先從案卷挑出最相關的證據，AI 只看得到這些證據。</li>
        <li><b>引用</b>：AI 必須回傳 JSON，列出它引用的證據編號。</li>
        <li><b>檢查</b>：程式驗證編號是否存在、是否在提供的範圍內，並禁止說出真實姓名或透露判決結果；不通過就要求重答，重答仍失敗則改為直接指出相關卷證。</li>
        <li><b>證人與被告</b>：為了帶入感，回答由 AI 改寫成第一人稱並潤飾語氣、加入情緒，但事實只能來自判決與報導的記載；問到記載以外的事，他們會說無法確定。</li>
        <li><b>評議</b>：審判長針對你沒考慮到的反方論點提出反問；宣判後由 AI 助教分析你的理由涵蓋了哪些重點。</li>
      </ul>
      <h2>案件資料</h2>
      <p>每個案件都由人工整理，每項證據標註資料來源與等級（判決書、官方文件、主流媒體）。為了尊重被害人與家屬，內容不描述血腥細節，
      遊戲中隱藏姓名，宣判後才公開案件全貌與出處。本作品為教育用途，內容經過簡化，不構成法律意見。</p>
    </div>`;
}

route();
