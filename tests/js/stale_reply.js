// Drives chat.js with a tiny fake page. Prints "OK" if a reply that arrives after sign-out or
// New chat is dropped, and "FAIL: ..." otherwise.
const fs = require("fs");
const src = fs.readFileSync(process.argv[2], "utf8");

function el(id) {
  const e = { id, children: [], listeners: {}, hidden: false, disabled: false, value: "",
    className: "", textContent: "", style: {},
    appendChild(c) { this.children.push(c); return c; },
    remove() { this.removed = true; },
    addEventListener(n, f) { this.listeners[n] = f; },
    requestSubmit() { this.listeners.submit({ preventDefault() {} }); },
    focus() {}, set scrollTop(v) {}, get scrollHeight() { return 0; } };
  return e;
}
const store = {};
const els = new Proxy(store, { get(o, k) { return o[k] || (o[k] = el(String(k))); } });
global.document = {
  getElementById(id) { return els[id]; },
  createElement(t) { return el(t); },
  createTextNode(t) { return { text: t }; },
};
const pendingFetches = [];
global.AbortController = class { constructor() { this.signal = { aborted: false }; }
  abort() { this.signal.aborted = true; } };
global.fetch = (url, opts) => new Promise((resolve, reject) => {
  pendingFetches.push({ url, opts, resolve, reject });
});
eval(src);

const tick = () => new Promise((r) => setImmediate(r));
function texts(node, out = []) {
  if (node.text) out.push(node.text);
  if (node.textContent) out.push(node.textContent);
  (node.children || []).forEach((c) => texts(c, out));
  return out;
}

(async () => {
  // Sign in as the first student and ask a question.
  els.token.value = "token-first";
  els.signin.listeners.submit({ preventDefault() {} });
  els.q.value = "What is my CGPA?";
  els.ask.listeners.submit({ preventDefault() {} });
  const chat = pendingFetches.find((f) => f.url === "/api/chat");
  if (!chat) { console.log("FAIL: no chat request"); return; }

  // Before the reply arrives, the first student signs out and the next one signs in.
  els.signout.listeners.click();
  if (!chat.opts.signal.aborted) { console.log("FAIL: request not aborted on sign-out"); return; }
  els.token.value = "token-second";
  els.signin.listeners.submit({ preventDefault() {} });

  // The late reply for the first student arrives anyway.
  chat.resolve({ status: 200, json: () => Promise.resolve(
    { reply: "FIRST STUDENT GRADES", session_id: "old-session", tools_used: [], notice: "" }) });
  await tick(); await tick(); await tick();
  const shown = texts(els.log).join(" ");
  if (shown.includes("FIRST STUDENT GRADES")) { console.log("FAIL: stale reply shown"); return; }

  // The next student's first message must not reuse the old session id.
  els.q.value = "hello";
  els.ask.listeners.submit({ preventDefault() {} });
  const next = pendingFetches.filter((f) => f.url === "/api/chat").pop();
  const body = JSON.parse(next.opts.body);
  if (body.session_id !== null) { console.log("FAIL: old session id reused"); return; }
  if (next.opts.headers.Authorization !== "Token token-second") {
    console.log("FAIL: wrong token"); return; }

  // Same for New chat while a question is pending.
  els.new.listeners.click();
  if (!next.opts.signal.aborted) { console.log("FAIL: not aborted on New chat"); return; }
  next.resolve({ status: 200, json: () => Promise.resolve(
    { reply: "LATE AFTER NEW CHAT", session_id: "stale", tools_used: [], notice: "" }) });
  await tick(); await tick(); await tick();
  if (texts(els.log).join(" ").includes("LATE AFTER NEW CHAT")) {
    console.log("FAIL: stale reply after New chat"); return; }

  // The digest button must obey the same rule.
  els.digest.listeners.click();
  const dig = pendingFetches.filter((f) => f.url === "/api/digest").pop();
  if (!dig) { console.log("FAIL: no digest request"); return; }
  els.signout.listeners.click();
  if (!dig.opts.signal.aborted) { console.log("FAIL: digest not aborted"); return; }
  dig.resolve({ status: 200, json: () => Promise.resolve(
    { today: "2026-12-10", unavailable: [], notice: "",
      items: [{ kind: "deadline", urgency: "soon", text: "LATE DIGEST ROW" }] }) });
  await tick(); await tick(); await tick();
  if (texts(els.log).join(" ").includes("LATE DIGEST ROW")) {
    console.log("FAIL: stale digest shown"); return; }
  console.log("OK");
})();
